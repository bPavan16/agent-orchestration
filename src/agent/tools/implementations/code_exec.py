import asyncio
import os
import uuid
import aiodocker
import structlog
from agent.tools.schemas import CodeExecutionInput

log = structlog.get_logger()

SUPPORTED_LANGUAGES = {"python", "javascript"}

# Docker images used per language — pulled automatically on first use
LANGUAGE_IMAGES = {
    "python": "python:3.12-slim",
    "javascript": "node:22-slim",
}

# Entrypoint command per language
LANGUAGE_CMD = {
    "python": ["python", "-c"],
    "javascript": ["node", "-e"],
}

# Resource limits — prevent runaway containers
CPU_QUOTA   = 50_000   # 50% of one CPU (100_000 = 1 full core)
CPU_PERIOD  = 100_000
MEM_LIMIT   = "128m"
MEM_SWAP    = "128m"   # same as MEM_LIMIT = no swap
PIDS_LIMIT  = 32       # max processes inside container


async def execute_code(
    code: str,
    language: str = "python",
    timeout_seconds: int = 30,
) -> dict:
    """
    Execute code in an isolated local Docker container.

    Security properties:
    - Network disabled (--network none)
    - Read-only filesystem (--read-only)
    - No privilege escalation (--no-new-privileges)
    - CPU + memory hard capped
    - Container removed immediately after execution
    - Runs as non-root user (uid 1000)

    Requires: Docker daemon running locally (docker desktop or dockerd)
    """
    if language not in SUPPORTED_LANGUAGES:
        return _error(f"Unsupported language '{language}'. Supported: {SUPPORTED_LANGUAGES}")

    container_name = f"agent-sandbox-{uuid.uuid4().hex[:8]}"
    image = LANGUAGE_IMAGES[language]
    cmd = LANGUAGE_CMD[language] + [code]

    log.info("sandbox_start", language=language, container=container_name, code_length=len(code))

    async with aiodocker.Docker() as docker:
        # Pull image if not present (no-op if already cached)
        await _ensure_image(docker, image)

        container = None
        try:
            container = await docker.containers.create(
                name=container_name,
                config={
                    "Image": image,
                    "Cmd": cmd,
                    "User": "1000:1000",       # non-root
                    "NetworkDisabled": True,   # no outbound network
                    "HostConfig": {
                        "Memory": _parse_mem(MEM_LIMIT),
                        "MemorySwap": _parse_mem(MEM_SWAP),
                        "CpuPeriod": CPU_PERIOD,
                        "CpuQuota": CPU_QUOTA,
                        "PidsLimit": PIDS_LIMIT,
                        "ReadonlyRootfs": True,
                        "AutoRemove": False,   # we remove manually after log capture
                        "SecurityOpt": ["no-new-privileges:true"],
                        # /tmp must be writable for python to function
                        "Tmpfs": {"/tmp": "size=32m,mode=1777"},
                    },
                    "AttachStdout": True,
                    "AttachStderr": True,
                },
            )

            await container.start()

            # Wait for completion or timeout
            try:
                result = await asyncio.wait_for(
                    container.wait(),
                    timeout=timeout_seconds,
                )
                exit_code = result.get("StatusCode", -1)
                timed_out = False
            except asyncio.TimeoutError:
                await container.kill()
                exit_code = -1
                timed_out = True

            # Capture logs
            log_stream = await container.log(stdout=True, stderr=True)
            stdout_lines = []
            stderr_lines = []

            # aiodocker returns log entries with a stream type header byte
            for entry in log_stream:
                line = entry.strip()
                if line:
                    # Docker multiplexed log format: first 8 bytes are header
                    # aiodocker already splits them but returns raw strings
                    stdout_lines.append(line)

            # Separate stdout/stderr via docker log API
            stdout_raw = await container.log(stdout=True, stderr=False)
            stderr_raw = await container.log(stdout=False, stderr=True)

            stdout_lines = [l.strip() for l in stdout_raw if l.strip()]
            stderr_lines = [l.strip() for l in stderr_raw if l.strip()]

            log.info(
                "sandbox_complete",
                container=container_name,
                exit_code=exit_code,
                timed_out=timed_out,
                stdout_lines=len(stdout_lines),
                stderr_lines=len(stderr_lines),
            )

            if timed_out:
                return {
                    "success": False,
                    "error": f"Execution timed out after {timeout_seconds}s",
                    "stdout": stdout_lines,
                    "stderr": stderr_lines,
                    "exit_code": -1,
                    "language": language,
                }

            return {
                "success": exit_code == 0,
                "language": language,
                "exit_code": exit_code,
                "stdout": stdout_lines,
                "stderr": stderr_lines,
                "error": None if exit_code == 0 else f"Process exited with code {exit_code}",
            }

        except aiodocker.exceptions.DockerError as e:
            log.error("sandbox_docker_error", error=str(e), container=container_name)
            return _error(f"Docker error: {e.message}")

        except Exception as e:
            log.error("sandbox_unexpected_error", error=str(e))
            return _error(str(e))

        finally:
            # Always remove container
            if container:
                try:
                    await container.delete(force=True)
                    log.info("sandbox_removed", container=container_name)
                except Exception:
                    pass


async def _ensure_image(docker: aiodocker.Docker, image: str) -> None:
    """Pull image if not already present. Silent no-op if cached."""
    try:
        await docker.images.inspect(image)
    except aiodocker.exceptions.DockerError:
        log.info("sandbox_pulling_image", image=image)
        await docker.images.pull(image)
        log.info("sandbox_image_ready", image=image)


def _parse_mem(mem_str: str) -> int:
    """Convert '128m' -> bytes integer for Docker API."""
    mem_str = mem_str.lower()
    if mem_str.endswith("m"):
        return int(mem_str[:-1]) * 1024 * 1024
    if mem_str.endswith("g"):
        return int(mem_str[:-1]) * 1024 * 1024 * 1024
    return int(mem_str)


def _error(msg: str) -> dict:
    return {
        "success": False,
        "error": msg,
        "stdout": [],
        "stderr": [],
        "exit_code": -1,
    }