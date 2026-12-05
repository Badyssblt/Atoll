"""Services de l'hôte (Unity, serveur de jeu…) : démarrer, arrêter, redémarrer depuis l'app Services.

Atoll n'a aucun droit sur l'hôte : il parle au service `atoll-services` (scripts/host-services.py) par un socket Unix. Ce service ne
connaît que la liste blanche du fichier `~/.config/atoll/host-services` de l'utilisateur ; Atoll n'envoie jamais de commande,
seulement un nom et start / stop / restart. Réservé à l'administrateur, refusé en lecture seule, écrit au journal.
"""
import asyncio
import json
import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$")
ACTIONS = {"start": "démarré", "stop": "arrêté", "restart": "redémarré"}


class HostError(Exception):
    pass


class HostServices:
    """Client du socket Unix du service de l'hôte (une connexion par ordre)."""

    def __init__(self, sock: str):
        self.sock = sock

    @property
    def configured(self) -> bool:
        return bool(self.sock)

    async def call(self, req: dict, timeout: float = 100) -> dict:
        try:
            r, w = await asyncio.wait_for(asyncio.open_unix_connection(self.sock), 3)
            try:
                w.write((json.dumps(req) + "\n").encode())
                await w.drain()
                line = await asyncio.wait_for(r.readline(), timeout)
            finally:
                w.close()
            reply = json.loads(line or b"{}")
        except (OSError, asyncio.TimeoutError, ValueError, AttributeError):
            raise HostError("Le service atoll-services ne répond pas sur le serveur : relance la commande d'installation d'Atoll.")
        if "error" in reply:
            raise HostError(str(reply["error"]))
        return reply


class ActionBody(BaseModel):
    confirm: bool = False


def make_router(hs: HostServices, audit, actor_of, read_only: bool, guard) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403."""
    r = APIRouter(prefix="/api/hostsvc")

    @r.get("")
    async def view(request: Request):
        try:
            guard(request)
        except HTTPException:
            return {"available": False, "read_only": read_only, "services": []}  # invité : la section n'existe pas pour lui
        try:
            reply = await hs.call({"op": "list"}, 10) if hs.configured else {"services": []}
        except HostError:
            return {"available": False, "read_only": read_only, "services": []}
        return {"available": True, "read_only": read_only, "services": reply.get("services", [])}

    @r.post("/{name}/{action}")
    async def act(name: str, action: str, request: Request, body: ActionBody | None = None):
        who = guard(request)
        if not NAME_RE.match(name) or action not in ACTIONS:
            raise HTTPException(404, "Service ou action inconnue")
        if read_only:
            await audit.record(who, f"hostsvc-{action}", name, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if action != "start" and not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            await hs.call({"op": "do", "name": name, "action": action})
        except HostError as e:
            await audit.record(who, f"hostsvc-{action}", name, "failed", str(e)[:200])
            raise HTTPException(404 if "inconnu" in str(e) else 502, str(e))
        await audit.record(who, f"hostsvc-{action}", name, "ok")
        return {"ok": True, "message": f"{name} {ACTIONS[action]}"}

    return r
