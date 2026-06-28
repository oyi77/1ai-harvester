"""Port scanner — scan local ports and discover services.

Scans localhost (and optionally LAN) for open ports and identifies services.
"""

from __future__ import annotations

import asyncio
import socket
from typing import Any


# Common service names by port
_KNOWN_PORTS = {
    22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS", 80: "HTTP",
    110: "POP3", 143: "IMAP", 443: "HTTPS", 993: "IMAPS", 995: "POP3S",
    3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 8080: "HTTP-Alt",
    8443: "HTTPS-Alt", 27017: "MongoDB", 9090: "Prometheus", 3000: "Grafana/Node",
    5000: "Flask/Docker", 7070: "CF-Router", 9099: "1ai-Hub", 9222: "Chrome DevTools",
}


async def scan_port(host: str, port: int, timeout: float = 1.0) -> bool:
    """Check if a single port is open."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout,
        )
        writer.close()
        await writer.wait_closed()
        return True
    except (asyncio.TimeoutError, ConnectionRefusedError, OSError):
        return False


async def scan_ports(
    host: str = "127.0.0.1",
    ports: list[int] | None = None,
    timeout: float = 0.5,
    concurrency: int = 100,
) -> list[dict[str, Any]]:
    """Scan a range of ports on a host.

    Args:
        host: Target host.
        ports: Specific ports to scan. Default: common ports 1-10000.
        timeout: Connection timeout per port.
        concurrency: Max concurrent connections.
    """
    if ports is None:
        # Default: scan common ports
        ports = sorted(set(
            list(range(1, 1024)) +  # Well-known
            list(_KNOWN_PORTS.keys()) +  # Known services
            [3000, 3001, 3100, 3306, 4000, 4001, 4002, 5000, 5173, 5174,
             5432, 6379, 6565, 7070, 8000, 8001, 8080, 8100, 8200, 8501,
             8502, 8889, 9090, 9099, 9100, 9222, 27017]
        ))

    semaphore = asyncio.Semaphore(concurrency)
    results = []

    async def _check(port: int) -> None:
        async with semaphore:
            is_open = await scan_port(host, port, timeout)
            if is_open:
                service = _KNOWN_PORTS.get(port, "")
                try:
                    service = socket.getservbyport(port, "tcp") or service
                except OSError:
                    pass
                results.append({
                    "port": port,
                    "open": True,
                    "service": service,
                    "host": host,
                })

    await asyncio.gather(*[_check(p) for p in ports])
    results.sort(key=lambda x: x["port"])
    return results


async def scan_lan(subnet: str = "192.168.1", timeout: float = 0.3) -> list[dict[str, Any]]:
    """Scan LAN subnet for hosts with common ports open.

    Args:
        subnet: First 3 octets (e.g. "192.168.1").
        timeout: Connection timeout.
    """
    hosts = []
    semaphore = asyncio.Semaphore(50)

    async def _check_host(ip: str) -> None:
        async with semaphore:
            # Quick check: try SSH (22) and HTTP (80)
            for port in [22, 80, 443]:
                if await scan_port(ip, port, timeout):
                    hosts.append({
                        "ip": ip,
                        "port": port,
                        "service": _KNOWN_PORTS.get(port, ""),
                    })
                    break  # Host is alive, stop checking

    await asyncio.gather(*[_check_host(f"{subnet}.{i}") for i in range(1, 255)])
    hosts.sort(key=lambda x: int(x["ip"].split(".")[-1]))
    return hosts
