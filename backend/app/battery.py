"""Limiter la charge de la batterie (ménage la batterie d'un portable qui reste branché).

Atoll n'a aucun droit sur l'hôte : il dépose `limit BAT1 80` dans la boîte aux lettres /ctl/battery ; le service `atoll-battery`
(root, scripts/atoll-battery.py) revérifie le nom et le pourcentage puis écrit `charge_control_end_threshold` dans le noyau.
Administrateur seulement, audit. Le seuil actuel est lu par power.py (champs `limit` / `can_limit`).
"""
import asyncio
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .system import ask_host


class LimitBody(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z0-9_]{1,20}$")
    percent: int = Field(ge=50, le=100)


def make_router(ctl_dir: str, guard, audit, batteries, read_only: bool = False, wait: float = 5.0, settle: float = 30.0) -> APIRouter:
    """`batteries()` : relevé actuel (power.py) ; seules les batteries qui savent limiter leur charge sont acceptées."""
    r = APIRouter(prefix="/api/battery")
    lock = asyncio.Lock()

    @r.post("/limit")
    async def limit(body: LimitBody, request: Request):
        who = guard(request)
        if read_only:
            await audit.record(who, "battery-limit", body.name, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not any(b["name"] == body.name and b.get("can_limit") for b in await batteries()):
            raise HTTPException(404, "Cette batterie ne permet pas de limiter la charge")
        if not (ctl_dir and os.access(ctl_dir, os.W_OK)):
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        async with lock:
            st = await ask_host(Path(ctl_dir), "battery", f"limit {body.name} {body.percent}", "atoll-battery", wait, settle)
        await audit.record(who, "battery-limit", body.name, "ok" if st.get("ok") else "failed", f"{body.percent} % : {st.get('message', '')[:150]}")
        return st

    return r
