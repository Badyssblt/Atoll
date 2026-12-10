#!/usr/bin/env python3
"""Lanceur de Claude Code pour Atoll (tourne sur l'hôte, sous l'utilisateur normal, jamais en root).

Atoll n'a aucun droit sur l'hôte : il ne peut ni lancer de programme ni lire le dossier de l'utilisateur. Ce petit service
est la seule porte : il écoute sur un socket Unix (`/run/atoll/claude.sock`, visible d'Atoll en `/ctl`, accessible à
l'utilisateur seulement) et ne comprend que quelques ordres JSON, une ligne chacun :

  {"op":"start","sid":UUID,"cwd":"/dossier","resume":false}   lance `claude -p` en flux JSON (idempotent)
  {"op":"attach","sid":UUID,"since":0}                         rejoue les évènements depuis `since`, puis les envoie en direct
  {"op":"send","sid":UUID,"text":"…"}                          envoie un message à Claude
  {"op":"respond","sid":UUID,"request_id":"…","behavior":"allow"|"deny","message":"…"}   répond à une demande de permission
  {"op":"mode","sid":UUID,"mode":"…"}   {"op":"model","sid":UUID,"model":"opus"}   change le mode / le modèle en cours de route
  {"op":"interrupt","sid":UUID}   {"op":"stop","sid":UUID}   {"op":"list"}
  {"op":"cancel_resume","sid":UUID}                            annule la reprise prévue après une limite d'utilisation

Quand un tour s'arrête sur la limite d'utilisation du compte, le service envoie « continue » une fois la limite levée.

Les arguments de `claude` sont fixes (jamais ceux d'Atoll) : mode de permission et modèle pris dans une liste fermée,
dossier existant et absolu, identifiant au format UUID. Les sessions inactives sont arrêtées pour libérer la mémoire ;
Atoll les relance avec `--resume` au message suivant.
"""
import asyncio
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SOCK = os.environ.get("ATOLL_CLAUDE_SOCK", "/run/atoll/claude.sock")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MODES = ("default", "acceptEdits", "plan", "auto", "bypassPermissions")
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,29}$")  # compte = dossier ~/.claude/accounts/<nom>, jamais un chemin donné par Atoll
MODELS = ("default", "opus", "sonnet", "haiku", "opusplan", "opus[1m]", "sonnet[1m]")  # alias de Claude Code, jamais une valeur libre
MAX_SESSIONS = int(os.environ.get("ATOLL_CLAUDE_MAX", "5"))
IDLE_SECONDS = int(os.environ.get("ATOLL_CLAUDE_IDLE", "1800"))
KEEP = 3000          # évènements gardés par session pour rejouer à un client qui se reconnecte
LINE_LIMIT = 16 * 1024 * 1024  # une ligne de claude peut contenir une image
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")  # pas de SVG
MAX_IMAGES, MAX_IMAGES_CHARS = 6, 12 * 1024 * 1024  # base64 : au plus 6 images, 12 Mo en tout
B64_RE = re.compile(r"^[A-Za-z0-9+/]+=*$")


def user_message(text, images) -> dict | None:
    """Message utilisateur pour claude : du texte, ou des blocs image puis le texte. None si invalide."""
    text = text.strip() if isinstance(text, str) else ""
    images = images if isinstance(images, list) else []
    if len(images) > MAX_IMAGES or not (text or images):
        return None
    blocks = []
    for im in images:
        data = im.get("data") if isinstance(im, dict) else None
        if im.get("media_type") not in IMAGE_TYPES or not isinstance(data, str) or not B64_RE.match(data):
            return None
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": data}})
    if sum(len(b["source"]["data"]) for b in blocks) > MAX_IMAGES_CHARS:
        return None
    if text:
        blocks.append({"type": "text", "text": text[:100_000]})
    return {"type": "user", "message": {"role": "user", "content": blocks if images else text[:100_000]}}


RESET_RE = re.compile(r"resets (?:([A-Z][a-z]{2}) (\d{1,2})(?:,| at) )?(\d{1,2})(?::(\d\d))?(am|pm) \(([^)]+)\)")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def reset_time(text: str, now: float) -> float | None:
    """Heure de levée lue dans « You've hit your 5-hour limit · resets 11:40am (UTC) »."""
    if not (m := RESET_RE.search(text or "")):
        return None
    month, day, hour, minute, half, zone = m.groups()
    try:
        here = datetime.fromtimestamp(now, ZoneInfo(zone))
        at = here.replace(hour=int(hour) % 12 + (12 if half == "pm" else 0), minute=int(minute or 0), second=0, microsecond=0)
        if month:
            at = at.replace(month=MONTHS.index(month) + 1, day=int(day))
            at = at.replace(year=at.year + 1) if at < here - timedelta(days=1) else at
        elif at <= here:
            at += timedelta(days=1)
    except (ValueError, KeyError, OSError):
        return None
    return at.timestamp()


def find_claude() -> str | None:
    home = os.path.expanduser("~")
    path = os.pathsep.join([os.path.join(home, ".local", "bin"), "/usr/local/bin", os.environ.get("PATH", "")])
    return os.environ.get("CLAUDE_BIN") or shutil.which("claude", path=path)


class Session:
    def __init__(self, sid: str, cwd: str):
        self.sid, self.cwd = sid, cwd
        self.proc: asyncio.subprocess.Process | None = None
        self.log: list[dict] = []
        self.first = 0                   # numéro du premier évènement gardé
        self.waiters: set[asyncio.Event] = set()
        self.last = time.monotonic()
        self.mode = "default"
        self.turn = 0                    # numéro du dernier message envoyé (pour savoir si un arrêt vise toujours le même tour)
        self.running = False             # un tour est en cours (entre un message et son « result »)
        self.limited = False             # le tour en cours a buté sur la limite d'utilisation
        self.reset = 0.0                 # heure de levée annoncée par claude (0 : inconnue)
        self.resume_at = 0.0             # reprise prévue (0 : aucune). shortcut: en mémoire, perdue si le service redémarre
        self.answered: set[str] = set()  # permissions déjà tranchées : on ne les rejoue pas à un client qui se reconnecte

    def emit(self, ev: dict) -> None:
        self.log.append(ev)
        if (drop := len(self.log) - KEEP) > 0:
            del self.log[:drop]
            self.first += drop  # `seq` doit continuer de croître, sinon les abonnés ne reçoivent plus rien
        self.last = time.monotonic()
        for w in self.waiters:
            w.set()

    @property
    def seq(self) -> int:
        return self.first + len(self.log)

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def write(self, obj: dict) -> bool:
        if not self.alive:
            return False
        try:
            self.proc.stdin.write((json.dumps(obj) + "\n").encode())
            await self.proc.stdin.drain()
            return True
        except (BrokenPipeError, ConnectionResetError):
            return False


sessions: dict[str, Session] = {}
URL_RE = re.compile(r"https://\S+")
CODE_RE = re.compile(r"^[A-Za-z0-9_#.~-]{8,300}$")  # code collé par l'utilisateur : jamais autre chose que ces caractères
logins: dict[str, dict] = {}  # compte → connexion en cours (`claude auth login`)


def account_dir(account) -> str | None:
    if isinstance(account, str) and ACCOUNT_RE.match(account):
        return os.path.join(os.path.expanduser("~"), ".claude", "accounts", account)
    return None


async def login_start(account) -> dict:
    """Lance `claude auth login` pour ce compte (dossier créé au besoin) et renvoie le lien à ouvrir dans un navigateur."""
    conf, claude = account_dir(account), find_claude()
    if not conf:
        return {"error": "nom de compte invalide"}
    if not claude:
        return {"error": "claude est introuvable sur le serveur"}
    if (old := logins.pop(account, None)) and old["proc"].returncode is None:
        old["proc"].kill()
    os.makedirs(conf, exist_ok=True)
    # BROWSER=true : sur le serveur, rien ne doit s'ouvrir tout seul (écran :1 sans personne devant).
    proc = await asyncio.create_subprocess_exec(claude, "auth", "login", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT, env={**os.environ, "CLAUDE_CONFIG_DIR": conf, "BROWSER": "true", "NO_COLOR": "1"})
    lines: list[str] = []

    async def pump() -> None:
        async for raw in proc.stdout:
            lines.append(raw.decode("utf-8", "replace").strip())
    asyncio.ensure_future(pump())
    asyncio.get_running_loop().call_later(600, lambda: proc.returncode is None and proc.kill())  # lien non utilisé : on referme
    logins[account] = {"proc": proc, "lines": lines}
    for _ in range(80):
        if url := next((m.group(0) for l in lines if (m := URL_RE.search(l))), None):
            return {"url": url}
        if proc.returncode is not None:
            break
        await asyncio.sleep(0.25)
    return {"error": "Claude n'a pas donné de lien de connexion : " + " ".join(lines)[:200]}


async def login_code(account, code) -> dict:
    s, conf = logins.get(account), account_dir(account)
    if not s or s["proc"].returncode is not None:
        return {"error": "aucune connexion en cours : redemande un lien"}
    if not (isinstance(code, str) and CODE_RE.match(code.strip())):
        return {"error": "code invalide"}
    try:
        s["proc"].stdin.write((code.strip() + "\n").encode())
        await s["proc"].stdin.drain()
        await asyncio.wait_for(s["proc"].wait(), 30)
    except (BrokenPipeError, ConnectionResetError, asyncio.TimeoutError):
        pass
    if os.path.isfile(os.path.join(conf, ".credentials.json")):
        logins.pop(account, None)
        return {"ok": True}
    return {"error": "code refusé : " + " ".join(s["lines"][-3:])[:200]}


def watch_limit(s: Session, ev: dict) -> float:
    """Suit les signes de limite dans le flux ; à la fin d'un tour limité, renvoie l'heure de reprise (sinon 0)."""
    t = ev.get("type")
    if t == "rate_limit_event":
        info = ev.get("rate_limit_info") or {}
        if info.get("status") == "rejected" and isinstance(info.get("resetsAt"), (int, float)):
            s.reset = float(info["resetsAt"])
    elif t == "assistant" and ev.get("error") == "rate_limit" and not ev.get("parent_tool_use_id"):
        s.limited = True
        content = (ev.get("message") or {}).get("content")
        text = " ".join(b.get("text", "") for b in content if isinstance(b, dict)) if isinstance(content, list) else ""
        s.reset = s.reset or reset_time(text, time.time()) or 0.0
    elif t == "result":
        limited, reset, s.limited, s.reset = s.limited, s.reset, False, 0.0
        if limited and reset:
            return max(reset + 60, time.time() + 300)  # marge, et jamais de boucle serrée si l'heure est déjà passée
    return 0.0


def set_resume(s: Session, at: float) -> None:
    if at or s.resume_at:
        s.resume_at = at
        s.emit({"type": "atoll_limit", "resume_at": at})


async def resume_later(s: Session, at: float) -> None:
    while time.time() < at:  # heure réelle : une mise en veille du serveur ne décale pas la reprise
        await asyncio.sleep(min(30, at - time.time()))
        if s.resume_at != at:
            return
    if s.alive and s.resume_at == at:
        s.resume_at, s.running = 0.0, True
        s.turn += 1
        s.emit({"type": "atoll_resumed", "at": time.time()})
        await s.write(user_message("continue", None))


async def pump(s: Session) -> None:
    """Relaie chaque ligne JSON de `claude` ; une ligne illisible est ignorée, jamais fatale."""
    async def err() -> None:
        async for raw in s.proc.stderr:
            text = raw.decode("utf-8", "replace").strip()
            if text:
                s.emit({"type": "stderr", "text": text[:500]})

    asyncio.ensure_future(err())
    try:
        async for raw in s.proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict):
                if ev.get("type") == "result":
                    s.running = False
                at = watch_limit(s, ev)
                if at:
                    s.resume_at = at  # avant l'envoi du « result » : Atoll sait déjà qu'il s'agit d'une limite
                    s.emit({"type": "atoll_limit", "resume_at": at})
                    asyncio.ensure_future(resume_later(s, at))
                s.emit(ev)
    except (asyncio.LimitOverrunError, ValueError):
        s.emit({"type": "stderr", "text": "ligne trop longue ignorée"})
    code = await s.proc.wait()
    s.running, s.resume_at = False, 0.0
    s.emit({"type": "exit", "code": code})


async def start(sid: str, cwd: str, resume: bool, mode: str = "default", model: str = "default", account: str = "") -> dict:
    if mode not in MODES:
        return {"error": "mode inconnu"}
    if model not in MODELS:
        return {"error": "modèle inconnu"}
    if not UUID_RE.match(sid or ""):
        return {"error": "identifiant invalide"}
    if (s := sessions.get(sid)) and s.alive:
        return {"ok": True, "seq": s.seq, "running": s.running}
    if not (isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd)):
        return {"error": "dossier introuvable"}
    if sum(1 for x in sessions.values() if x.alive) >= MAX_SESSIONS:
        return {"error": f"{MAX_SESSIONS} sessions déjà actives : arrête-en une"}
    env = None
    if account:
        if not (isinstance(account, str) and ACCOUNT_RE.match(account)):
            return {"error": "compte inconnu"}
        conf = os.path.join(os.path.expanduser("~"), ".claude", "accounts", account)
        if not os.path.isdir(conf):
            return {"error": "compte inconnu"}
        env = {**os.environ, "CLAUDE_CONFIG_DIR": conf}
    claude = find_claude()
    if not claude:
        return {"error": "claude est introuvable sur le serveur"}
    cmd = [claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--include-partial-messages", "--permission-mode", mode, "--permission-prompt-tool", "stdio",
           "--resume" if resume else "--session-id", sid] + (["--model", model] if model != "default" else [])
    s = sessions[sid] = Session(sid, cwd)
    s.mode = mode
    try:
        s.proc = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                      stderr=asyncio.subprocess.PIPE, limit=LINE_LIMIT, env=env)
    except OSError as e:
        del sessions[sid]
        return {"error": f"lancement impossible : {e.strerror or e}"}
    asyncio.ensure_future(pump(s))
    return {"ok": True, "seq": 0, "running": False}


async def kill(s: Session) -> None:
    """Arrête le processus : TERM, puis KILL s'il n'a pas obéi (un outil en cours peut l'ignorer)."""
    if not s.alive:
        return
    s.proc.terminate()
    try:
        await asyncio.wait_for(s.proc.wait(), 3)
    except asyncio.TimeoutError:
        s.proc.kill()


async def hard_stop(s: Session, turn: int) -> None:
    """Si l'interruption douce n'a pas fini le tour au bout de 5 s, on arrête le processus : la conversation reprend au prochain message."""
    await asyncio.sleep(5)
    if s.alive and s.running and s.turn == turn:
        s.emit({"type": "stderr", "text": "interruption sans effet : arrêt de Claude (la conversation reprendra au prochain message)"})
        await kill(s)


async def handle(req: dict, w: asyncio.StreamWriter) -> dict | None:
    op, sid = req.get("op"), req.get("sid")
    if op == "list":
        return {"sessions": [{"sid": x.sid, "cwd": x.cwd, "alive": x.alive, "running": x.running, "seq": x.seq, "mode": x.mode} for x in sessions.values()]}
    if op == "login":
        return await login_start(req.get("account"))
    if op == "login_code":
        return await login_code(req.get("account"), req.get("code"))
    if op == "start":
        return await start(sid, req.get("cwd"), bool(req.get("resume")), req.get("mode") or "default", req.get("model") or "default", req.get("account") or "")
    s = sessions.get(sid) if isinstance(sid, str) else None
    if not s:
        return {"error": "session inconnue"}
    if op == "attach":
        since = max(int(req.get("since") or 0), s.first)
        ev = asyncio.Event()
        s.waiters.add(ev)
        try:
            while True:
                while since < s.seq:
                    since = max(since, s.first)  # abonné en retard : ce qui est sorti du tampon est perdu
                    e = s.log[since - s.first]
                    if not (e.get("type") == "control_request" and e.get("request_id") in s.answered):
                        w.write((json.dumps({"seq": since, "ev": e}) + "\n").encode())
                    since += 1
                await w.drain()
                if not s.alive and since >= s.seq:
                    return None
                ev.clear()
                try:
                    await asyncio.wait_for(ev.wait(), 15)
                except asyncio.TimeoutError:
                    w.write(b'{"ping":1}\n')
                    await w.drain()
        finally:
            s.waiters.discard(ev)
    if not s.alive:
        return {"error": "session arrêtée"}
    if op == "send":
        msg = user_message(req.get("text"), req.get("images"))
        if not msg:
            return {"error": "message vide ou images refusées"}
        set_resume(s, 0.0)  # tu reprends la main : plus de « continue » automatique
        s.running = True
        s.turn += 1
        return {"ok": await s.write(msg)}
    if op == "respond":
        rid, behavior = req.get("request_id"), req.get("behavior")
        if not isinstance(rid, str) or behavior not in ("allow", "deny"):
            return {"error": "réponse invalide"}
        body = {"behavior": "allow", "updatedInput": req.get("input") or {}} if behavior == "allow" else \
               {"behavior": "deny", "message": str(req.get("message") or "Refusé depuis Atoll")[:300]}
        s.answered.add(rid)
        return {"ok": await s.write({"type": "control_response", "response": {"subtype": "success", "request_id": rid, "response": body}})}
    if op == "mode":
        mode = req.get("mode")
        if mode not in MODES or mode == "bypassPermissions":  # « tout autoriser » ne se choisit qu'au démarrage
            return {"error": "mode invalide"}
        s.mode = mode
        return {"ok": await s.write({"type": "control_request", "request_id": f"atoll-{int(time.time() * 1000)}",
                                     "request": {"subtype": "set_permission_mode", "mode": mode}})}
    if op == "model":
        model = req.get("model")
        if model not in MODELS:
            return {"error": "modèle inconnu"}
        return {"ok": await s.write({"type": "control_request", "request_id": f"atoll-{int(time.time() * 1000)}",
                                     "request": {"subtype": "set_model", "model": model}})}
    if op == "cancel_resume":
        set_resume(s, 0.0)
        return {"ok": True}
    if op == "interrupt":
        set_resume(s, 0.0)
        asyncio.ensure_future(hard_stop(s, s.turn))
        return {"ok": await s.write({"type": "control_request", "request_id": f"atoll-{int(time.time() * 1000)}", "request": {"subtype": "interrupt"}})}
    if op == "stop":
        await kill(s)
        return {"ok": True}
    return {"error": "ordre inconnu"}


async def client(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        line = await asyncio.wait_for(r.readline(), 10)
        req = json.loads(line)
        reply = await handle(req, w) if isinstance(req, dict) else {"error": "requête invalide"}
        if reply is not None:
            w.write((json.dumps(reply) + "\n").encode())
            await w.drain()
    except (ValueError, asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        w.close()


async def reaper() -> None:
    """Arrête une session inactive (aucun tour en cours, rien depuis IDLE_SECONDS)."""
    while True:
        await asyncio.sleep(60)
        for s in list(sessions.values()):
            if s.alive and not s.running and not s.resume_at and time.monotonic() - s.last > IDLE_SECONDS:
                s.proc.terminate()
            if not s.alive and time.monotonic() - s.last > 3600:
                sessions.pop(s.sid, None)


async def main() -> None:
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    old = os.umask(0o077)  # le socket n'est lisible que par l'utilisateur de ce service
    server = await asyncio.start_unix_server(client, path=SOCK, limit=LINE_LIMIT)  # un ordre « send » peut porter des images
    os.umask(old)
    asyncio.ensure_future(reaper())
    print(f"claude-runner : à l'écoute sur {SOCK}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
