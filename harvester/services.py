"""Service manager — cross-platform service lifecycle control.

Supports: systemd (Linux), launchctl (macOS), sc (Windows), pm2, docker.
"""

from __future__ import annotations

import asyncio
import platform
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ServiceStatus:
    """Status of a managed service."""

    name: str
    running: bool
    pid: int | None
    manager: str  # "systemd" | "pm2" | "docker" | "launchctl" | "sc" | "unknown"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "running": self.running,
            "pid": self.pid,
            "manager": self.manager,
            "detail": self.detail,
        }


def _detect_manager(name: str) -> str:
    """Detect which service manager manages a given service."""
    system = platform.system()

    # Check pm2 first (cross-platform)
    try:
        result = subprocess.run(
            ["pm2", "describe", name],
            capture_output=True, timeout=5,
        )
        if result.returncode == 0:
            return "pm2"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # Check docker
    try:
        result = subprocess.run(
            ["docker", "inspect", name],
            capture_output=True, timeout=5,
        )
        if result.returncode == 0:
            return "docker"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    if system == "Linux":
        return "systemd"
    elif system == "Darwin":
        return "launchctl"
    elif system == "Windows":
        return "sc"

    return "unknown"


async def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    """Run a command and return (exit_code, stdout, stderr)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode or 0, stdout.decode(), stderr.decode()
    except asyncio.TimeoutError:
        return -1, "", "timeout"
    except FileNotFoundError:
        return -1, "", f"command not found: {cmd[0]}"
    except Exception as e:
        return -1, "", str(e)


async def service_action(name: str, action: str) -> dict[str, Any]:
    """Execute a lifecycle action on a service.

    Actions: start, stop, restart, status, logs, enable, disable.
    """
    manager = _detect_manager(name)

    if action == "status":
        return (await _get_status(name, manager)).to_dict()

    if action == "logs":
        return await _get_logs(name, manager)

    # Map actions to commands per manager
    cmd_map = {
        "systemd": {
            "start": ["systemctl", "start", name],
            "stop": ["systemctl", "stop", name],
            "restart": ["systemctl", "restart", name],
            "enable": ["systemctl", "enable", name],
            "disable": ["systemctl", "disable", name],
        },
        "pm2": {
            "start": ["pm2", "start", name],
            "stop": ["pm2", "stop", name],
            "restart": ["pm2", "restart", name],
        },
        "docker": {
            "start": ["docker", "start", name],
            "stop": ["docker", "stop", name],
            "restart": ["docker", "restart", name],
        },
        "launchctl": {
            "start": ["launchctl", "start", name],
            "stop": ["launchctl", "stop", name],
        },
        "sc": {
            "start": ["sc", "start", name],
            "stop": ["sc", "stop", name],
        },
    }

    cmds = cmd_map.get(manager, {})
    cmd = cmds.get(action)
    if cmd is None:
        return {
            "success": False,
            "error": f"Action '{action}' not supported for manager '{manager}'",
            "manager": manager,
        }

    code, stdout, stderr = await _run_cmd(cmd)
    return {
        "success": code == 0,
        "action": action,
        "name": name,
        "manager": manager,
        "exit_code": code,
        "stdout": stdout[:1024],
        "stderr": stderr[:512],
    }


async def _get_status(name: str, manager: str) -> ServiceStatus:
    """Get the current status of a service."""
    if manager == "systemd":
        code, stdout, _ = await _run_cmd(
            ["systemctl", "is-active", name]
        )
        running = stdout.strip() == "active"
        pid_code, pid_out, _ = await _run_cmd(
            ["systemctl", "show", name, "--property=MainPID"]
        )
        pid = None
        if pid_code == 0 and "=" in pid_out:
            try:
                pid = int(pid_out.split("=")[1].strip())
            except ValueError:
                pass
        return ServiceStatus(name=name, running=running, pid=pid, manager=manager)

    elif manager == "pm2":
        code, stdout, _ = await _run_cmd(["pm2", "jlist"])
        import json
        try:
            procs = json.loads(stdout)
            for p in procs:
                if p.get("name") == name:
                    return ServiceStatus(
                        name=name,
                        running=p.get("pm2_env", {}).get("status") == "online",
                        pid=p.get("pid"),
                        manager=manager,
                    )
        except Exception:
            pass
        return ServiceStatus(name=name, running=False, pid=None, manager=manager)

    elif manager == "docker":
        code, stdout, _ = await _run_cmd(
            ["docker", "inspect", "--format", "{{.State.Running}}", name]
        )
        running = stdout.strip() == "true"
        pid_code, pid_out, _ = await _run_cmd(
            ["docker", "inspect", "--format", "{{.State.Pid}}", name]
        )
        pid = None
        try:
            pid = int(pid_out.strip()) if pid_out.strip() != "0" else None
        except ValueError:
            pass
        return ServiceStatus(name=name, running=running, pid=pid, manager=manager)

    return ServiceStatus(name=name, running=False, pid=None, manager="unknown")


async def _get_logs(name: str, manager: str, lines: int = 100) -> dict[str, Any]:
    """Get recent log lines from a service."""
    if manager == "systemd":
        code, stdout, stderr = await _run_cmd(
            ["journalctl", "-u", name, "-n", str(lines), "--no-pager"]
        )
    elif manager == "pm2":
        code, stdout, stderr = await _run_cmd(
            ["pm2", "logs", name, "--nostream", "--lines", str(lines)]
        )
    elif manager == "docker":
        code, stdout, stderr = await _run_cmd(
            ["docker", "logs", "--tail", str(lines), name]
        )
    else:
        return {"success": False, "error": f"Logs not supported for '{manager}'"}

    return {
        "success": code == 0,
        "name": name,
        "manager": manager,
        "logs": (stdout + stderr).split("\n")[-lines:],
    }
