"""Version d'Atoll, mise à jour disponible et état du système de l'hôte.

Atoll ne se met pas à jour lui-même (il ne modifie jamais sa propre configuration Docker) : il surveille la sortie d'une nouvelle
version (flux temps réel `update`) et, sur demande de l'administrateur, dépose « X.Y.Z » dans la boîte aux lettres /ctl/update ;
le service `atoll-update` de l'hôte (root, voir install.sh) lance alors `atoll update --version X.Y.Z` et écrit sa progression dans
/ctl/update.status. L'état de l'OS est lu dans le disque de l'hôte monté (FILES_HOST_ROOT).
"""
import asyncio
import json
import os
import re
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

VERSION = os.getenv("ATOLL_VERSION", "dev")  # fixée à la construction de l'image (voir le Dockerfile)
TAGS_URL = "https://api.github.com/repos/Badyssblt/Atoll/tags"
SEMVER = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
CACHE_SECONDS = 30 * 60  # 48 interrogations par jour : sous la limite de GitHub (60 par heure sans jeton)
STATUS_TTL = 15 * 60     # un état « terminé » ou « échoué » plus ancien est oublié


def parse(version: str) -> tuple[int, ...] | None:
    m = SEMVER.fullmatch(version)
    return tuple(map(int, m.groups())) if m else None


def latest_of(tags: list[str]) -> str | None:
    found = [v for t in tags if (v := parse(t))]  # les versions d'essai (1.2.0-rc1) sont ignorées
    return ".".join(map(str, max(found))) if found else None


def is_newer(latest: str | None, current: str) -> bool | None:
    a, b = parse(latest or ""), parse(current)
    return a > b if a and b else None  # None : version inconnue (image « dev »)


async def fetch_tags() -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=5, headers={"User-Agent": "atoll"}) as c:
            r = await c.get(TAGS_URL, params={"per_page": 100})
            return [t["name"] for t in r.json()] if r.is_success else []
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return []


def host_info(root: str) -> dict:
    """Nom de l'OS, mises à jour en attente et redémarrage requis (Ubuntu/Debian), lus sur le disque de l'hôte."""
    if not root:
        return {}
    base = Path(root)

    def text(rel: str) -> str:
        try:
            return (base / rel).read_text(errors="replace")
        except OSError:
            return ""

    name = re.search(r'^PRETTY_NAME="?([^"\n]*)', text("etc/os-release"), re.M)
    pending = re.search(r"^(\d+) ", text("var/lib/update-notifier/updates-available"), re.M)
    return {"os": name.group(1) if name else None, "os_updates": int(pending.group(1)) if pending else None,
            "reboot_required": (base / "run/reboot-required").exists()}


ACTIONS = {"reboot": "redémarrage", "poweroff": "arrêt"}


class UpdateWatch:
    """Surveille la sortie d'une version d'Atoll et la progression d'une mise à jour lancée depuis l'interface."""

    def __init__(self, fetch=fetch_tags, ctl_dir: str = "", check_every: float = CACHE_SECONDS, status_ttl: float = STATUS_TTL,
                 poll: float = 5.0):
        self.fetch, self.ctl_dir, self.check_every, self.status_ttl, self.poll = fetch, ctl_dir, check_every, status_ttl, poll
        self.latest: str | None = None
        self._checked = -check_every
        self._last: dict | None = None
        self._subs: set[asyncio.Queue] = set()

    async def refresh(self) -> None:
        if time.monotonic() - self._checked >= self.check_every:
            self._checked = time.monotonic()
            self.latest = latest_of(await self.fetch()) or self.latest  # GitHub injoignable : on garde la dernière réponse connue

    def progress(self) -> dict:
        """État écrit par le service de l'hôte : idle | running | done | failed (+ version visée)."""
        if not self.ctl_dir:
            return {"state": "idle", "target": None}
        f = Path(self.ctl_dir) / "update.status"
        try:
            data = json.loads(f.read_text())
            fresh = time.time() - f.stat().st_mtime < self.status_ttl
            state = data.get("state")
        except (OSError, ValueError, AttributeError):
            return {"state": "idle", "target": None}
        if not fresh or state not in ("running", "done", "failed"):
            return {"state": "idle", "target": None}
        return {"state": state, "target": str(data.get("version") or "") or None}

    def view(self) -> dict:
        p = self.progress()
        return {"version": VERSION, "latest": self.latest, "update_available": is_newer(self.latest, VERSION),
                "update_state": p["state"], "update_target": p["target"]}

    async def tick(self) -> None:
        await self.refresh()
        v = self.view()
        if v != self._last:
            self._last = v
            for q in self._subs:
                if q.full():
                    q.get_nowait()  # le plus récent l'emporte
                q.put_nowait(v)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 — une panne ponctuelle ne doit pas arrêter la surveillance
                pass
            await asyncio.sleep(self.poll)

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._subs.add(q)
        try:
            yield f"data: {json.dumps(self.view())}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), timeout=15))}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subs.discard(q)


class PowerBody(BaseModel):
    action: str
    confirm: bool = False


class UpdateBody(BaseModel):
    confirm: bool = False


async def hand_over(box: Path, name: str, content: str, service: str, wait: float, private: bool = False) -> None:
    """Dépose `content` dans le fichier `name` de la boîte aux lettres et attend que le service de l'hôte le prenne.
    `private` : fichier lisible par le seul propriétaire (identifiants)."""
    tmp = box / f".{name}.tmp"
    if private:
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
    else:
        tmp.write_text(content)
    os.replace(box / f".{name}.tmp", box / name)  # atomique : le service ne lit jamais un fichier à moitié écrit
    end = time.monotonic() + wait
    while (box / name).exists():  # le service de l'hôte supprime le fichier dès qu'il l'a lu
        if time.monotonic() > end:
            (box / name).unlink(missing_ok=True)
            raise HTTPException(503, f"Le service {service} ne répond pas sur le serveur : relance la commande d'installation")
        await asyncio.sleep(0.1)


async def ask_host(box: Path, name: str, line: str, service: str, wait: float, settle: float, private: bool = False) -> dict:
    """Dépose `line` dans la boîte `name`, puis attend que le service de l'hôte réécrive `name.json` (état daté d'après le dépôt)."""
    start = int(time.time())
    await hand_over(box, name, line, service, wait, private)
    end = time.monotonic() + settle
    while time.monotonic() < end:
        try:
            st = json.loads((box / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = None
        if isinstance(st, dict) and st.get("at", 0) >= start:
            return st
        await asyncio.sleep(0.3)
    raise HTTPException(504, f"Le service {service} n'a pas répondu à temps")


def make_router(host_root: str, fetch=fetch_tags, ctl_dir: str = "", guard=None, audit=None,
                read_only: bool = False, wait: float = 5.0, watch: UpdateWatch | None = None) -> APIRouter:
    """`ctl_dir` : boîte aux lettres vers l'hôte (voir install.sh, atoll-power) ; `guard(request)` : refuse si pas administrateur."""
    r = APIRouter(prefix="/api/system")
    watch = watch or UpdateWatch(fetch, ctl_dir)
    can_power = lambda: bool(ctl_dir) and not read_only and os.access(ctl_dir, os.W_OK)  # noqa: E731

    @r.get("")
    async def system():
        await watch.refresh()
        v = watch.view()
        return {**v, "power": can_power(), **host_info(host_root)}

    @r.post("/power")
    async def power(body: PowerBody, request: Request):
        who = guard(request) if guard else "tailnet"
        if body.action not in ACTIONS:
            raise HTTPException(400, "Action inconnue")
        if read_only:
            await audit.record(who, "system-power", body.action, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        if not can_power():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        await audit.record(who, "system-power", body.action, "ok", ACTIONS[body.action])  # avant : le serveur peut s'arrêter tout de suite
        await hand_over(Path(ctl_dir), "power", body.action, "atoll-power", wait)
        return {"accepted": body.action}

    @r.post("/update")
    async def update(body: UpdateBody, request: Request):
        who = guard(request) if guard else "tailnet"
        if read_only:
            await audit.record(who, "system-update", "atoll", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        if not can_power():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        await watch.refresh()
        v = watch.view()
        if v["update_state"] == "running":
            raise HTTPException(409, "Une mise à jour est déjà en cours")
        if v["update_available"] is not True:
            raise HTTPException(400, "Atoll est déjà à jour")
        await audit.record(who, "system-update", "atoll", "ok", f"{v['version']} → {v['latest']}")  # avant : Atoll va redémarrer
        await hand_over(Path(ctl_dir), "update", v["latest"], "atoll-update", wait)
        return {"accepted": v["latest"]}

    return r
