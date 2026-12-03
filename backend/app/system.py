"""Version d'Atoll, mise à jour disponible et état du système de l'hôte (lecture seule).

Atoll ne se met pas à jour lui-même (il ne modifie jamais sa propre configuration Docker) : il signale la nouvelle version,
la mise à jour se fait avec `atoll update` sur le serveur. L'état de l'OS est lu dans le disque de l'hôte monté (FILES_HOST_ROOT).
"""
import asyncio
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
CACHE_SECONDS = 6 * 3600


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


class PowerBody(BaseModel):
    action: str
    confirm: bool = False


def make_router(host_root: str, fetch=fetch_tags, ctl_dir: str = "", guard=None, audit=None,
                read_only: bool = False, wait: float = 5.0) -> APIRouter:
    """`ctl_dir` : boîte aux lettres vers l'hôte (voir install.sh, atoll-power) ; `guard(request)` : refuse si pas administrateur."""
    r = APIRouter(prefix="/api/system")
    cache = {"at": -CACHE_SECONDS, "latest": None}
    can_power = lambda: bool(ctl_dir) and not read_only and os.access(ctl_dir, os.W_OK)  # noqa: E731

    @r.get("")
    async def system():
        if time.monotonic() - cache["at"] >= CACHE_SECONDS:
            cache["at"], cache["latest"] = time.monotonic(), latest_of(await fetch())
        return {"version": VERSION, "latest": cache["latest"], "update_available": is_newer(cache["latest"], VERSION),
                "power": can_power(), **host_info(host_root)}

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
        box = Path(ctl_dir)
        (box / ".power.tmp").write_text(body.action)
        os.replace(box / ".power.tmp", box / "power")  # atomique : le service ne lit jamais un fichier à moitié écrit
        end = time.monotonic() + wait
        while (box / "power").exists():  # le service de l'hôte supprime le fichier dès qu'il l'a lu
            if time.monotonic() > end:
                (box / "power").unlink(missing_ok=True)
                raise HTTPException(503, "Le service atoll-power ne répond pas sur le serveur : relance la commande d'installation")
            await asyncio.sleep(0.1)
        return {"accepted": body.action}

    return r
