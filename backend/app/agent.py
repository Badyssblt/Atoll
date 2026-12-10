"""Conversations Claude Code lancées depuis l'app : Atoll parle au service `atoll-claude` de l'hôte (scripts/claude-runner.py).

Atoll ne lance rien lui-même. Il envoie des ordres au service (démarrer, message, interruption, réponse à une permission) et
suit le flux en direct de `claude -p` : texte écrit lettre par lettre, outils, sous-agents. Les messages terminés restent lus
dans le transcript (claude.py) ; ce module n'ajoute que ce qui se passe *maintenant*. Les permissions passent par le même
`PermissionBroker` que le hook : mêmes notifications, mêmes boutons Autoriser / Refuser, même journal d'audit.
"""
import asyncio
import base64
import json
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import re

from .claude import ACCOUNT_RE, IMAGE_TYPES, SESSION_RE, ClaudeSessions, clip, tool_summary
from .permissions import PermissionBroker

TEXT_MAX = 20_000
NOTIFY_AFTER = 20.0  # un tour plus court que ça ne vaut pas une notification : tu regardais l'écran
SUBAGENT_TOOLS = ("Task", "Agent")
LOGIN_URL_RE = re.compile(r"^https://(claude\.com|claude\.ai|platform\.claude\.com|console\.anthropic\.com)/")  # on n'affiche que des adresses d'Anthropic
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class RunnerError(Exception):
    pass


class Runner:
    """Client du socket Unix du service de l'hôte (une connexion par ordre, une longue pour suivre un flux)."""

    def __init__(self, sock: str):
        self.sock = sock

    @property
    def configured(self) -> bool:
        return bool(self.sock)

    async def call(self, req: dict, timeout: float = 10) -> dict:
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
            raise RunnerError("Le service atoll-claude ne répond pas sur le serveur : relance la commande d'installation d'Atoll.")
        if "error" in reply:
            raise RunnerError(str(reply["error"]))
        return reply

    async def attach(self, sid: str):
        """Évènements d'une session depuis le début (le service les garde), puis en direct."""
        try:
            r, w = await asyncio.open_unix_connection(self.sock, limit=16 * 1024 * 1024)
        except (OSError, AttributeError):
            raise RunnerError("Le service atoll-claude ne répond pas")
        try:
            w.write((json.dumps({"op": "attach", "sid": sid, "since": 0}) + "\n").encode())
            await w.drain()
            async for line in r:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if isinstance(m, dict) and isinstance(m.get("ev"), dict):
                    yield m["ev"]
        finally:
            w.close()


def blocks_of(ev: dict) -> list[dict]:
    content = (ev.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


MODES = ("default", "acceptEdits", "plan", "auto", "bypassPermissions")
MODELS = ("default", "opus", "sonnet", "haiku", "opusplan", "opus[1m]", "sonnet[1m]")  # alias de Claude Code, même liste que le service


class Live:
    """Ce qui se passe en ce moment dans une session : texte en cours d'écriture, sous-agents, état."""

    def __init__(self, sid: str, cwd: str, mode: str = "default", model: str = "default", account: str = ""):
        self.sid, self.cwd, self.mode, self.model, self.account = sid, cwd, mode, model, account
        self.model_id = ""  # modèle réellement utilisé, annoncé par claude au démarrage
        self.blocks: dict[int, dict] = {}
        self.agents: dict[str, dict] = {}
        self.running = False
        self.stopped = False
        self.waiting = 0
        self.error = ""
        self.result: dict | None = None
        self.resume_at = 0.0  # limite d'utilisation : heure de la reprise automatique (epoch)
        self.turn_start: float | None = None  # heure d'envoi du dernier message d'Atoll (monotonic)

    def feed(self, ev: dict) -> None:
        t, parent = ev.get("type"), ev.get("parent_tool_use_id")
        if t == "stream_event" and not parent:
            self._stream(ev.get("event") or {})
        elif t == "assistant":
            self.running = True
            if parent:
                a = self.agents.get(parent)
                if a:
                    a["steps"] += 1
                    for b in blocks_of(ev)[-1:]:
                        a["last"] = clip(tool_summary(b.get("name", ""), b.get("input"))["target"] or b.get("name") if b.get("type") == "tool_use"
                                         else b.get("text") or "", 120)
            else:
                self.blocks = {}  # le message complet est dans le transcript
                for b in blocks_of(ev):
                    if b.get("type") == "tool_use" and b.get("name") in SUBAGENT_TOOLS:
                        inp = b.get("input") or {}
                        self.agents[b["id"]] = {"id": b["id"], "title": clip(inp.get("description") or inp.get("subagent_type") or "Sous-agent", 120),
                                                "kind": clip(inp.get("subagent_type") or "", 40), "status": "running", "steps": 0, "last": ""}
        elif t == "user" and not parent:
            for b in blocks_of(ev):
                if b.get("type") == "tool_result" and b.get("tool_use_id") in self.agents:
                    self.agents[b["tool_use_id"]]["status"] = "error" if b.get("is_error") else "done"
        elif t == "atoll_limit":
            self.resume_at = ev.get("resume_at") or 0.0
        elif t == "atoll_resumed":
            self.running, self.resume_at, self.result = True, 0.0, None
        elif t == "result":
            self.running, self.blocks = False, {}
            self.result = {"cost": ev.get("total_cost_usd"), "ms": ev.get("duration_ms"), "turns": ev.get("num_turns"), "error": bool(ev.get("is_error"))}
        elif t == "system" and ev.get("subtype") == "init":
            self.model_id = ev.get("model") or ""
        elif t == "exit":
            self.running, self.stopped, self.resume_at = False, True, 0.0
        elif t == "stderr":
            self.error = clip(ev.get("text", ""), 300)

    def _stream(self, e: dict) -> None:
        k = e.get("type")
        if k == "message_start":
            self.blocks, self.running, self.result = {}, True, None
        elif k == "content_block_start":
            b = e.get("content_block") or {}
            self.blocks[e.get("index", 0)] = {"type": b.get("type", "text"), "name": b.get("name", ""), "text": b.get("text", "") or "", "json": ""}
        elif k == "content_block_delta":
            blk, d = self.blocks.get(e.get("index", 0)), e.get("delta") or {}
            if blk:
                blk["text"] += d.get("text", "") or d.get("thinking", "")
                blk["json"] += d.get("partial_json", "")

    def view(self) -> dict:
        blocks = [{"type": b["type"], "name": b["name"], "text": b["text"][-TEXT_MAX:], "target": clip(b["json"], 200) if b["type"] == "tool_use" else ""}
                  for _, b in sorted(self.blocks.items())]
        status = "stopped" if self.stopped else "waiting" if self.waiting else "running" if self.running else "idle"
        return {"id": self.sid, "status": status, "blocks": blocks, "agents": list(self.agents.values()), "error": self.error, "result": self.result, "mode": self.mode,
                "model": self.model, "model_id": self.model_id, "resume_at": self.resume_at}


class Agents:
    def __init__(self, runner: Runner, broker: PermissionBroker, hook_wait: float = 540.0):
        self.runner, self.broker, self.hook_wait = runner, broker, hook_wait
        self.live: dict[str, Live] = {}
        self.notify = None  # async (titre, texte, sid) : Web Push « Claude a terminé »
        self._tasks: dict[str, asyncio.Task] = {}
        self._subs: dict[str, set[asyncio.Queue]] = {}

    def view(self, sid: str) -> dict:
        live = self.live.get(sid)
        return live.view() if live else {"id": sid, "status": "idle", "blocks": [], "agents": [], "error": "", "result": None, "mode": "default",
                                                       "model": "default", "model_id": "", "resume_at": 0}

    def _publish(self, sid: str) -> None:
        snap = self.view(sid)
        for q in self._subs.get(sid, ()):
            if q.full():
                q.get_nowait()  # le plus récent l'emporte : un client lent ne retarde jamais Claude
            q.put_nowait(snap)

    async def ensure(self, sid: str, cwd: str, resume: bool, mode: str = "default", model: str = "default", account: str = "") -> None:
        """Démarre (ou retrouve) la session côté hôte et se met à la suivre."""
        await self.runner.call({"op": "start", "sid": sid, "cwd": cwd, "resume": resume, "mode": mode, "model": model, "account": account})
        task = self._tasks.get(sid)
        if not task or task.done():
            self.live[sid] = Live(sid, cwd, mode, model, account)  # le service rejoue tout depuis le début : l'état se reconstruit
            self._tasks[sid] = asyncio.ensure_future(self._follow(self.live[sid]))

    async def _follow(self, live: Live) -> None:
        try:
            async for ev in self.runner.attach(live.sid):
                live.feed(ev)
                if ev.get("type") == "result" and self.notify and live.turn_start and time.monotonic() - live.turn_start >= NOTIFY_AFTER:
                    live.turn_start = None  # seuls les tours lancés d'ici comptent : le rejeu de l'historique (durée ≈ 0) ne notifie pas
                    asyncio.ensure_future(self._done(live, bool(ev.get("is_error"))))
                if ev.get("type") == "atoll_resumed" and time.time() - ev.get("at", 0) < 60:  # pas au rejeu de l'historique
                    live.turn_start = time.monotonic()
                    if self.notify:
                        asyncio.ensure_future(self._tell("Claude a repris", live))
                req = ev.get("request") or {}
                if ev.get("type") == "control_request" and req.get("subtype") == "can_use_tool":
                    asyncio.ensure_future(self._ask(live, ev))
                self._publish(live.sid)
        except RunnerError as e:
            live.error, live.stopped = str(e), True
        live.running = False
        self._publish(live.sid)

    async def _done(self, live: Live, failed: bool) -> None:
        await self._tell("Limite Claude atteinte" if live.resume_at else "Claude a rencontré une erreur" if failed else "Claude a terminé", live)

    async def _tell(self, title: str, live: Live) -> None:
        try:
            await self.notify(title, live.cwd.rstrip("/").rsplit("/", 1)[-1], live.sid)
        except Exception:  # une notification ratée ne doit jamais gêner la conversation
            pass

    async def send(self, sid: str, text: str, images: list[dict] | None = None) -> None:
        await self.runner.call({"op": "send", "sid": sid, "text": text, **({"images": images} if images else {})}, 30)
        if sid in self.live:
            self.live[sid].turn_start = time.monotonic()

    def cancel(self, sid: str) -> None:
        """Interruption ou arrêt : les demandes d'autorisation encore en attente pour cette session n'ont plus lieu d'être."""
        for rid, req in list(self.broker.pending.items()):
            if req.get("session_id") == sid[:40]:
                self.broker.decide(rid, "deny", "atoll", "Interrompu")

    async def _ask(self, live: Live, ev: dict) -> None:
        req = ev["request"]
        live.waiting += 1
        self._publish(live.sid)
        try:
            d = await self.broker.request({"tool_name": req.get("tool_name", ""), "tool_input": req.get("input"), "session_id": live.sid,
                                           "cwd": live.cwd, "permission_mode": live.mode}, self.hook_wait)
        finally:
            live.waiting -= 1
        behavior = d.get("behavior") if d.get("behavior") in ("allow", "deny") else "deny"
        try:
            await self.runner.call({"op": "respond", "sid": live.sid, "request_id": ev["request_id"], "behavior": behavior,
                                    "input": req.get("input"), "message": d.get("message") or ("" if behavior == "allow" else "Pas de réponse depuis Atoll")})
        except RunnerError:
            pass
        self._publish(live.sid)

    async def stream(self, sid: str):
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._subs.setdefault(sid, set()).add(q)
        try:
            yield f"data: {json.dumps(self.view(sid))}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), timeout=15))}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subs[sid].discard(q)


class ImageIn(BaseModel):
    media_type: str
    data: str  # base64


class NewBody(BaseModel):
    cwd: str
    text: str = ""
    images: list[ImageIn] = []
    mode: str = "default"
    model: str = "default"
    account: str = ""


class ModeBody(BaseModel):
    mode: str


class CodeBody(BaseModel):
    code: str


class ModelBody(BaseModel):
    model: str


class MessageBody(BaseModel):
    text: str = ""
    images: list[ImageIn] = []


MAX_IMAGES, MAX_IMAGE_BYTES = 6, 8 * 1024 * 1024  # images collées dans un message


def check_images(images: list[ImageIn]) -> list[dict]:
    """Images d'un message : types raster seulement (pas de SVG), base64 valide, taille bornée."""
    if len(images) > MAX_IMAGES:
        raise HTTPException(400, f"{MAX_IMAGES} images au plus par message")
    out = []
    for im in images:
        try:
            raw = base64.b64decode(im.data, validate=True)
        except ValueError:
            raise HTTPException(400, "Image illisible")
        if im.media_type not in IMAGE_TYPES or not raw:
            raise HTTPException(400, "Format d'image non pris en charge (PNG, JPEG, GIF, WebP)")
        if len(raw) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Image trop lourde (8 Mo au plus)")
        out.append({"media_type": im.media_type, "data": im.data})
    return out


def make_router(agents: Agents, sessions: ClaudeSessions, audit, actor_of, read_only: bool) -> APIRouter:
    r = APIRouter(prefix="/api/agent")

    def writable(request: Request) -> str:
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        return actor_of(request)

    def account_for(path, live) -> str:
        return sessions.account_of(path) if path else (live.account if live else "")

    def need_id(sid: str) -> str:
        if not SESSION_RE.match(sid):
            raise HTTPException(404, "Session inconnue")
        return sid

    async def run(who: str, action: str, sid: str, coro, detail: str = ""):
        try:
            out = await coro
        except RunnerError as e:
            await audit.record(who, action, sid, "failed", str(e)[:200])
            raise HTTPException(502, str(e))
        await audit.record(who, action, sid, "ok", detail)
        return out

    @r.get("/status")
    async def status():
        ok = False
        if agents.runner.configured:
            try:
                await agents.runner.call({"op": "list"}, 3)
                ok = True
            except RunnerError:
                pass
        return {"available": ok, "read_only": read_only}

    @r.post("/accounts/{name}/login")
    async def login(name: str, request: Request):
        """Lien de connexion d'un compte Claude (créé au besoin) : le service de l'hôte lance `claude auth login` et renvoie l'adresse à ouvrir."""
        who = writable(request)
        if not ACCOUNT_RE.match(name):
            raise HTTPException(400, "Nom invalide : minuscules, chiffres, - et _ (30 caractères au plus)")
        out = await run(who, "claude-login", name, agents.runner.call({"op": "login", "account": name}, 25))
        if not LOGIN_URL_RE.match(out.get("url", "")):
            raise HTTPException(502, "Lien de connexion inattendu")
        return {"url": out["url"]}

    @r.post("/accounts/{name}/code")
    async def login_code(name: str, body: CodeBody, request: Request):
        who = writable(request)
        if not ACCOUNT_RE.match(name):
            raise HTTPException(400, "Nom invalide")
        await run(who, "claude-login-code", name, agents.runner.call({"op": "login_code", "account": name, "code": body.code.strip()}, 40))  # le code n'est jamais journalisé
        return {"ok": True}

    @r.post("/sessions")
    async def create(body: NewBody, request: Request):
        who, text, images = writable(request), body.text.strip(), check_images(body.images)
        if not (text or images) or not body.cwd.startswith("/"):
            raise HTTPException(400, "Choisis un dossier (chemin absolu) et écris un premier message")
        if body.mode not in MODES:
            raise HTTPException(400, "Mode inconnu")
        if body.model not in MODELS:
            raise HTTPException(400, "Modèle inconnu")
        if body.account and not any(a["name"] == body.account and a["logged"] for a in sessions.accounts()):
            raise HTTPException(400, "Compte inconnu ou pas encore connecté")
        sid = str(uuid.uuid4())

        async def go():
            await agents.ensure(sid, body.cwd, False, body.mode, body.model, body.account)
            await agents.send(sid, text, images)
        await run(who, "agent-start", sid, go(), f"{body.cwd[:120]} · {body.mode} · {body.model} · {body.account or 'compte par défaut'} · {len(text)} caractères")
        return {"id": sid}

    @r.post("/sessions/{sid}/send")
    async def send(sid: str, body: MessageBody, request: Request):
        who, text, images = writable(request), body.text.strip(), check_images(body.images)
        if not (text or images):
            raise HTTPException(400, "Message vide")
        live, path = agents.live.get(need_id(sid)), sessions.find(sid)
        cwd = live.cwd if live else (sessions.meta(path).get("cwd") if path else None)
        if not cwd:
            raise HTTPException(404, "Session inconnue")

        async def go():
            await agents.ensure(sid, cwd, bool(path), live.mode if live else "default", live.model if live else "default", account_for(path, live))
            await agents.send(sid, text, images)
        await run(who, "agent-send", sid, go(), f"{len(text)} caractères" + (f" · {len(images)} image(s)" if images else ""))
        return {"sent": True}

    @r.post("/sessions/{sid}/mode")
    async def set_mode(sid: str, body: ModeBody, request: Request):
        who = writable(request)
        if body.mode not in MODES or body.mode == "bypassPermissions":
            raise HTTPException(400, "Mode invalide (« tout autoriser » se choisit au démarrage)")
        live, path = agents.live.get(need_id(sid)), sessions.find(sid)
        cwd = live.cwd if live else (sessions.meta(path).get("cwd") if path else None)
        if not cwd:
            raise HTTPException(404, "Session inconnue")

        async def go():
            await agents.ensure(sid, cwd, bool(path), body.mode, live.model if live else "default", account_for(path, live))  # la session s'arrête au repos : on la relance déjà dans ce mode
            await agents.runner.call({"op": "mode", "sid": sid, "mode": body.mode})
            agents.live[sid].mode = body.mode
            agents._publish(sid)
        await run(who, "agent-mode", sid, go(), body.mode)
        return {"ok": True}

    @r.post("/sessions/{sid}/model")
    async def set_model(sid: str, body: ModelBody, request: Request):
        who = writable(request)
        if body.model not in MODELS:
            raise HTTPException(400, "Modèle inconnu")
        live, path = agents.live.get(need_id(sid)), sessions.find(sid)
        cwd = live.cwd if live else (sessions.meta(path).get("cwd") if path else None)
        if not cwd:
            raise HTTPException(404, "Session inconnue")

        async def go():
            await agents.ensure(sid, cwd, bool(path), live.mode if live else "default", body.model, account_for(path, live))
            await agents.runner.call({"op": "model", "sid": sid, "model": body.model})
            agents.live[sid].model = body.model
            agents._publish(sid)
        await run(who, "agent-model", sid, go(), body.model)
        return {"ok": True}

    @r.get("/running")
    async def running():
        """Sessions que le service fait tourner en ce moment, avec leur état (travaille, attend ton accord, prête)."""
        try:
            listed = (await agents.runner.call({"op": "list"}, 3)).get("sessions") or []
        except RunnerError:
            return {"sessions": []}
        out = []
        for x in listed:
            if not isinstance(x, dict) or not x.get("alive"):
                continue
            sid = x.get("sid", "")
            st = agents.view(sid)["status"] if sid in agents.live else ("running" if x.get("running") else "idle")
            out.append({"id": sid, "cwd": x.get("cwd"), "status": "idle" if st == "stopped" else st})
        return {"sessions": out}

    @r.post("/sessions/{sid}/interrupt")
    async def interrupt(sid: str, request: Request):
        who = writable(request)
        agents.cancel(need_id(sid))
        await run(who, "agent-interrupt", sid, agents.runner.call({"op": "interrupt", "sid": sid}))
        return {"ok": True}

    @r.post("/sessions/{sid}/resume/cancel")
    async def cancel_resume(sid: str, request: Request):
        who = writable(request)
        await run(who, "agent-resume-cancel", need_id(sid), agents.runner.call({"op": "cancel_resume", "sid": sid}))
        return {"ok": True}

    @r.post("/sessions/{sid}/stop")
    async def stop(sid: str, request: Request):
        who = writable(request)
        agents.cancel(need_id(sid))
        await run(who, "agent-stop", sid, agents.runner.call({"op": "stop", "sid": sid}))
        return {"ok": True}

    @r.get("/sessions/{sid}/live")
    async def live(sid: str):
        return StreamingResponse(agents.stream(need_id(sid)), media_type="text/event-stream", headers=SSE_HEADERS)

    return r
