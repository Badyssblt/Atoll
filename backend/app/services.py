"""Transforme les réponses Docker en objets « service » pour l'interface."""
from datetime import datetime, timedelta, timezone

RESTART_WINDOW = timedelta(hours=24)


def cpu_percent(stats: dict) -> float:
    cpu, pre = stats.get("cpu_stats", {}), stats.get("precpu_stats", {})
    cpu_delta = cpu.get("cpu_usage", {}).get("total_usage", 0) - pre.get(
        "cpu_usage", {}
    ).get("total_usage", 0)
    sys_delta = cpu.get("system_cpu_usage", 0) - pre.get("system_cpu_usage", 0)
    if cpu_delta <= 0 or sys_delta <= 0:
        return 0.0
    cpus = cpu.get("online_cpus") or len(cpu.get("cpu_usage", {}).get("percpu_usage") or []) or 1
    return round(cpu_delta / sys_delta * cpus * 100, 1)


def memory_bytes(stats: dict) -> int:
    mem = stats.get("memory_stats", {})
    usage = mem.get("usage", 0)
    s = mem.get("stats", {})
    cache = s.get("inactive_file", s.get("total_inactive_file", 0))
    return max(usage - cache, 0)


def parse_time(value: str | None) -> datetime | None:
    if not value or value.startswith("0001"):
        return None
    value = value.rstrip("Z")
    if "." in value:
        head, frac = value.split(".")
        value = f"{head}.{frac[:6]}"
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def status_of(state: str, health: str | None, restarts: int, started: datetime | None, now: datetime) -> str:
    """Retourne : running | stopped | restarted | warning."""
    if state != "running":
        return "stopped"
    if health == "unhealthy":
        return "warning"
    if restarts > 0 and started and now - started < RESTART_WINDOW:
        return "restarted"
    return "running"


def public_ports(ports: list[dict]) -> list[int]:
    return sorted({p["PublicPort"] for p in ports if p.get("PublicPort")})


def build_service(item: dict, inspect: dict | None, stats: dict | None, now: datetime) -> dict:
    labels = item.get("Labels") or {}
    state = item.get("State", "")
    inspect = inspect or {}
    st = inspect.get("State", {})
    health = (st.get("Health") or {}).get("Status")
    started = parse_time(st.get("StartedAt"))
    restarts = inspect.get("RestartCount", 0)
    status = status_of(state, health, restarts, started, now)
    running = state == "running"
    return {
        "id": item["Id"][:12],
        "name": item["Names"][0].lstrip("/"),
        "group": labels.get("homelab.group")
        or labels.get("com.docker.compose.project")
        or "Autres",
        "description": labels.get("homelab.description") or item.get("Image", ""),
        "icon": labels.get("homelab.icon") or "box",
        "state": state,
        "status": status,
        "health": health,
        "restarts": restarts,
        "started_at": started.isoformat() if started else None,
        "ports": public_ports(item.get("Ports") or []),
        "protected": labels.get("homelab.protected") == "true",
        "cpu": cpu_percent(stats) if running and stats else None,
        "memory": memory_bytes(stats) if running and stats else None,
    }


def totals(services: list[dict], host_memory: int | None) -> dict:
    return {
        "total": len(services),
        "running": sum(s["status"] in ("running", "restarted", "warning") for s in services),
        "stopped": sum(s["status"] == "stopped" for s in services),
        "watch": [s["name"] for s in services if s["status"] in ("warning", "restarted")],
        "memory_used": sum(s["memory"] or 0 for s in services),
        "memory_total": host_memory,
    }
