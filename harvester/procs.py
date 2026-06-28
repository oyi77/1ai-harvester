"""Process management — kill, nice, set affinity, full process control."""

from __future__ import annotations

import signal
import sys
from typing import Any

import psutil


async def list_processes(
    filter_name: str = "",
    filter_user: str = "",
    sort_by: str = "cpu",
) -> list[dict[str, Any]]:
    """List all running processes with details.

    Args:
        filter_name: Filter by process name (substring match).
        filter_user: Filter by username.
        sort_by: Sort by "cpu", "memory", "pid", or "name".
    """
    procs = []
    for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent",
                                   "status", "create_time", "cmdline"]):
        try:
            info = p.info
            if filter_name and filter_name.lower() not in (info["name"] or "").lower():
                continue
            if filter_user and info.get("username") != filter_user:
                continue

            procs.append({
                "pid": info["pid"],
                "name": info["name"],
                "user": info.get("username", ""),
                "cpu_percent": info.get("cpu_percent", 0),
                "memory_percent": info.get("memory_percent", 0),
                "status": info.get("status", ""),
                "cmdline": " ".join(info.get("cmdline") or [])[:200],
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    sort_keys = {
        "cpu": lambda x: x.get("cpu_percent", 0),
        "memory": lambda x: x.get("memory_percent", 0),
        "pid": lambda x: x.get("pid", 0),
        "name": lambda x: x.get("name", ""),
    }
    key_fn = sort_keys.get(sort_by, sort_keys["cpu"])
    procs.sort(key=key_fn, reverse=(sort_by in ("cpu", "memory")))

    return procs


async def kill_process(pid: int, signal_name: str = "TERM") -> dict[str, Any]:
    """Kill a process by PID.

    Args:
        pid: Process ID.
        signal_name: Signal to send — "TERM", "KILL", "HUP", "INT", "STOP", "CONT".
    """
    sig_map = {
        "TERM": signal.SIGTERM,
        "KILL": signal.SIGKILL,
        "HUP": signal.SIGHUP,
        "INT": signal.SIGINT,
        "STOP": signal.SIGSTOP,
        "CONT": signal.SIGCONT,
    }

    if sys.platform == "win32":
        # Windows: only SIGKILL (terminate) and SIGTERM are supported
        sig_map = {"TERM": signal.SIGTERM, "KILL": signal.SIGTERM}

    sig = sig_map.get(signal_name.upper())
    if sig is None:
        return {"success": False, "error": f"Unknown signal: {signal_name}"}

    try:
        p = psutil.Process(pid)
        name = p.name()
        p.send_signal(sig)
        return {"success": True, "pid": pid, "name": name, "signal": signal_name}
    except psutil.NoSuchProcess:
        return {"success": False, "error": f"Process {pid} not found"}
    except psutil.AccessDenied:
        return {"success": False, "error": f"Permission denied for PID {pid}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def set_nice(pid: int, priority: int) -> dict[str, Any]:
    """Set process nice/priority value.

    Args:
        pid: Process ID.
        priority: Nice value (-20 to 19, lower = higher priority).
    """
    try:
        p = psutil.Process(pid)
        p.nice(priority)
        return {"success": True, "pid": pid, "name": p.name(), "nice": priority}
    except psutil.NoSuchProcess:
        return {"success": False, "error": f"Process {pid} not found"}
    except psutil.AccessDenied:
        return {"success": False, "error": f"Permission denied for PID {pid}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def set_affinity(pid: int, cpus: list[int]) -> dict[str, Any]:
    """Set CPU affinity for a process.

    Args:
        pid: Process ID.
        cpus: List of CPU indices to bind to.
    """
    try:
        p = psutil.Process(pid)
        p.cpu_affinity(cpus)
        return {"success": True, "pid": pid, "name": p.name(), "cpus": cpus}
    except psutil.NoSuchProcess:
        return {"success": False, "error": f"Process {pid} not found"}
    except psutil.AccessDenied:
        return {"success": False, "error": f"Permission denied for PID {pid}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


async def get_process_details(pid: int) -> dict[str, Any]:
    """Get detailed info about a specific process."""
    try:
        p = psutil.Process(pid)
        with p.oneshot():
            return {
                "pid": p.pid,
                "name": p.name(),
                "exe": p.exe() if hasattr(p, "exe") else "",
                "cmdline": " ".join(p.cmdline())[:500],
                "user": p.username(),
                "status": p.status(),
                "cpu_percent": p.cpu_percent(),
                "memory_percent": p.memory_percent(),
                "memory_mb": p.memory_info().rss / (1024 * 1024),
                "nice": p.nice(),
                "threads": p.num_threads(),
                "create_time": p.create_time(),
                "cwd": p.cwd() if hasattr(p, "cwd") else "",
                "connections": [
                    {"fd": c.fd, "type": c.type, "laddr": f"{c.laddr.ip}:{c.laddr.port}",
                     "raddr": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else "",
                     "status": c.status}
                    for c in (p.connections() or [])[:20]
                ],
            }
    except psutil.NoSuchProcess:
        return {"success": False, "error": f"Process {pid} not found"}
    except psutil.AccessDenied:
        return {"success": False, "error": f"Permission denied for PID {pid}"}
    except Exception as e:
        return {"success": False, "error": str(e)}
