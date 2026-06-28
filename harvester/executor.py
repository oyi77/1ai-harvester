"""Command executor — run shell commands with timeout and output capture."""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from typing import Any


# Blocked commands — dangerous operations that require explicit allow
_BLOCKED_PREFIXES = (
    "rm -rf /",
    "mkfs",
    "dd if=",
    ":(){ :|:& };:",  # fork bomb
    "chmod -R 777 /",
)


@dataclass(frozen=True)
class CommandResult:
    """Result of a command execution."""

    command: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "exit_code": self.exit_code,
            "stdout": self.stdout[-4096:],  # truncate
            "stderr": self.stderr[-2048:],
            "timed_out": self.timed_out,
            "elapsed_ms": round(self.elapsed_ms, 1),
        }


async def execute_command(
    command: str,
    timeout: int = 30,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> CommandResult:
    """Execute a shell command and return the result.

    Args:
        command: Shell command string.
        timeout: Max seconds to wait (default 30).
        cwd: Working directory.
        env: Extra environment variables.

    Returns:
        CommandResult with stdout, stderr, exit code.
    """
    import time

    # Safety check
    cmd_lower = command.strip().lower()
    for blocked in _BLOCKED_PREFIXES:
        if cmd_lower.startswith(blocked):
            return CommandResult(
                command=command,
                exit_code=-1,
                stdout="",
                stderr=f"BLOCKED: command matches dangerous pattern '{blocked}'",
                timed_out=False,
                elapsed_ms=0.0,
            )

    t0 = time.monotonic()
    timed_out = False

    if sys.platform == "win32":
        shell_cmd = ["cmd", "/c", command]
    else:
        shell_cmd = ["/bin/sh", "-c", command]

    proc_env = {**os.environ}
    if env:
        proc_env.update(env)

    try:
        proc = await asyncio.create_subprocess_exec(
            *shell_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=proc_env,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            timed_out = True
            stdout, stderr = b"", b"Command timed out"

        elapsed = (time.monotonic() - t0) * 1000
        return CommandResult(
            command=command,
            exit_code=proc.returncode or 0,
            stdout=stdout.decode(errors="replace"),
            stderr=stderr.decode(errors="replace"),
            timed_out=timed_out,
            elapsed_ms=elapsed,
        )
    except Exception as e:
        elapsed = (time.monotonic() - t0) * 1000
        return CommandResult(
            command=command,
            exit_code=-1,
            stdout="",
            stderr=str(e),
            timed_out=False,
            elapsed_ms=elapsed,
        )
