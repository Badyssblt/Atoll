"""Exposer une app du Centre d'apps sur Internet (Tailscale Funnel).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne (`scan`, `on 8443 3001`, `off 8443`) dans la boîte aux lettres /ctl/expose ;
le service `atoll-expose` (root, scripts/atoll-expose.py) revérifie le port contre `docker ps`, appelle `tailscale funnel` et écrit
l'état dans /ctl/expose.json. Administrateur seulement, confirmation, audit. Sans authentification devant l'app : voir docs/SECURITY.md.
"""
import asyncio
import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import ask_host

PUBLIC_PORTS = (8443, 10000)  # Funnel n'accepte que 443, 8443 et 10000 ; le 443 reste à Atoll (tailscale serve)


def read_state(ctl_dir: str) -> dict | None:
    try:
        data = json.loads((Path(ctl_dir) / "expose.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class OnBody(BaseModel):
    app: str
    port: int
    confirm: bool = False


class OffBody(BaseModel):
    port: int


def make_router(ctl_dir: str, guard, audit, candidates, read_only: bool = False, wait: float = 5.0, settle: float = 90.0) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403 ; `candidates()` : apps installées avec une interface web [{id, name, web_port}]."""
    r = APIRouter(prefix="/api/expose")
    can = lambda: bool(ctl_dir) and os.access(ctl_dir, os.W_OK)  # noqa: E731
    lock = asyncio.Lock()

    async def order(line: str) -> dict:
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        async with lock:
            return await ask_host(Path(ctl_dir), "expose", line, "atoll-expose", wait, settle)

    @r.get("")
    async def view(request: Request):
        guard(request)
        try:
            apps = await candidates()
        except Exception:  # noqa: BLE001 — Docker injoignable : la page s'affiche quand même
            apps = []
        return {"available": can(), "read_only": read_only, "ports": list(PUBLIC_PORTS), "apps": apps,
                "state": read_state(ctl_dir) if ctl_dir else None}

    @r.post("/scan")
    async def scan(request: Request):
        guard(request)
        return await order("scan")

    @r.post("")
    async def expose(body: OnBody, request: Request):
        who = guard(request)
        if body.port not in PUBLIC_PORTS:
            raise HTTPException(400, f"Port public : {' ou '.join(map(str, PUBLIC_PORTS))}")
        if read_only:
            await audit.record(who, "expose-on", body.app[:60], "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        app = next((a for a in await candidates() if a["id"] == body.app), None)
        if not app:
            await audit.record(who, "expose-on", body.app[:60], "refused", "app inconnue ou non installée")
            raise HTTPException(404, "App inconnue, non installée ou sans interface web")
        st = await order(f"on {body.port} {app['web_port']}")
        await audit.record(who, "expose-on", app["id"], "ok" if st.get("ok") else "failed", f"port {body.port} : {st.get('message', '')[:150]}")
        return st

    @r.post("/off")
    async def unexpose(body: OffBody, request: Request):
        who = guard(request)
        if body.port not in PUBLIC_PORTS:
            raise HTTPException(400, "Port public inconnu")
        if read_only:
            await audit.record(who, "expose-off", str(body.port), "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        st = await order(f"off {body.port}")
        await audit.record(who, "expose-off", str(body.port), "ok" if st.get("ok") else "failed", st.get("message", "")[:150])
        return st

    return r
