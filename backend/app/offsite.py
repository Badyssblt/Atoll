"""Copie chiffrée hors site (restic) : état et lancement à la demande.

Les identifiants du dépôt restent sur le serveur (`atoll offsite`, fichier root) : Atoll ne les voit jamais. Il lit l'état publié par le
service de l'hôte (/ctl/offsite.json) et peut demander « run » (copie maintenant) par la boîte aux lettres /ctl/offsite.
Une copie de nuit part d'un minuteur systemd de l'hôte (voir install.sh). Administrateur seulement.
"""
import json
import os
import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .system import ask_host, hand_over

ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,60}$")
STALE_HOURS = 36  # un minuteur quotidien : au-delà d'un jour et demi, une copie a manqué


class ConfigBody(BaseModel):
    repo: str = Field(min_length=1, max_length=500)
    password: str = Field("", max_length=500)  # vide : on garde celui du serveur
    env: dict[str, str] = Field(default_factory=dict, max_length=20)
    paths: list[str] = Field(min_length=1, max_length=20)


def read_state(ctl_dir: str) -> dict | None:
    try:
        d = json.loads((Path(ctl_dir) / "offsite.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def problem(state: dict | None, now: float | None = None) -> str | None:
    """Texte d'alerte si la copie hors site est configurée mais en défaut, sinon None."""
    if not state or not state.get("configured") or state.get("running"):
        return None
    now = now if now is not None else time.time()
    last = state.get("last_success")
    if state.get("ok") is False:
        return f"Copie hors site échouée : {str(state.get('message', ''))[:160]}"
    if not last or now - last > STALE_HOURS * 3600:
        return "Aucune copie hors site réussie depuis plus d'un jour et demi" if last else "Aucune copie hors site réussie pour l'instant"
    return None


def make_router(ctl_dir: str, guard, audit, read_only: bool = False, wait: float = 5.0, settle: float = 150.0) -> APIRouter:
    r = APIRouter(prefix="/api/offsite")
    can = lambda: bool(ctl_dir) and os.access(ctl_dir, os.W_OK)  # noqa: E731

    @r.get("")
    def view(request: Request):
        guard(request)
        s = read_state(ctl_dir) if ctl_dir else None
        return {"available": can(), "read_only": read_only, "state": s, "problem": problem(s), "stale_hours": STALE_HOURS}

    @r.post("/run", status_code=202)
    async def run(request: Request):
        who = guard(request)
        if read_only:
            await audit.record(who, "offsite-run", "restic", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        s = read_state(ctl_dir)
        if not (s and s.get("configured")):
            raise HTTPException(409, "Pas configurée : lance « sudo atoll offsite » sur le serveur")
        if s.get("running"):
            raise HTTPException(409, "Une copie est déjà en cours")
        await hand_over(Path(ctl_dir), "offsite", "run", "atoll-offsite", wait)
        await audit.record(who, "offsite-run", "restic", "ok", "copie lancée")
        return {"started": True}

    @r.post("/config")
    async def config(body: ConfigBody, request: Request):
        """Enregistre le dépôt sur le serveur (fichier root, 0600) après l'avoir testé. Les identifiants ne sont jamais relus par Atoll."""
        who = guard(request)
        if read_only:
            await audit.record(who, "offsite-config", "restic", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        if (s := read_state(ctl_dir)) and s.get("running"):
            raise HTTPException(409, "Une copie est en cours")
        if bad := [k for k in body.env if not ENV_RE.match(k)]:
            raise HTTPException(400, f"Nom de variable invalide : {bad[0]}")
        if bad := [p for p in body.paths if not p.startswith("/")]:
            raise HTTPException(400, f"Chemin absolu attendu : {bad[0]}")
        st = await ask_host(Path(ctl_dir), "offsite-config", json.dumps(body.model_dump()), "atoll-offsite", wait, settle, private=True)
        if not st.get("ok"):
            await audit.record(who, "offsite-config", "restic", "refused", "dépôt refusé")
            raise HTTPException(400, str(st.get("message") or "Dépôt refusé"))
        await audit.record(who, "offsite-config", "restic", "ok", "dépôt enregistré")
        return {"ok": True}

    return r
