"""Auto-update — check for new versions from hub, download, replace binary, restart.

The agent periodically checks the hub for a newer version.
If found, downloads the new binary, replaces itself, and restarts.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any, Optional

from loguru import logger


CURRENT_VERSION = "1.0.0"


@dataclass(frozen=True)
class UpdateInfo:
    """Available update information."""

    version: str
    download_url: str
    checksum: str
    size_bytes: int
    release_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "download_url": self.download_url,
            "checksum": self.checksum,
            "size_bytes": self.size_bytes,
            "release_notes": self.release_notes,
        }


async def check_for_update(hub_url: str, token: str = "") -> Optional[UpdateInfo]:
    """Check hub for a newer version.

    Returns UpdateInfo if update available, None if already latest.
    """
    import httpx

    api_url = hub_url.replace("ws://", "http://").replace("wss://", "https://")
    if "/ws/" in api_url:
        api_url = api_url.split("/ws/")[0]

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{api_url}/api/harvesters/update",
                headers={"Authorization": f"Bearer {token}"} if token else {},
                params={"current_version": CURRENT_VERSION, "platform": platform.system().lower()},
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("update_available"):
                    return UpdateInfo(
                        version=data["version"],
                        download_url=data["download_url"],
                        checksum=data.get("checksum", ""),
                        size_bytes=data.get("size_bytes", 0),
                        release_notes=data.get("release_notes", ""),
                    )
            return None
    except Exception as e:
        logger.debug("Update check failed: {}", e)
        return None


async def download_and_apply_update(update: UpdateInfo) -> bool:
    """Download new binary, verify checksum, replace current, restart.

    Returns True if update was applied (process will restart).
    """
    import httpx

    logger.info("Downloading update v{}...", update.version)

    # Determine current binary path
    if getattr(sys, "frozen", False):
        # Running as PyInstaller binary
        current_path = sys.executable
    else:
        current_path = shutil.which("harvester") or sys.executable

    # Download to temp file
    tmp_dir = tempfile.mkdtemp(prefix="harvester-update-")
    system = platform.system()
    ext = ".exe" if system == "Windows" else ""
    tmp_path = os.path.join(tmp_dir, f"harvester{ext}")

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            async with client.stream("GET", update.download_url) as resp:
                resp.raise_for_status()
                with open(tmp_path, "wb") as f:
                    async for chunk in resp.aiter_bytes(chunk_size=8192):
                        f.write(chunk)

        # Verify checksum
        if update.checksum:
            file_hash = hashlib.sha256(open(tmp_path, "rb").read()).hexdigest()
            if file_hash != update.checksum:
                logger.error("Checksum mismatch! Expected {}, got {}", update.checksum, file_hash)
                os.remove(tmp_path)
                return False

        # Make executable
        os.chmod(tmp_path, 0o755)

        # Replace current binary
        backup_path = current_path + ".bak"
        if os.path.exists(backup_path):
            os.remove(backup_path)
        shutil.copy2(current_path, backup_path)
        shutil.move(tmp_path, current_path)

        logger.info("Update applied. Restarting...")
        _restart_process(current_path)
        return True

    except Exception as e:
        logger.error("Update failed: {}", e)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return False


def _restart_process(binary_path: str) -> None:
    """Restart the current process with the same arguments."""
    args = sys.argv if not getattr(sys, "frozen", False) else [binary_path]
    logger.info("Restarting: {} {}", binary_path, " ".join(args[1:]))

    if platform.system() == "Windows":
        subprocess.Popen([binary_path] + args[1:])
        sys.exit(0)
    else:
        os.execv(binary_path, args)


async def auto_update_loop(hub_url: str, token: str = "", check_interval: int = 3600) -> None:
    """Periodically check for updates and apply them.

    Runs in background. Default check interval: 1 hour.
    """
    while True:
        await asyncio.sleep(check_interval)
        try:
            update = await check_for_update(hub_url, token)
            if update:
                logger.info("Update available: v{}", update.version)
                await download_and_apply_update(update)
        except Exception as e:
            logger.debug("Auto-update check failed: {}", e)
