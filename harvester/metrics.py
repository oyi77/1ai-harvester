"""System metrics collector — CPU, memory, disk, network, processes."""

from __future__ import annotations

import platform
import time
from dataclasses import dataclass, field
from typing import Any

import psutil


@dataclass(frozen=True)
class SystemMetrics:
    """Snapshot of system health."""

    hostname: str
    platform: str
    arch: str
    uptime_seconds: float
    cpu_percent: float
    cpu_count: int
    memory_total_mb: float
    memory_used_mb: float
    memory_percent: float
    swap_total_mb: float
    swap_used_mb: float
    disk_total_gb: float
    disk_used_gb: float
    disk_percent: float
    net_bytes_sent: int
    net_bytes_recv: int
    load_avg_1m: float
    load_avg_5m: float
    load_avg_15m: float
    process_count: int
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hostname": self.hostname,
            "platform": self.platform,
            "arch": self.arch,
            "uptime_seconds": self.uptime_seconds,
            "cpu_percent": self.cpu_percent,
            "cpu_count": self.cpu_count,
            "memory_total_mb": round(self.memory_total_mb, 1),
            "memory_used_mb": round(self.memory_used_mb, 1),
            "memory_percent": round(self.memory_percent, 1),
            "swap_total_mb": round(self.swap_total_mb, 1),
            "swap_used_mb": round(self.swap_used_mb, 1),
            "disk_total_gb": round(self.disk_total_gb, 2),
            "disk_used_gb": round(self.disk_used_gb, 2),
            "disk_percent": round(self.disk_percent, 1),
            "net_bytes_sent": self.net_bytes_sent,
            "net_bytes_recv": self.net_bytes_recv,
            "load_avg_1m": round(self.load_avg_1m, 2),
            "load_avg_5m": round(self.load_avg_5m, 2),
            "load_avg_15m": round(self.load_avg_15m, 2),
            "process_count": self.process_count,
            "timestamp": self.timestamp,
        }


def collect_metrics() -> SystemMetrics:
    """Collect current system metrics."""
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_usage("/")
    net = psutil.net_io_counters()
    load = psutil.getloadavg() if hasattr(psutil, "getloadavg") else (0.0, 0.0, 0.0)

    return SystemMetrics(
        hostname=platform.node(),
        platform=f"{platform.system()} {platform.release()}",
        arch=platform.machine(),
        uptime_seconds=time.time() - psutil.boot_time(),
        cpu_percent=psutil.cpu_percent(interval=0.5),
        cpu_count=psutil.cpu_count(logical=True),
        memory_total_mb=vm.total / (1024 * 1024),
        memory_used_mb=vm.used / (1024 * 1024),
        memory_percent=vm.percent,
        swap_total_mb=swap.total / (1024 * 1024),
        swap_used_mb=swap.used / (1024 * 1024),
        disk_total_gb=disk.total / (1024 ** 3),
        disk_used_gb=disk.used / (1024 ** 3),
        disk_percent=disk.percent,
        net_bytes_sent=net.bytes_sent,
        net_bytes_recv=net.bytes_recv,
        load_avg_1m=load[0],
        load_avg_5m=load[1],
        load_avg_15m=load[2],
        process_count=len(psutil.pids()),
    )
