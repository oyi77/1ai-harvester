"""Config push — deploy configuration files to agents from hub.

Supports:
- Push a config file to a path on the agent
- Push to multiple paths at once
- Restart affected services after push
- Rollback to previous version
"""

from __future__ import annotations

import base64
import hashlib
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger


# Backup directory for config rollback
_BACKUP_DIR = Path("/var/lib/1ai-harvester/config-backups")


async def push_config(path: str, content_b64: str, restart_service: str = "") -> dict[str, Any]:
    """Push a config file to the agent.

    Args:
        path: Destination file path.
        content_b64: Base64-encoded file content.
        restart_service: Optional service to restart after push.
    """
    try:
        p = Path(path).resolve()
        content = base64.b64decode(content_b64)

        # Backup existing file
        if p.exists():
            _backup(p)

        # Write new config
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        checksum = hashlib.sha256(content).hexdigest()

        logger.info("Config pushed: {} ({} bytes)", path, len(content))

        result: dict[str, Any] = {
            "success": True,
            "path": str(p),
            "size_bytes": len(content),
            "checksum": checksum,
            "timestamp": datetime.now().isoformat(),
        }

        # Restart service if requested
        if restart_service:
            from harvester.services import service_action
            svc_result = await service_action(restart_service, "restart")
            result["restart"] = svc_result

        return result

    except Exception as e:
        return {"success": False, "error": str(e)}


async def push_configs(files: list[dict[str, str]], restart_service: str = "") -> dict[str, Any]:
    """Push multiple config files at once.

    Args:
        files: List of {"path": "...", "content_b64": "..."} dicts.
        restart_service: Optional service to restart after all files are pushed.
    """
    results = []
    for f in files:
        r = await push_config(f["path"], f["content_b64"])
        results.append(r)

    all_ok = all(r.get("success") for r in results)

    result: dict[str, Any] = {
        "success": all_ok,
        "files": results,
        "count": len(results),
        "succeeded": sum(1 for r in results if r.get("success")),
    }

    if restart_service and all_ok:
        from harvester.services import service_action
        svc_result = await service_action(restart_service, "restart")
        result["restart"] = svc_result

    return result


async def rollback_config(path: str) -> dict[str, Any]:
    """Rollback a config file to its previous version."""
    try:
        p = Path(path).resolve()
        backup = _backup_path(p)

        if not backup.exists():
            return {"success": False, "error": "No backup found"}

        shutil.copy2(backup, p)
        logger.info("Config rolled back: {}", path)
        return {"success": True, "path": str(p), "restored_from": str(backup)}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def list_backups() -> list[dict[str, Any]]:
    """List all config backups."""
    if not _BACKUP_DIR.exists():
        return []

    backups = []
    for f in sorted(_BACKUP_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if f.is_file():
            backups.append({
                "name": f.name,
                "path": f.name.replace("___", "/"),
                "size": f.stat().st_size,
                "modified": f.stat().st_mtime,
            })
    return backups


def _backup(path: Path) -> None:
    """Create a backup of a config file."""
    backup = _backup_path(path)
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
    logger.debug("Backed up: {} -> {}", path, backup)


def _backup_path(path: Path) -> Path:
    """Get the backup path for a config file."""
    safe_name = str(path).replace("/", "___")
    return _BACKUP_DIR / safe_name
