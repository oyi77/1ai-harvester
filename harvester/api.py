"""Embeddable API — start/stop harvester from any application.

Usage as library:
    import harvester

    # Start in background
    h = harvester.start(hub_url="ws://hub:9099/ws/harvester", agent_id="my-pc")

    # Use as module (no hub connection)
    metrics = harvester.metrics()
    result = harvester.exec("uname -a")
    svc = harvester.service("nginx", "status")

    # Stop
    h.stop()

Usage as child process (from any language):
    ./harvester --embedded --hub-url ws://hub:9099/ws/harvester
    # Communicates via stdin/stdout JSON lines
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from typing import Any, Optional

from harvester.executor import execute_command
from harvester.metrics import collect_metrics
from harvester.services import service_action


# ── Synchronous wrappers (for non-async callers) ────────────────────────────


def metrics() -> dict[str, Any]:
    """Collect system metrics (sync)."""
    return collect_metrics().to_dict()


def exec(command: str, timeout: int = 30, cwd: str | None = None) -> dict[str, Any]:
    """Execute a shell command (sync). Returns result dict."""
    loop = _get_loop()
    result = loop.run_until_complete(execute_command(command, timeout=timeout, cwd=cwd))
    return result.to_dict()


def service(name: str, action: str = "status") -> dict[str, Any]:
    """Manage a service (sync)."""
    loop = _get_loop()
    return loop.run_until_complete(service_action(name, action))


# ── Background daemon ───────────────────────────────────────────────────────


class HarvesterDaemon:
    """Manages a background harvester connection."""

    def __init__(self, thread: threading.Thread, stop_event: threading.Event):
        self._thread = thread
        self._stop_event = stop_event

    def stop(self) -> None:
        """Stop the background harvester."""
        self._stop_event.set()
        self._thread.join(timeout=10)

    @property
    def running(self) -> bool:
        return self._thread.is_alive()


def start(
    hub_url: str,
    agent_id: str,
    token: str = "",
    heartbeat_interval: int = 30,
) -> HarvesterDaemon:
    """Start the harvester as a background daemon thread.

    Returns a HarvesterDaemon handle to stop it later.
    """
    stop_event = threading.Event()

    def _run():
        asyncio.run(_async_run(hub_url, agent_id, token, heartbeat_interval, stop_event))

    thread = threading.Thread(target=_run, daemon=True, name=f"harvester-{agent_id}")
    thread.start()
    return HarvesterDaemon(thread, stop_event)


async def _async_run(
    hub_url: str,
    agent_id: str,
    token: str,
    heartbeat_interval: int,
    stop_event: threading.Event,
) -> None:
    from harvester.client import HarvesterClient

    client = HarvesterClient(
        hub_url=hub_url,
        agent_id=agent_id,
        token=token,
        heartbeat_interval=heartbeat_interval,
    )

    # Register handlers
    async def handle_exec(command: str = "", timeout: int = 30, cwd: str | None = None, **_kw):
        return (await execute_command(command, timeout=timeout, cwd=cwd)).to_dict()

    async def handle_metrics(**_kw):
        return collect_metrics().to_dict()

    async def handle_service(name: str = "", action: str = "status", **_kw):
        return await service_action(name, action)

    client.on_command("exec", handle_exec)
    client.on_command("metrics", handle_metrics)
    client.on_command("service", handle_service)

    # Run until stop_event
    run_task = asyncio.create_task(client.start())
    while not stop_event.is_set():
        await asyncio.sleep(1)
    await client.stop()
    run_task.cancel()


# ── Embedded mode (stdin/stdout JSON lines) ─────────────────────────────────


def run_embedded(hub_url: str, agent_id: str, token: str = "") -> None:
    """Run in embedded mode — reads JSON commands from stdin, writes results to stdout.

    For use as a child process from any language (Node.js, Go, Rust, etc.).

    Protocol:
        stdin:  {"action": "exec", "params": {"command": "ls"}}
        stdout: {"action": "exec", "result": {...}}
        stdout: {"type": "heartbeat", "metrics": {...}}
    """

    def _write(msg: dict) -> None:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    _write({"type": "ready", "agent_id": agent_id, "hub_url": hub_url})

    loop = _get_loop()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            cmd = json.loads(line)
        except json.JSONDecodeError:
            _write({"type": "error", "message": "invalid JSON"})
            continue

        action = cmd.get("action", "")
        params = cmd.get("params", {})

        try:
            if action == "exec":
                result = loop.run_until_complete(
                    execute_command(
                        params.get("command", ""),
                        timeout=params.get("timeout", 30),
                        cwd=params.get("cwd"),
                    )
                )
                _write({"action": action, "result": result.to_dict()})

            elif action == "metrics":
                _write({"action": action, "result": collect_metrics().to_dict()})

            elif action == "service":
                result = loop.run_until_complete(
                    service_action(params.get("name", ""), params.get("action", "status"))
                )
                _write({"action": action, "result": result})

            elif action == "info":
                import platform
                _write({"action": action, "result": {
                    "agent_id": agent_id,
                    "hostname": platform.node(),
                    "platform": f"{platform.system()} {platform.release()}",
                    "arch": platform.machine(),
                }})

            elif action == "quit":
                _write({"type": "bye"})
                break

            else:
                _write({"action": action, "result": {"success": False, "error": f"Unknown: {action}"}})

        except Exception as e:
            _write({"action": action, "result": {"success": False, "error": str(e)}})


# ── Helpers ──────────────────────────────────────────────────────────────────


_loop: Optional[asyncio.AbstractEventLoop] = None


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop
