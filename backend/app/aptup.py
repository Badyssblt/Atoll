"""Mises à jour du système de l'hôte (apt) depuis l'interface.

Atoll n'a aucun droit sur l'hôte : il dépose « check » ou « upgrade » dans la boîte aux lettres /ctl/apt ; le service `atoll-apt`
(root, scripts/atoll-apt.py, voir install.sh) lance alors apt-get et écrit son état dans /ctl/apt.json, que ce module lit.
Le redémarrage passe par /api/system/power (déjà confirmé et audité). Réservé à l'administrateur, refusé en lecture seule.
"""
import json
import os
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import hand_over

STALE_RUNNING = 3 * 3600  # un « en cours » plus vieux a perdu son service (coupure, plantage) : on le dit échoué


def tail_log(ctl_dir: str, lines: int = 25) -> list[str]:
    try:
        with open(Path(ctl_dir) / "apt.log", "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 8192))
            return f.read().decode("utf-8", "replace").splitlines()[-lines:]
    except OSError:
        return []


def read_status(ctl_dir: str, now: float | None = None) -> dict:
    """Dernier état écrit par le service de l'hôte ; `{"state": "unknown"}` tant qu'aucune recherche n'a eu lieu."""
    if not ctl_dir:
        return {"state": "unknown"}
    try:
        data = json.loads((Path(ctl_dir) / "apt.json").read_text())
    except (OSError, ValueError):
        return {"state": "unknown"}
    if not isinstance(data, dict) or data.get("state") not in ("running", "done", "failed"):
        return {"state": "unknown"}
    if data["state"] == "running":
        data = {**data, "log": tail_log(ctl_dir)}  # progression en direct : le service écrit apt.log au fur et à mesure
        if (now or time.time()) - data.get("started", 0) > STALE_RUNNING:
            data = {**data, "state": "failed", "log": [*data["log"], "Le service de mise à jour ne répond plus."]}
    return data


class UpgradeBody(BaseModel):
    confirm: bool = False


def make_router(ctl_dir: str, guard, audit, read_only: bool = False, wait: float = 5.0) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403."""
    r = APIRouter(prefix="/api/apt")
    can = lambda: bool(ctl_dir) and not read_only and os.access(ctl_dir, os.W_OK)  # noqa: E731

    async def ask(request: Request, word: str):
        who = guard(request)
        if read_only:
            await audit.record(who, f"apt-{word}", "système", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        if read_status(ctl_dir)["state"] == "running":
            raise HTTPException(409, "Une opération est déjà en cours")
        return who

    @r.get("")
    async def view(request: Request):
        guard(request)
        return {"available": can(), "read_only": read_only, **read_status(ctl_dir)}

    @r.post("/check")
    async def check(request: Request):
        who = await ask(request, "check")
        await audit.record(who, "apt-check", "système", "ok")
        await hand_over(Path(ctl_dir), "apt", "check", "atoll-apt", wait)
        return {"accepted": "check"}

    @r.post("/upgrade")
    async def upgrade(body: UpgradeBody, request: Request):
        who = await ask(request, "upgrade")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        n = len(read_status(ctl_dir).get("upgradable", []))
        await audit.record(who, "apt-upgrade", "système", "ok", f"{n} paquet{'s' if n > 1 else ''}")
        await hand_over(Path(ctl_dir), "apt", "upgrade", "atoll-apt", wait)
        return {"accepted": "upgrade"}

    return r
