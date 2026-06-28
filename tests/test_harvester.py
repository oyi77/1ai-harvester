"""Tests for 1ai-harvester agent components."""

import pytest

from harvester.metrics import SystemMetrics, collect_metrics
from harvester.executor import execute_command
from harvester.services import ServiceStatus, service_action


# ── Metrics ──────────────────────────────────────────────────────────────────


def test_system_metrics_dataclass():
    m = SystemMetrics(
        hostname="test", platform="Linux", arch="x86_64", uptime_seconds=100,
        cpu_percent=50.0, cpu_count=4, memory_total_mb=8000, memory_used_mb=4000,
        memory_percent=50.0, swap_total_mb=1000, swap_used_mb=100,
        disk_total_gb=100, disk_used_gb=50, disk_percent=50.0,
        net_bytes_sent=1000, net_bytes_recv=2000,
        load_avg_1m=1.0, load_avg_5m=0.5, load_avg_15m=0.3, process_count=100,
    )
    d = m.to_dict()
    assert d["hostname"] == "test"
    assert d["cpu_percent"] == 50.0
    assert d["memory_percent"] == 50.0


def test_collect_metrics_returns_snapshot():
    m = collect_metrics()
    assert isinstance(m, SystemMetrics)
    assert m.hostname  # non-empty
    assert m.cpu_count >= 1
    assert m.memory_total_mb > 0


# ── Command Executor ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_execute_simple_command():
    result = await execute_command("echo hello")
    assert result.exit_code == 0
    assert "hello" in result.stdout
    assert not result.timed_out


@pytest.mark.asyncio
async def test_execute_command_with_error():
    result = await execute_command("ls /nonexistent_dir_xyz")
    assert result.exit_code != 0
    assert result.stderr  # some error output


@pytest.mark.asyncio
async def test_execute_blocked_command():
    result = await execute_command("rm -rf / --no-preserve-root")
    assert result.exit_code == -1
    assert "BLOCKED" in result.stderr


@pytest.mark.asyncio
async def test_execute_command_timeout():
    result = await execute_command("sleep 10", timeout=1)
    assert result.timed_out is True


@pytest.mark.asyncio
async def test_command_result_to_dict():
    result = await execute_command("echo test")
    d = result.to_dict()
    assert "command" in d
    assert "exit_code" in d
    assert "stdout" in d
    assert "elapsed_ms" in d


# ── Service Manager ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_service_action_unknown_service():
    """Status of a non-existent service returns running=False."""
    result = await service_action("nonexistent_service_xyz_123", "status")
    assert result["name"] == "nonexistent_service_xyz_123"
    assert result["running"] is False


@pytest.mark.asyncio
async def test_service_action_invalid_action():
    """Invalid action returns error."""
    result = await service_action("test", "explode")
    assert result.get("success") is False or "not supported" in result.get("error", "")


def test_service_status_dataclass():
    s = ServiceStatus(name="nginx", running=True, pid=1234, manager="systemd")
    d = s.to_dict()
    assert d["name"] == "nginx"
    assert d["running"] is True
    assert d["pid"] == 1234
