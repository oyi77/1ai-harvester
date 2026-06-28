"""File transfer — send/receive files between agents via hub relay.

Supports:
- Upload from local agent to hub (temporary storage)
- Download from hub to local agent
- Direct agent-to-agent transfer via hub relay
- Recursive directory transfer
"""

from __future__ import annotations

import base64
import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger


MAX_CHUNK_SIZE = 1024 * 1024  # 1MB per chunk


@dataclass(frozen=True)
class TransferResult:
    """Result of a file transfer operation."""

    success: bool
    path: str
    size_bytes: int
    checksum: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "path": self.path,
            "size_bytes": self.size_bytes,
            "checksum": self.checksum,
            "error": self.error,
        }


async def read_file(path: str, offset: int = 0, length: int = 0) -> TransferResult:
    """Read a file and return base64-encoded content.

    Args:
        path: File path to read.
        offset: Byte offset to start from.
        length: Number of bytes to read (0 = entire file).
    """
    try:
        p = Path(path).resolve()
        if not p.exists():
            return TransferResult(success=False, path=path, size_bytes=0, checksum="", error="File not found")
        if not p.is_file():
            return TransferResult(success=False, path=path, size_bytes=0, checksum="", error="Not a file")

        with open(p, "rb") as f:
            if offset:
                f.seek(offset)
            data = f.read(length) if length else f.read()

        checksum = hashlib.sha256(data).hexdigest()
        return TransferResult(
            success=True,
            path=str(p),
            size_bytes=len(data),
            checksum=checksum,
        )
    except Exception as e:
        return TransferResult(success=False, path=path, size_bytes=0, checksum="", error=str(e))


async def write_file(path: str, data_b64: str, mode: str = "overwrite") -> TransferResult:
    """Write base64-encoded data to a file.

    Args:
        path: Destination file path.
        data_b64: Base64-encoded file content.
        mode: "overwrite" or "append".
    """
    try:
        data = base64.b64decode(data_b64)
        p = Path(path).resolve()

        # Create parent directories
        p.parent.mkdir(parents=True, exist_ok=True)

        flag = "ab" if mode == "append" else "wb"
        with open(p, flag) as f:
            f.write(data)

        checksum = hashlib.sha256(data).hexdigest()
        logger.info("Wrote {} bytes to {}", len(data), path)
        return TransferResult(
            success=True,
            path=str(p),
            size_bytes=len(data),
            checksum=checksum,
        )
    except Exception as e:
        return TransferResult(success=False, path=path, size_bytes=0, checksum="", error=str(e))


async def list_directory(path: str, recursive: bool = False) -> dict[str, Any]:
    """List directory contents."""
    try:
        p = Path(path).resolve()
        if not p.exists():
            return {"success": False, "error": "Path not found"}
        if not p.is_dir():
            return {"success": False, "error": "Not a directory"}

        entries = []
        if recursive:
            for item in p.rglob("*"):
                stat = item.stat()
                entries.append({
                    "path": str(item),
                    "name": item.name,
                    "type": "dir" if item.is_dir() else "file",
                    "size": stat.st_size if item.is_file() else 0,
                    "modified": stat.st_mtime,
                })
        else:
            for item in p.iterdir():
                stat = item.stat()
                entries.append({
                    "path": str(item),
                    "name": item.name,
                    "type": "dir" if item.is_dir() else "file",
                    "size": stat.st_size if item.is_file() else 0,
                    "modified": stat.st_mtime,
                })

        return {"success": True, "path": str(p), "entries": entries, "count": len(entries)}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def delete_path(path: str) -> dict[str, Any]:
    """Delete a file or directory."""
    try:
        p = Path(path).resolve()
        if not p.exists():
            return {"success": False, "error": "Path not found"}

        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()

        logger.info("Deleted: {}", path)
        return {"success": True, "deleted": str(p)}
    except Exception as e:
        return {"success": False, "error": str(e)}
