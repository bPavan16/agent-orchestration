import os
import aiofiles
import aiofiles.os
from pathlib import Path
from agent.tools.schemas import FileReadInput, FileWriteInput
import structlog

log = structlog.get_logger()

# Safety: restrict all file operations to these allowed base directories.
# Prevents path traversal attacks (../../etc/passwd etc.)
ALLOWED_DIRS: list[str] = [
    "/tmp/agent",
    os.environ.get("AGENT_WORKSPACE", "/tmp/agent_workspace"),
]


def _assert_safe_path(path: str) -> Path:
    """
    Resolve the path and verify it falls within an allowed directory.
    Raises ValueError if the resolved path escapes the sandbox.
    """
    resolved = Path(path).resolve()
    for allowed in ALLOWED_DIRS:
        try:
            resolved.relative_to(Path(allowed).resolve())
            return resolved
        except ValueError:
            continue
    raise ValueError(
        f"Path '{path}' is outside allowed directories: {ALLOWED_DIRS}. "
        "Set AGENT_WORKSPACE env var to expand the allowed workspace."
    )


async def read_file(path: str, encoding: str = "utf-8") -> dict:
    """
    Read a file from within the allowed workspace.
    Returns content, size, and line count.
    """
    safe_path = _assert_safe_path(path)

    if not await aiofiles.os.path.exists(str(safe_path)):
        return {"success": False, "error": f"File not found: {path}", "content": None}

    stat = await aiofiles.os.stat(str(safe_path))
    size_bytes = stat.st_size

    # Guard: refuse to read files > 10MB into memory
    if size_bytes > 10 * 1024 * 1024:
        return {
            "success": False,
            "error": f"File too large ({size_bytes} bytes). Max is 10MB.",
            "content": None,
        }

    async with aiofiles.open(str(safe_path), mode="r", encoding=encoding) as f:
        content = await f.read()

    log.info("file_read", path=str(safe_path), size_bytes=size_bytes)

    return {
        "success": True,
        "path": str(safe_path),
        "content": content,
        "size_bytes": size_bytes,
        "line_count": content.count("\n") + 1,
    }


async def write_file(path: str, content: str, mode: str = "write") -> dict:
    """
    Write or append to a file within the allowed workspace.
    Creates parent directories automatically.
    """
    safe_path = _assert_safe_path(path)

    # Create parent dirs if needed
    await aiofiles.os.makedirs(str(safe_path.parent), exist_ok=True)

    file_mode = "w" if mode == "write" else "a"

    async with aiofiles.open(str(safe_path), mode=file_mode, encoding="utf-8") as f:
        await f.write(content)

    stat = await aiofiles.os.stat(str(safe_path))
    log.info("file_write", path=str(safe_path), mode=mode, size_bytes=stat.st_size)

    return {
        "success": True,
        "path": str(safe_path),
        "mode": mode,
        "bytes_written": len(content.encode("utf-8")),
        "total_size_bytes": stat.st_size,
    }