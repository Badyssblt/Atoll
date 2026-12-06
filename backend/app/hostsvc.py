"""Services de l'hôte (Unity, serveur de jeu…) : démarrer, arrêter, redémarrer depuis l'app Services ; processus, journal du système et
tâches planifiées (mêmes règles : service de l'hôte, jamais de commande libre venant d'Atoll sauf les tâches, désactivées par défaut).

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


class BuildBody(BaseModel):
    stop_editor: bool = False
    confirm: bool = False


class KillBody(BaseModel):
    token: str | None = None
    sig: str = "TERM"
    name: str = ""
    confirm: bool = False


class TaskBody(BaseModel):
    id: str | None = None
    name: str
    schedule: str
    command: str
    enabled: bool = True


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

    # --- Build Unity (déclaré avant /{name}/{action}, qui capterait /unity-build/cancel) ---
    @r.get("/unity-build")
    async def unity_status(request: Request):
        return await read(request, {"op": "unity_status"})

    @r.post("/unity-build")
    async def unity_build(request: Request, body: BuildBody | None = None):
        body = body or BuildBody()
        # Arrêter l'éditeur ouvert perd ce qui n'est pas enregistré : confirmation obligatoire dans ce cas.
        who = writable(request, "unity-build", "unity", not body.stop_editor or body.confirm)
        return await host_call(who, "unity-build", "unity", {"op": "unity_build", "stop_editor": body.stop_editor},
                               "éditeur arrêté" if body.stop_editor else "", timeout=150)

    @r.post("/unity-build/cancel")
    async def unity_cancel(request: Request, body: ActionBody | None = None):
        who = writable(request, "unity-build-cancel", "unity", bool(body and body.confirm))
        return await host_call(who, "unity-build-cancel", "unity", {"op": "unity_cancel"})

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

    # --- Processus, journal, tâches : lecture pour l'administrateur ; écritures confirmées, auditées, refusées en lecture seule ---
    async def host_call(who: str, action: str, target: str, req: dict, detail: str = "", timeout: float = 20) -> dict:
        try:
            out = await hs.call(req, timeout)
        except HostError as e:
            await audit.record(who, action, target, "failed", str(e)[:200])
            raise HTTPException(404 if "inconnu" in str(e) else 502 if "ne répond pas" in str(e) else 400, str(e))
        await audit.record(who, action, target, "ok", detail)
        return out

    def writable(request: Request, action: str, target: str, confirm: bool = True) -> str:
        who = guard(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        if not confirm:
            raise HTTPException(409, "confirmation_required")
        return who

    async def read(request: Request, req: dict, timeout: float = 20) -> dict:
        guard(request)
        try:
            return await hs.call(req, timeout)
        except HostError as e:
            raise HTTPException(502 if "ne répond pas" in str(e) else 400, str(e))

    @r.get("/procs")
    async def procs(request: Request):
        return await read(request, {"op": "ps"})

    @r.post("/procs/{pid}/kill")
    async def kill(pid: int, body: KillBody, request: Request):
        who = writable(request, "proc-kill", str(pid), body.confirm)
        if body.sig not in ("TERM", "KILL"):
            raise HTTPException(400, "Signal inconnu")
        await host_call(who, "proc-kill", f"{pid} {body.name[:40]}".strip(), {"op": "kill", "pid": pid, "token": body.token, "sig": body.sig}, body.sig)
        return {"ok": True}

    @r.get("/journal")
    async def journal(request: Request, unit: str = "", priority: int | None = None, since: str = "", grep: str = "", lines: int = 200):
        return await read(request, {"op": "journal", "unit": unit or None, "priority": priority, "since": since or None, "grep": grep or None, "lines": lines}, 40)

    @r.get("/tasks")
    async def tasks(request: Request):
        return await read(request, {"op": "tasks"})

    @r.put("/tasks")
    async def save_task(body: TaskBody, request: Request):
        who = writable(request, "task-save", body.name)
        out = await host_call(who, "task-save", body.name[:60], {"op": "task_save", "task": body.model_dump()},
                              f"{body.schedule} · {body.command[:80]}")
        return out

    @r.delete("/tasks/{tid}")
    async def delete_task(tid: str, request: Request, body: ActionBody | None = None):
        who = writable(request, "task-delete", tid, bool(body and body.confirm))
        return await host_call(who, "task-delete", tid, {"op": "task_delete", "id": tid})

    @r.post("/tasks/{tid}/run")
    async def run_task(tid: str, request: Request, body: ActionBody | None = None):
        who = writable(request, "task-run", tid, bool(body and body.confirm))
        return await host_call(who, "task-run", tid, {"op": "task_run", "id": tid})

    @r.get("/tasks/{tid}/history")
    async def task_history(tid: str, request: Request):
        return await read(request, {"op": "task_history", "id": tid})

    return r
