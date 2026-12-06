"""Routes des sessions Claude Code et des demandes de permission."""
import asyncio
import json

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from .audit import Audit
from .claude import PAGE, SHELLS, ClaudeSessions, clean_text, pick_panes
from .permissions import PermissionBroker, token_ok
from .terminal import Tmux, TmuxError

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
HOOK_MAX_WAIT = 600.0


async def session_stream(sessions: ClaudeSessions, path):
    """Flux SSE d'une session : l'historique récent d'abord, puis chaque ajout au transcript."""
    h = await asyncio.to_thread(sessions.history, path)
    yield f"event: history\ndata: {json.dumps({**h, 'meta': sessions.meta(path)})}\n\n"
    async for events, _ in sessions.follow(path, h["offset"]):
        usage = (await asyncio.to_thread(sessions.history, path, 0))["usage"]  # relecture incrémentale : seules les lignes ajoutées
        yield f"data: {json.dumps({'events': events, 'meta': sessions.meta(path), 'usage': usage})}\n\n"


class SendBody(BaseModel):
    text: str
    pane: str | None = None


class DecisionBody(BaseModel):
    behavior: str
    message: str = ""


def make_router(sessions: ClaudeSessions, broker: PermissionBroker, tmux: Tmux, audit: Audit, actor_of,
                read_only: bool, hook_token: str, hook_wait: float = 540.0) -> APIRouter:
    r = APIRouter(prefix="/api")

    def need_session(sid: str):
        path = sessions.find(sid)
        if not path:
            raise HTTPException(404, "Session inconnue")
        return path

    async def panes_for(sid: str) -> list[dict]:
        meta = sessions.meta(need_session(sid))
        return pick_panes(await tmux.panes(), meta.get("cwd"))

    @r.get("/claude/sessions")
    async def list_sessions():
        return {"configured": sessions.configured, "read_only": read_only, "sessions": await asyncio.to_thread(sessions.list)}

    @r.get("/claude/accounts")
    async def accounts():
        return {"accounts": await asyncio.to_thread(sessions.accounts)}

    @r.get("/claude/sessions/{sid}/stream")
    async def stream(sid: str):
        path = need_session(sid)

        return StreamingResponse(session_stream(sessions, path), media_type="text/event-stream", headers=SSE_HEADERS)

    @r.get("/claude/sessions/{sid}/events")
    async def earlier(sid: str, before: int, limit: int = PAGE):
        """Messages plus anciens que l'index `before` (le début de la conversation se charge par morceaux)."""
        path = need_session(sid)
        return await asyncio.to_thread(sessions.history, path, max(1, min(limit, 1000)), max(0, before))

    @r.get("/claude/sessions/{sid}/images/{uuid}/{index}")
    async def image(sid: str, uuid: str, index: int, sub: int | None = None):
        found = await asyncio.to_thread(sessions.image, need_session(sid), uuid, index, sub)
        if not found:
            raise HTTPException(404, "Image introuvable")
        return Response(found[0], media_type=found[1], headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})

    @r.get("/claude/sessions/{sid}/panes")
    async def panes(sid: str):
        found = await panes_for(sid)
        # Un simple shell n'est pas Claude Code : y écrire exécuterait le message comme une commande.
        running = len(found) == 1 and found[0]["command"] not in SHELLS
        return {"panes": found, "sendable": running and not read_only, "startable": not read_only and all(p["command"] in SHELLS for p in found) and len(found) <= 1}

    @r.post("/claude/sessions/{sid}/send")
    async def send(sid: str, body: SendBody, request: Request):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "claude-send", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        text = clean_text(body.text)
        if not text:
            raise HTTPException(400, "Message vide")
        found = await panes_for(sid)
        if body.pane:  # choix explicite parmi les candidats, jamais une valeur libre
            found = [p for p in found if p["pane"] == body.pane]
        if len(found) != 1:
            raise HTTPException(409, "Terminal introuvable ou ambigu" if found else "Aucun terminal tmux pour cette session")
        if found[0]["command"] in SHELLS:
            raise HTTPException(409, "Claude Code ne tourne pas dans ce terminal")
        ok = await tmux.send_text(found[0]["pane"], text)
        await audit.record(who, "claude-send", sid, "ok" if ok else "failed", f"{len(text)} caractères")
        if not ok:
            raise HTTPException(502, "tmux n'a pas accepté le texte")
        return {"sent": True, "pane": found[0]["pane"]}

    @r.post("/claude/sessions/{sid}/start")
    async def start(sid: str, request: Request):
        """Relance la conversation (`claude --resume`) dans un terminal tmux de l'hôte : celui du dossier s'il y a un simple shell, sinon un nouveau."""
        who = actor_of(request)
        if read_only:
            await audit.record(who, "claude-start", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        cwd = sessions.meta(need_session(sid)).get("cwd")
        if not cwd:
            raise HTTPException(409, "Dossier de la session inconnu")
        found = await panes_for(sid)
        if len(found) > 1 or any(p["command"] not in SHELLS for p in found):
            raise HTTPException(409, "Un terminal tmux est déjà utilisé pour cette session")
        try:
            if not found:
                name = await tmux.create(f"claude-{sid[:8]}", cwd)
                found = [p for p in await tmux.panes() if p["session"] == name]
            ok = len(found) == 1 and await tmux.send_text(found[0]["pane"], f"claude --resume {sid}")  # sid validé : uuid
        except TmuxError as e:
            await audit.record(who, "claude-start", sid, "failed", str(e))
            raise HTTPException(400, str(e))
        await audit.record(who, "claude-start", sid, "ok" if ok else "failed")
        if not ok:
            raise HTTPException(502, "tmux n'a pas accepté la commande")
        return {"started": True}

    @r.post("/claude/sessions/{sid}/mode/next")
    async def next_mode(sid: str, request: Request):
        """Fait avancer Claude Code d'un cran dans ses modes (Maj+Tab). Le nouveau mode s'affiche via le transcript."""
        who = actor_of(request)
        if read_only:
            await audit.record(who, "claude-mode", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        found = await panes_for(sid)
        if len(found) != 1:
            raise HTTPException(409, "Terminal introuvable ou ambigu")
        ok = await tmux.send_key(found[0]["pane"], "BTab")
        await audit.record(who, "claude-mode", sid, "ok" if ok else "failed", "Maj+Tab")
        if not ok:
            raise HTTPException(502, "tmux n'a pas accepté la touche")
        return {"sent": True}

    # --- permissions ---

    @r.get("/claude/permissions")
    async def permissions():
        return {**broker.view(), "enabled": bool(hook_token), "read_only": read_only}

    @r.get("/claude/permissions/stream")
    async def permissions_stream():
        return StreamingResponse(broker.stream(), media_type="text/event-stream", headers=SSE_HEADERS)

    @r.post("/claude/permissions/{rid}")
    async def decide(rid: str, body: DecisionBody, request: Request):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "permission", rid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if body.behavior not in ("allow", "deny"):
            raise HTTPException(400, "Décision inconnue")
        req = broker.decide(rid, body.behavior, who, body.message)
        if not req:
            raise HTTPException(404, "Demande expirée ou déjà traitée")
        await audit.record(who, f"permission-{body.behavior}", f"{req['tool']}: {req['target']}"[:200], "ok",
                           f"session {req['session_id'][:8]}")
        return {"ok": True}

    @r.post("/hook/permission")
    async def hook(request: Request, x_hook_token: str | None = Header(default=None)):
        """Appelé uniquement par le script de hook. Authentifié par jeton partagé."""
        if not token_ok(hook_token, x_hook_token):
            raise HTTPException(401, "Jeton invalide")
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(400, "JSON invalide")
        if not isinstance(payload, dict):
            raise HTTPException(400, "JSON invalide")
        return await broker.request(payload, hook_wait)

    return r
