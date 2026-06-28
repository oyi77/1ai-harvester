"""Log streaming — tail log files and stream to hub in real-time.

Supports:
- Tail any log file
- systemd journal streaming
- Docker container log streaming
- File rotation detection
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Callable, Coroutine, Optional

from loguru import logger


class LogStreamer:
    """Tails a log file and streams new lines to a callback."""

    def __init__(
        self,
        path: str,
        callback: Callable[[str], Coroutine],
        poll_interval: float = 1.0,
    ) -> None:
        self._path = Path(path)
        self._callback = callback
        self._poll_interval = poll_interval
        self._task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self) -> None:
        """Start streaming."""
        self._running = True
        self._task = asyncio.create_task(self._stream_loop())
        logger.info("Log streamer started: {}", self._path)

    async def stop(self) -> None:
        """Stop streaming."""
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    async def _stream_loop(self) -> None:
        """Tail the file and emit new lines."""
        if not self._path.exists():
            logger.warning("Log file not found: {}", self._path)
            return

        # Start from end of file
        with open(self._path, "r") as f:
            f.seek(0, 2)
            inode = os.fstat(f.fileno()).st_ino
            position = f.tell()

        while self._running:
            try:
                await asyncio.sleep(self._poll_interval)

                with open(self._path, "r") as f:
                    current_inode = os.fstat(f.fileno()).st_ino

                    # Detect rotation
                    if current_inode != inode:
                        logger.info("Log rotation detected: {}", self._path)
                        inode = current_inode
                        position = 0

                    f.seek(position)
                    new_lines = f.readlines()
                    position = f.tell()

                for line in new_lines:
                    line = line.rstrip("\n")
                    if line:
                        try:
                            await self._callback(line)
                        except Exception as e:
                            logger.debug("Log callback error: {}", e)

            except asyncio.CancelledError:
                break
            except FileNotFoundError:
                logger.warning("Log file disappeared: {}", self._path)
                await asyncio.sleep(5)
            except Exception as e:
                logger.debug("Log stream error: {}", e)


async def stream_journal(
    unit: str,
    callback: Callable[[str], Coroutine],
    lines: int = 0,
) -> None:
    """Stream systemd journal for a unit in real-time."""
    cmd = ["journalctl", "-u", unit, "-f", "--no-pager", "-o", "short-iso"]
    if lines:
        cmd.extend(["-n", str(lines)])

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        async for line in proc.stdout:
            decoded = line.decode(errors="replace").rstrip("\n")
            if decoded:
                try:
                    await callback(decoded)
                except Exception:
                    pass
    except asyncio.CancelledError:
        proc.kill()
    except Exception as e:
        logger.debug("Journal stream error: {}", e)


async def stream_docker_logs(
    container: str,
    callback: Callable[[str], Coroutine],
    tail: int = 100,
) -> None:
    """Stream Docker container logs in real-time."""
    cmd = ["docker", "logs", "-f", "--tail", str(tail), container]

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        async for line in proc.stdout:
            decoded = line.decode(errors="replace").rstrip("\n")
            if decoded:
                try:
                    await callback(decoded)
                except Exception:
                    pass
    except asyncio.CancelledError:
        proc.kill()
    except Exception as e:
        logger.debug("Docker log stream error: {}", e)
