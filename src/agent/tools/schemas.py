from pydantic import BaseModel, Field
from typing import Literal


class WebSearchInput(BaseModel):
    query: str = Field(..., description="Search query string")
    max_results: int = Field(default=5, ge=1, le=20)


class FileReadInput(BaseModel):
    path: str = Field(..., description="Absolute file path to read")
    encoding: str = Field(default="utf-8")


class FileWriteInput(BaseModel):
    path: str = Field(..., description="Absolute file path to write")
    content: str = Field(..., description="Content to write")
    mode: Literal["write", "append"] = "write"


class CodeExecutionInput(BaseModel):
    code: str = Field(..., description="Code to execute in isolated Docker container")
    language: Literal["python", "javascript"] = "python"
    timeout_seconds: int = Field(default=30, ge=1, le=120)

class HTTPRequestInput(BaseModel):
    url: str = Field(..., description="Target URL")
    method: Literal["GET", "POST", "PUT", "DELETE"] = "GET"
    headers: dict = Field(default_factory=dict)
    body: dict | None = None
    timeout_seconds: int = Field(default=10, ge=1, le=60)