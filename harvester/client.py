"""WebSocket client — connects agent to 1ai-hub with auto-reconnect."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Coroutine

import websockets
from loguru import logger


class HarvesterClient:
    """WebSocket client that connects to 1ai-hub and handles commands.

    Protocol:
    - Agent sends: {"type": "register", "agent_id": "...", "token": "...", "metrics": {...}}
    - Hub sends:   {"type": "command", "id": "...", "action": "...", "params": {...}}
    - Agent sends: {"type": "result", "id": "...", "result": {...}}
    - Agent sends: {"type": "heartbeat", "metrics": {...}} (every 30s)
    """

    def __init__(
        self,
        hub_url: str,
        agent_id: str,
        token: str,
        heartbeat_interval: int = 30,
    ) -> None:
        self._hub_url = hub_url
        self._agent_id = agent_id
        self._token = token
        self._heartbeat_interval = heartbeat_interval
        self._ws: Any = None
        self._running = False
        self._handlers: dict[str, Callable[..., Coroutine]] = {}

    def on_command(self, action: str, handler: Callable[..., Coroutine]) -> None:
        """Register a handler for a command action."""
        self._handlers[action] = handler

    async def start(self) -> None:
        """Connect and run forever with auto-reconnect."""
        self._running = True
        while self._running:
            try:
                await self._connect_and_run()
            except Exception as e:
                logger.warning("Connection lost: {}. Reconnecting in 5s...", e)
                await asyncio.sleep(5)

    async def stop(self) -> None:
        """Disconnect gracefully."""
        self._running = False
        if self._ws:
            await self._ws.close()

    async def _connect_and_run(self) -> None:
        """Connect to hub, register, then process messages."""
        logger.info("Connecting to hub at {}...", self._hub_url)

        async with websockets.connect(
            self._hub_url,
            additional_headers={"Authorization": f"Bearer {self._token}"},
            ping_interval=20,
            ping_timeout=10,
        ) as ws:
            self._ws = ws
            logger.info("Connected to hub")

            # Register
            from harvester.metrics import collect_metrics
            metrics = collect_metrics()
            await ws.send(json.dumps({
                "type": "register",
                "agent_id": self._agent_id,
                "token": self._token,
                "hostname": metrics.hostname,
                "platform": metrics.platform,
                "arch": metrics.arch,
                "metrics": metrics.to_dict(),
            }))

            # Start heartbeat task
            heartbeat_task = asyncio.create_task(self._heartbeat_loop(ws))

            try:
                async for message in ws:
                    try:
                        data = json.loads(message)
                        await self._handle_message(ws, data)
                    except json.JSONDecodeError:
                        logger.warning("Invalid JSON from hub: {}", message[:100])
                    except Exception as e:
                        logger.error("Error handling message: {}", e)
            finally:
                heartbeat_task.cancel()

    async def _heartbeat_loop(self, ws: Any) -> None:
        """Send periodic heartbeats with system metrics."""
        from harvester.metrics import collect_metrics

        while True:
            await asyncio.sleep(self._heartbeat_interval)
            try:
                metrics = collect_metrics()
                await ws.send(json.dumps({
                    "type": "heartbeat",
                    "agent_id": self._agent_id,
                    "metrics": metrics.to_dict(),
                }))
            except Exception as e:
                logger.warning("Heartbeat failed: {}", e)
                break

    async def _handle_message(self, ws: Any, data: dict) -> None:
        """Handle a message from the hub."""
        msg_type = data.get("type")

        if msg_type == "command":
            action = data.get("action", "")
            cmd_id = data.get("id", "")
            params = data.get("params", {})

            logger.info("Command received: {} (id={})", action, cmd_id)

            handler = self._handlers.get(action)
            if handler:
                try:
                    result = await handler(**params)
                    await ws.send(json.dumps({
                        "type": "result",
                        "id": cmd_id,
                        "agent_id": self._agent_id,
                        "result": result,
                    }))
                except Exception as e:
                    await ws.send(json.dumps({
                        "type": "result",
                        "id": cmd_id,
                        "agent_id": self._agent_id,
                        "result": {"success": False, "error": str(e)},
                    }))
            else:
                await ws.send(json.dumps({
                    "type": "result",
                    "id": cmd_id,
                    "agent_id": self._agent_id,
                    "result": {"success": False, "error": f"Unknown action: {action}"},
                }))

        elif msg_type == "ping":
            await ws.send(json.dumps({"type": "pong", "agent_id": self._agent_id}))

        else:
            logger.debug("Unknown message type: {}", msg_type)
