import asyncio
import json
import os
from datetime import datetime, timezone

from .docker_client import DockerClient, DockerUnavailable
from .services import build_service, totals


def host_memory() -> int | None:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


class Collector:
    """Prend un instantané des conteneurs à intervalle régulier."""

    def __init__(self, docker: DockerClient, interval: float = 5.0, concurrency: int = 10, protected: tuple = ()):
        self.docker = docker
        self.protected = protected
        self.interval = interval
        self._sem = asyncio.Semaphore(concurrency)
        self.snapshot: dict | None = None
        self._subs: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None

    async def _one(self, item: dict, now: datetime) -> dict:
        async with self._sem:
            try:
                inspect = await self.docker.inspect(item["Id"])
                stats = await self.docker.stats(item["Id"]) if item.get("State") == "running" else None
            except DockerUnavailable:
                inspect = stats = None
        svc = build_service(item, inspect, stats, now)
        svc["protected"] = svc["protected"] or svc["name"] in self.protected
        return svc

    async def refresh(self) -> dict:
        now = datetime.now(timezone.utc)
        try:
            items = await self.docker.list_containers()
        except DockerUnavailable:
            snap = dict(self.snapshot or {"services": [], "totals": None})
            snap.update(error="docker_unreachable", updated_at=now.isoformat())
        else:
            services = await asyncio.gather(*(self._one(i, now) for i in items))
            services.sort(key=lambda s: (s["group"], s["name"]))
            snap = {
                "services": services,
                "totals": totals(services, host_memory()),
                "error": None,
                "updated_at": now.isoformat(),
            }
        self.snapshot = snap
        for q in self._subs:
            if q.full():
                q.get_nowait()
            q.put_nowait(snap)
        return snap

    async def _loop(self):
        while True:
            await self.refresh()
            await asyncio.sleep(self.interval)

    def start(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
        await self.docker.aclose()

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._subs.add(q)
        try:
            if self.snapshot:
                yield f"data: {json.dumps(self.snapshot)}\n\n"
            while True:
                try:
                    snap = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(snap)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subs.discard(q)
