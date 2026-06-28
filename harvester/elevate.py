"""Privilege escalation — auto-request admin/root on startup.

On Windows: triggers UAC dialog (ShellExecuteW "runas")
On Linux/macOS: re-execs with sudo (prompts for password)

When binding harvester into another app, the app should call
`ensure_privileges()` early — before any privileged operations.

Usage:
    from harvester.elevate import ensure_privileges, is_elevated

    if not is_elevated():
        ensure_privileges()  # Will prompt UAC/sudo and re-exec
"""

from __future__ import annotations

import os
import platform
import sys
from loguru import logger


def is_elevated() -> bool:
    """Check if the current process has admin/root privileges."""
    system = platform.system()

    if system == "Windows":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    else:
        return os.geteuid() == 0


def ensure_privileges() -> None:
    """Ensure the process is running with admin/root privileges.

    If not elevated:
    - Windows: re-launches with ShellExecuteW "runas" (UAC dialog)
    - Linux/macOS: re-execs with sudo (prompts for password)

    After re-exec, the original process exits.
    """
    if is_elevated():
        logger.debug("Already running with admin/root privileges")
        return

    system = platform.system()
    logger.info("Not running as admin/root. Requesting elevation...")

    if system == "Windows":
        _elevate_windows()
    elif system in ("Linux", "Darwin"):
        _elevate_unix()
    else:
        logger.warning("Unsupported platform for auto-elevation: {}", system)
        logger.warning("Please re-run manually with admin/root privileges")


def _elevate_windows() -> None:
    """Re-launch with UAC prompt on Windows."""
    import ctypes

    script = sys.argv[0]
    # If running as `python -m harvester.cli`, build the full command
    if "harvester" in script or "-m" in sys.argv:
        exe = sys.executable

    logger.info("Requesting Windows UAC elevation...")
    try:
        # ShellExecuteW with "runas" triggers UAC dialog
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, f'-m harvester.cli {" ".join(sys.argv[1:])}', None, 1
        )
        if ret <= 32:
            logger.error("UAC elevation failed (code {})", ret)
            sys.exit(1)
        # Exit the non-elevated process
        sys.exit(0)
    except Exception as e:
        logger.error("Windows elevation failed: {}", e)
        sys.exit(1)


def _elevate_unix() -> None:
    """Re-exec with sudo on Linux/macOS."""
    logger.info("Requesting sudo elevation (you may be prompted for password)...")

    # Build the command to re-exec
    args = [sys.executable] + sys.argv

    try:
        # Replace the current process with sudo version
        os.execvp("sudo", ["sudo"] + args)
    except FileNotFoundError:
        logger.error("sudo not found. Please install sudo or run as root manually.")
        sys.exit(1)
    except PermissionError:
        logger.error("Permission denied. Please run with sudo manually.")
        sys.exit(1)
    except Exception as e:
        logger.error("Unix elevation failed: {}", e)
        sys.exit(1)


def drop_privileges(uid: int = 0, gid: int = 0) -> None:
    """Drop root privileges (for operations that don't need root).

    Only works on Unix. No-op on Windows or if not root.
    """
    if platform.system() == "Windows":
        return
    if not is_elevated():
        return
    if uid == 0 or gid == 0:
        logger.warning("Refusing to drop to root (uid=0/gid=0)")
        return

    try:
        os.setgid(gid)
        os.setuid(uid)
        logger.info("Dropped privileges to uid={} gid={}", uid, gid)
    except Exception as e:
        logger.error("Failed to drop privileges: {}", e)
