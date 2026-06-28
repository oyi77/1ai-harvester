"""1ai-harvester — cross-platform fleet agent for Vilona management.

Usage as library:
    import harvester

    # System access (sync wrappers)
    m = harvester.metrics()
    r = harvester.exec("uname -a")
    s = harvester.service("nginx")

    # Background daemon (connects to hub)
    h = harvester.start(hub_url="ws://hub:9099/ws/harvester", agent_id="my-pc")
    h.stop()

Usage as CLI:
    harvester run                    # auto-elevates to root/admin
    harvester run --no-elevate       # skip elevation
    harvester run --embedded         # stdin/stdout JSON mode
    harvester status
    harvester install / uninstall

From any language (child process):
    ./harvester run --embedded --hub-url ws://HUB:9099/ws/harvester
    stdin:  {"action":"exec","params":{"command":"ls"}}
    stdout: {"action":"exec","result":{...}}
"""

from harvester.api import HarvesterDaemon, exec, metrics, run_embedded, service, start

__all__ = ["metrics", "exec", "service", "start", "run_embedded", "HarvesterDaemon"]
