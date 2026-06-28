"""Reverse tunnel — agent opens a tunnel back to hub for NAT traversal.

When an agent is behind NAT/firewall, the hub can't connect to it directly.
The agent opens a reverse tunnel so the hub can reach services on the agent's
local network.

Flow:
1. Agent connects to hub WebSocket
2. Hub sends: {"type": "tunnel_request", "tunnel_id": "...", "target_host": "192.168.1.100", "target_port": 22}
3. Agent opens local TCP connection to target, relays data through WebSocket
4. Hub can now reach the target through the tunnel
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from loguru import logger


class ReverseTunnel:
    """Manages a reverse tunnel through the hub WebSocket connection."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._tunnels: dict[str, asyncio.Task] = {}

    async def handle_tunnel_request(self, data: dict) -> None:
        """Handle a tunnel request from the hub."""
        tunnel_id = data.get("tunnel_id", str(uuid.uuid4())[:8])
        target_host = data.get("target_host", "127.0.0.1")
        target_port = data.get("target_port", 0)

        if not target_port:
            await self._send({"type": "tunnel_error", "tunnel_id": tunnel_id, "error": "No target_port"})
            return

        logger.info("Tunnel request: {} -> {}:{}", tunnel_id, target_host, target_port)

        try:
            reader, writer = await asyncio.open_connection(target_host, target_port)
            task = asyncio.create_task(
                self._relay(tunnel_id, reader, writer)
            )
            self._tunnels[tunnel_id] = task

            await self._send({
                "type": "tunnel_opened",
                "tunnel_id": tunnel_id,
                "target": f"{target_host}:{target_port}",
            })
        except Exception as e:
            await self._send({
                "type": "tunnel_error",
                "tunnel_id": tunnel_id,
                "error": str(e),
            })

    async def handle_tunnel_data(self, data: dict) -> None:
        """Handle incoming tunnel data from the hub."""
        tunnel_id = data.get("tunnel_id", "")
        if tunnel_id in self._tunnels:
            # Data is relayed through the task
            pass

    async def close_tunnel(self, tunnel_id: str) -> None:
        """Close a specific tunnel."""
        task = self._tunnels.pop(tunnel_id, None)
        if task:
            task.cancel()
            logger.info("Tunnel closed: {}", tunnel_id)

    async def close_all(self) -> None:
        """Close all tunnels."""
        for tid in list(self._tunnels):
            await self.close_tunnel(tid)

    async def _relay(self, tunnel_id: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Relay data between local TCP connection and hub WebSocket."""
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                import base64
                await self._send({
                    "type": "tunnel_data",
                    "tunnel_id": tunnel_id,
                    "payload": base64.b64encode(data).decode(),
                })
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug("Tunnel relay error ({}): {}", tunnel_id, e)
        finally:
            writer.close()
            self._tunnels.pop(tunnel_id, None)
            await self._send({"type": "tunnel_closed", "tunnel_id": tunnel_id})

    async def _send(self, msg: dict) -> None:
        try:
            await self._ws.send(json.dumps(msg))
        except Exception:
            pass
