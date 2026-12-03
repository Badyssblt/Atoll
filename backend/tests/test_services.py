from datetime import datetime, timezone

from app.services import cpu_percent, memory_bytes, status_of, parse_time, public_ports, totals

from .conftest import stats

NOW = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)


def test_cpu_percent():
    # delta cpu 100 / delta sys 1000 * 2 cpus * 100 = 20 %
    assert cpu_percent(stats()) == 20.0


def test_cpu_zero_when_no_delta():
    assert cpu_percent(stats(cpu=100)) == 0.0


def test_memory_ignores_cache():
    assert memory_bytes(stats()) == 100_000_000


def test_parse_time_nanoseconds_and_zero():
    assert parse_time("2026-12-03T08:00:00.123456789Z").hour == 8
    assert parse_time("0001-01-01T00:00:00Z") is None


def test_status_running_stopped_warning_restarted():
    old = parse_time("2020-01-01T00:00:00Z")
    recent = parse_time("2026-12-03T06:00:00Z")
    assert status_of("exited", None, 0, old, NOW) == "stopped"
    assert status_of("running", "unhealthy", 0, old, NOW) == "warning"
    assert status_of("running", None, 2, recent, NOW) == "restarted"
    assert status_of("running", None, 2, old, NOW) == "running"
    assert status_of("running", "healthy", 0, recent, NOW) == "running"


def test_public_ports_unique_sorted():
    ports = [{"PublicPort": 3000}, {"PublicPort": 2222}, {"PublicPort": 3000}, {"PrivatePort": 80}]
    assert public_ports(ports) == [2222, 3000]


def test_totals():
    svc = [{"status": "running", "memory": 10, "name": "a"},
           {"status": "warning", "memory": 5, "name": "b"},
           {"status": "stopped", "memory": None, "name": "c"}]
    t = totals(svc, 100)
    assert (t["total"], t["running"], t["stopped"], t["watch"], t["memory_used"]) == (3, 2, 1, ["b"], 15)
