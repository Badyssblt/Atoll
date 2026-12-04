"""Terminal web relié aux sessions tmux existantes.

Aucun shell libre : on ne peut que s'attacher à une session tmux déjà listée par le serveur
tmux de l'hôte (socket monté dans le conteneur). Les commandes sont fixes, sans shell.
"""
import asyncio
import json
import os
import re
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from .audit import Audit
from .monitor import run_command

LIST_FORMAT = "#{session_name}\t#{session_windows}\t#{session_attached}\t#{session_created}"
MAX_CLIENTS = 4
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


class TmuxError(Exception):
    pass


def parse_sessions(out: str) -> list[dict]:
    sessions = []
    for line in out.splitlines():
        p = line.split("\t")
        if len(p) == 4 and p[1].isdigit():
            sessions.append({"name": p[0], "windows": int(p[1]), "attached": int(p[2] or 0),
                             "created": int(p[3] or 0)})
    return sessions


class RealPty:
    """Terminal pseudo-matériel Linux autour d'un processus `tmux attach`."""

    def __init__(self, cmd: list[str], cols: int, rows: int):
        import fcntl
        import pty
        import struct
        import subprocess
        import termios

        self._fcntl, self._struct, self._termios = fcntl, struct, termios
        self.master, slave = pty.openpty()
        self._winsize(cols, rows)
        env = {"TERM": "xterm-256color", "LANG": os.environ.get("LANG", "C.UTF-8"), "PATH": os.environ.get("PATH", "")}
        self.proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=env,
                                     close_fds=True, start_new_session=True)
        os.close(slave)
        os.set_blocking(self.master, False)
        self._q: asyncio.Queue = asyncio.Queue()
        self._loop = asyncio.get_running_loop()
        self._loop.add_reader(self.master, self._on_readable)
        self._closed = False

    def _winsize(self, cols: int, rows: int) -> None:
        self._fcntl.ioctl(self.master, self._termios.TIOCSWINSZ, self._struct.pack("HHHH", rows, cols, 0, 0))

    def _on_readable(self) -> None:
        try:
            data = os.read(self.master, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._loop.remove_reader(self.master)
        self._q.put_nowait(data)

    async def read(self) -> bytes:
        return await self._q.get()

    async def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view and not self._closed:
            try:
                view = view[os.write(self.master, view):]
            except BlockingIOError:
                await asyncio.sleep(0.005)

    def resize(self, cols: int, rows: int) -> None:
        if not self._closed:
            self._winsize(cols, rows)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._loop.remove_reader(self.master)
        os.close(self.master)
        self.proc.terminate()  # ne ferme que le client : la session tmux continue
        try:
            await asyncio.to_thread(self.proc.wait, 2)
        except Exception:
            self.proc.kill()


def spawn_pty(cmd: list[str], cols: int, rows: int) -> RealPty:
    return RealPty(cmd, cols, rows)


class Tmux:
    def __init__(self, socket: str, binary: str = "tmux", runner=run_command, spawn=spawn_pty):
        self.socket, self.binary, self.runner, self.spawn = socket, binary, runner, spawn

    @property
    def configured(self) -> bool:
        return bool(self.socket)

    async def sessions(self) -> list[dict]:
        if not self.configured:
            return []
        out = await self.runner((self.binary, "-S", self.socket, "list-sessions", "-F", LIST_FORMAT))
        return parse_sessions(out) if out else []

    async def attach(self, name: str, cols: int, rows: int, readonly: bool):
        if name not in {s["name"] for s in await self.sessions()}:  # la liste fait foi, jamais l'entrée brute
            raise TmuxError("Session inconnue")
        cmd = [self.binary, "-S", self.socket, "attach-session", "-t", f"={name}"]
        if readonly:
            cmd.append("-r")
        return self.spawn(cmd, cols, rows)

    async def error(self) -> str:
        """Ce que tmux répond quand il ne liste rien (« server exited unexpectedly » = version de tmux différente de l'hôte…)."""
        try:
            proc = await asyncio.create_subprocess_exec(self.binary, "-S", self.socket, "list-sessions",
                                                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, err = await asyncio.wait_for(proc.communicate(), 3)
        except (OSError, asyncio.TimeoutError):
            return ""
        return err.decode("utf-8", "replace").strip()[:200] if proc.returncode else ""

    async def create(self, name: str | None = None, cwd: str | None = None) -> str:
        """Crée une session tmux (un shell) dans le serveur tmux de l'hôte et renvoie son nom.

        Le serveur tmux doit déjà tourner sur l'hôte : sinon `new-session` en démarrerait un DANS le conteneur
        (shell du conteneur, pas de l'hôte), ce qu'on refuse.
        """
        if not self.configured:
            raise TmuxError("Terminal désactivé")
        existing = {s["name"] for s in await self.sessions()}
        if not existing:
            detail = await self.error()
            raise TmuxError("Aucun serveur tmux joignable : lance « tmux new -d -s main » une fois sur le serveur" + (f" (tmux répond : {detail})" if detail else ""))
        if name is None:
            n = 1
            while f"shell-{n}" in existing:
                n += 1
            name = f"shell-{n}"
        if not NAME_RE.fullmatch(name):
            raise TmuxError("Nom invalide (lettres, chiffres, - et _, 32 caractères au plus)")
        if name in existing:
            raise TmuxError("Une session porte déjà ce nom")
        start = ("-c", cwd) if cwd and cwd.startswith("/") else ()  # dossier de l'hôte (tmux l'ignore s'il n'existe pas)
        out = await self.runner((self.binary, "-S", self.socket, "new-session", "-d", "-s", name, *start))
        if out is None:
            raise TmuxError("tmux a refusé de créer la session")
        return name

    async def panes(self) -> list[dict]:
        if not self.configured:
            return []
        from .claude import parse_panes
        out = await self.runner((self.binary, "-S", self.socket, "list-panes", "-a", "-F",
                                 "#{pane_id}	#{session_name}	#{pane_current_path}	#{pane_current_command}"))
        return parse_panes(out) if out else []

    async def send_text(self, pane: str, text: str) -> bool:
        """Écrit du texte (littéral, jamais interprété comme une touche) puis Entrée dans un terminal listé."""
        if pane not in {p["pane"] for p in await self.panes()}:
            return False
        base = (self.binary, "-S", self.socket)
        ok = await self.runner((*base, "send-keys", "-t", pane, "-l", "--", text)) is not None
        return ok and await self.runner((*base, "send-keys", "-t", pane, "Enter")) is not None

    async def send_key(self, pane: str, key: str) -> bool:
        if key not in ("BTab",) or pane not in {p["pane"] for p in await self.panes()}:
            return False
        return await self.runner((self.binary, "-S", self.socket, "send-keys", "-t", pane, key)) is not None


def origin_ok(ws: WebSocket) -> bool:
    """Refuse les WebSocket lancés depuis une autre origine (détournement par une page tierce)."""
    origin = ws.headers.get("origin")
    return origin is None or urlparse(origin).netloc == ws.headers.get("host")


def make_router(tmux: Tmux, audit: Audit, actor_of, read_only: bool, max_clients: int = MAX_CLIENTS) -> APIRouter:
    r = APIRouter(prefix="/api/terminal")
    active: set[int] = set()

    @r.get("/sessions")
    async def sessions():
        out = {"configured": tmux.configured, "read_only": read_only, "sessions": await tmux.sessions()}
        if tmux.configured and not out["sessions"] and (err := await tmux.error()):
            out["error"] = err
        return out

    class NewSession(BaseModel):
        name: str | None = None

    @r.post("/sessions")
    async def create_session(request: Request, body: NewSession | None = None):
        """Ouvre un nouveau shell (session tmux) sur l'hôte, avec les droits de `APP_UID`. Journalisé."""
        if read_only:
            raise HTTPException(403, "Lecture seule")
        who = actor_of(request)
        try:
            name = await tmux.create(body.name if body else None)
        except TmuxError as e:
            await audit.record(who, "terminal-create", (body.name if body else None) or "", "refusé", str(e))
            raise HTTPException(400, str(e))
        await audit.record(who, "terminal-create", name, "ok")
        return {"name": name}

    @r.websocket("/{name}/ws")
    async def attach(ws: WebSocket, name: str, cols: int = 80, rows: int = 24):
        if not origin_ok(ws):
            await ws.close(code=4403)
            return
        who = actor_of(ws)
        cols, rows = max(10, min(cols, 500)), max(2, min(rows, 200))
        if len(active) >= max_clients:
            await ws.close(code=4429)
            return
        try:
            session = await tmux.attach(name, cols, rows, read_only)
        except TmuxError:
            await ws.close(code=4404)
            return
        await ws.accept()
        token = id(session)
        active.add(token)
        await audit.record(who, "terminal-attach", name, "ok", "lecture seule" if read_only else "")
        await ws.send_text(json.dumps({"type": "ready", "read_only": read_only}))

        async def pump_out():
            while data := await session.read():
                await ws.send_bytes(data)

        async def pump_in():
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                if msg.get("bytes") is not None:
                    if not read_only:
                        await session.write(msg["bytes"])
                elif msg.get("text"):
                    try:
                        c = json.loads(msg["text"])
                        if c.get("type") == "resize":
                            session.resize(max(10, min(int(c["cols"]), 500)), max(2, min(int(c["rows"]), 200)))
                    except (ValueError, KeyError, TypeError):
                        pass

        tasks = [asyncio.create_task(pump_out()), asyncio.create_task(pump_in())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await session.close()
            active.discard(token)
            await audit.record(who, "terminal-detach", name, "ok")
            try:
                await ws.close()
            except RuntimeError:
                pass

    return r
