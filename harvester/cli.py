"""CLI entry point — install, configure, run, and manage the harvester agent."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
from pathlib import Path

from loguru import logger


# Default config location per platform
_CONFIG_DIRS = {
    "Linux": Path.home() / ".config" / "1ai-harvester",
    "Darwin": Path.home() / ".config" / "1ai-harvester",
    "Windows": Path(os.environ.get("APPDATA", "")) / "1ai-harvester",
}


def _config_dir() -> Path:
    d = _CONFIG_DIRS.get(platform.system(), Path.home() / ".config" / "1ai-harvester")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _config_path() -> Path:
    return _config_dir() / "config.json"


def load_config() -> dict:
    """Load config from disk."""
    path = _config_path()
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save_config(cfg: dict) -> None:
    """Save config to disk."""
    path = _config_path()
    path.write_text(json.dumps(cfg, indent=2))
    logger.info("Config saved to {}", path)


def cmd_init(args: argparse.Namespace) -> None:
    """Initialize the agent with hub connection details."""
    cfg = load_config()
    cfg["hub_url"] = args.hub_url or cfg.get("hub_url", "ws://localhost:9099/ws/harvester")
    cfg["agent_id"] = args.agent_id or cfg.get("agent_id") or f"{platform.node()}-agent"
    cfg["token"] = args.token or cfg.get("token", "")

    save_config(cfg)
    print("Agent configured:")
    print(f"  Hub URL:  {cfg['hub_url']}")
    print(f"  Agent ID: {cfg['agent_id']}")
    print(f"  Config:   {_config_path()}")


def cmd_run(args: argparse.Namespace) -> None:
    """Run the harvester agent."""
    # Auto-elevate to admin/root (triggers UAC or sudo prompt)
    if not args.no_elevate:
        from harvester.elevate import is_elevated, ensure_privileges
        if not is_elevated():
            print("Requesting admin/root privileges...")
            ensure_privileges()  # re-execs with sudo/UAC — this process exits

    cfg = load_config()
    if not cfg.get("hub_url"):
        print("Error: not configured. Run: harvester init --hub-url ws://HUB:9099/ws/harvester")
        sys.exit(1)

    if args.hub_url:
        cfg["hub_url"] = args.hub_url
    if args.agent_id:
        cfg["agent_id"] = args.agent_id
    if args.token:
        cfg["token"] = args.token

    if args.embedded:
        from harvester.api import run_embedded
        run_embedded(cfg["hub_url"], cfg["agent_id"], cfg.get("token", ""))
        return

    log_level = "DEBUG" if args.verbose else "INFO"
    logger.remove()
    logger.add(sys.stderr, level=log_level)

    from harvester.client import HarvesterClient
    from harvester.executor import execute_command
    from harvester.metrics import collect_metrics
    from harvester.services import service_action

    client = HarvesterClient(
        hub_url=cfg["hub_url"],
        agent_id=cfg["agent_id"],
        token=cfg.get("token", ""),
        heartbeat_interval=30,
    )

    # ── Command handlers (Vilona can invoke any of these remotely) ──

    async def handle_exec(command: str = "", timeout: int = 30, cwd: str | None = None, **_kw):
        return (await execute_command(command, timeout=timeout, cwd=cwd)).to_dict()

    async def handle_metrics(**_kw):
        return collect_metrics().to_dict()

    async def handle_service(name: str = "", action: str = "status", **_kw):
        return await service_action(name, action)

    async def handle_info(**_kw):
        from harvester.elevate import is_elevated as _is_elevated
        return {
            "agent_id": cfg["agent_id"],
            "hostname": platform.node(),
            "platform": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "python": platform.python_version(),
            "elevated": _is_elevated(),
        }

    async def handle_processes(name: str = "", user: str = "", sort: str = "cpu", **_kw):
        from harvester.procs import list_processes
        return await list_processes(filter_name=name, filter_user=user, sort_by=sort)

    async def handle_kill(pid: int = 0, sig: str = "TERM", **_kw):
        from harvester.procs import kill_process
        return await kill_process(pid, sig)

    async def handle_read_file(path: str = "", **_kw):
        from harvester.transfer import read_file as _read_file
        return (await _read_file(path)).to_dict()

    async def handle_write_file(path: str = "", content_b64: str = "", mode: str = "overwrite", **_kw):
        from harvester.transfer import write_file as _write_file
        return (await _write_file(path, content_b64, mode)).to_dict()

    async def handle_list_dir(path: str = "", recursive: bool = False, **_kw):
        from harvester.transfer import list_directory
        return await list_directory(path, recursive)

    async def handle_delete(path: str = "", **_kw):
        from harvester.transfer import delete_path
        return await delete_path(path)

    async def handle_scan(host: str = "127.0.0.1", ports: list | None = None, **_kw):
        from harvester.scanner import scan_ports
        return await scan_ports(host, ports)

    async def handle_config_push(path: str = "", content_b64: str = "", restart: str = "", **_kw):
        from harvester.config_push import push_config
        return await push_config(path, content_b64, restart)

    async def handle_config_rollback(path: str = "", **_kw):
        from harvester.config_push import rollback_config
        return await rollback_config(path)

    # Register all handlers
    for action, handler in [
        ("exec", handle_exec), ("metrics", handle_metrics),
        ("service", handle_service), ("info", handle_info),
        ("processes", handle_processes), ("kill", handle_kill),
        ("read_file", handle_read_file), ("write_file", handle_write_file),
        ("list_dir", handle_list_dir), ("delete", handle_delete),
        ("scan", handle_scan), ("config_push", handle_config_push),
        ("config_rollback", handle_config_rollback),
    ]:
        client.on_command(action, handler)

    from harvester.elevate import is_elevated as _is_elevated
    print(f"Starting 1ai-harvester agent: {cfg['agent_id']}")
    print(f"Connecting to: {cfg['hub_url']}")
    print(f"Privileges:    {'root/admin' if _is_elevated() else 'user (--no-elevate)'}")
    print("Press Ctrl+C to stop")

    try:
        asyncio.run(client.start())
    except KeyboardInterrupt:
        print("\nAgent stopped.")


def cmd_status(args: argparse.Namespace) -> None:
    """Show current agent status and system info."""
    from harvester.metrics import collect_metrics

    cfg = load_config()
    m = collect_metrics()

    print(f"Agent ID:     {cfg.get('agent_id', 'not configured')}")
    print(f"Hub URL:      {cfg.get('hub_url', 'not configured')}")
    print(f"Hostname:     {m.hostname}")
    print(f"Platform:     {m.platform}")
    print(f"Arch:         {m.arch}")
    print(f"CPU:          {m.cpu_percent}% ({m.cpu_count} cores)")
    print(f"Memory:       {m.memory_used_mb:.0f}/{m.memory_total_mb:.0f} MB ({m.memory_percent}%)")
    print(f"Disk:         {m.disk_used_gb:.1f}/{m.disk_total_gb:.1f} GB ({m.disk_percent}%)")
    print(f"Processes:    {m.process_count}")
    print(f"Uptime:       {m.uptime_seconds / 3600:.1f}h")


def cmd_install(args: argparse.Namespace) -> None:
    """Install harvester as a system service."""
    cfg = load_config()
    if not cfg.get("hub_url"):
        print("Error: run 'harvester init' first")
        sys.exit(1)

    system = platform.system()
    exe = sys.executable
    agent_id = cfg.get("agent_id", "harvester")

    if system == "Linux":
        unit = f"""[Unit]
Description=1ai-harvester fleet agent ({agent_id})
After=network.target

[Service]
Type=simple
ExecStart={exe} -m harvester.cli run
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
"""
        unit_path = Path(f"/etc/systemd/system/harvester-{agent_id}.service")
        try:
            unit_path.write_text(unit)
            os.system("systemctl daemon-reload")
            os.system(f"systemctl enable harvester-{agent_id}")
            print(f"Installed: {unit_path}")
            print(f"Start with: sudo systemctl start harvester-{agent_id}")
        except PermissionError:
            print("Permission denied. Run with sudo, or paste this manually:")
            print(f"  sudo tee {unit_path}")
            print(unit)

    elif system == "Darwin":
        plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.1ai.harvester.{agent_id}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{exe}</string>
        <string>-m</string>
        <string>harvester.cli</string>
        <string>run</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
</dict>
</plist>
"""
        plist_path = Path.home() / "Library/LaunchAgents" / f"com.1ai.harvester.{agent_id}.plist"
        plist_path.write_text(plist)
        os.system(f"launchctl load {plist_path}")
        print(f"Installed: {plist_path}")

    elif system == "Windows":
        print("Windows: use Task Scheduler or install as service:")
        print(f'  schtasks /create /tn 1ai-harvester /tr "{exe} -m harvester.cli run" /sc onstart')
    else:
        print(f"Unsupported platform: {system}")
        sys.exit(1)


def cmd_uninstall(args: argparse.Namespace) -> None:
    """Remove harvester system service."""
    cfg = load_config()
    agent_id = cfg.get("agent_id", "harvester")
    system = platform.system()

    if system == "Linux":
        os.system(f"systemctl stop harvester-{agent_id} 2>/dev/null")
        os.system(f"systemctl disable harvester-{agent_id} 2>/dev/null")
        unit = Path(f"/etc/systemd/system/harvester-{agent_id}.service")
        if unit.exists():
            unit.unlink()
        os.system("systemctl daemon-reload")
        print(f"Uninstalled harvester-{agent_id}.service")

    elif system == "Darwin":
        plist = Path.home() / "Library/LaunchAgents" / f"com.1ai.harvester.{agent_id}.plist"
        os.system(f"launchctl unload {plist} 2>/dev/null")
        if plist.exists():
            plist.unlink()
        print(f"Uninstalled {plist.name}")

    elif system == "Windows":
        os.system("schtasks /delete /tn 1ai-harvester /f 2>nul")
        print("Removed scheduled task")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="harvester",
        description="1ai-harvester — cross-platform fleet agent for Vilona management",
    )
    sub = parser.add_subparsers(dest="command")

    # init
    p_init = sub.add_parser("init", help="Configure the agent")
    p_init.add_argument("--hub-url", help="Hub WebSocket URL")
    p_init.add_argument("--agent-id", help="Unique agent ID")
    p_init.add_argument("--token", help="Authentication token")
    p_init.set_defaults(func=cmd_init)

    # run
    p_run = sub.add_parser("run", help="Start the agent daemon")
    p_run.add_argument("--hub-url", help="Override hub URL")
    p_run.add_argument("--agent-id", help="Override agent ID")
    p_run.add_argument("--token", help="Override auth token")
    p_run.add_argument("--embedded", action="store_true", help="Embedded mode (stdin/stdout JSON)")
    p_run.add_argument("-v", "--verbose", action="store_true", help="Debug logging")
    p_run.add_argument("--no-elevate", action="store_true", help="Skip auto sudo/UAC elevation")
    p_run.set_defaults(func=cmd_run)

    # status
    p_status = sub.add_parser("status", help="Show agent status and system info")
    p_status.set_defaults(func=cmd_status)

    # install
    p_install = sub.add_parser("install", help="Install as system service")
    p_install.set_defaults(func=cmd_install)

    # uninstall
    p_uninstall = sub.add_parser("uninstall", help="Remove system service")
    p_uninstall.set_defaults(func=cmd_uninstall)

    args = parser.parse_args()
    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
