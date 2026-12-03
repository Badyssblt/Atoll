import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.terminal import Tmux, parse_sessions

from .conftest import BASE

LISTING = "claude-1\t2\t1\t1765000000\nminecraft\t1\t0\t1764000000\n"


class FakePty:
    def __init__(self, cmd, cols, rows):
        self.cmd, self.size = cmd, (cols, rows)
        self.written, self.closed = [], False
        self.q: asyncio.Queue = asyncio.Queue()
        self.q.put_nowait(b"$ ")

    async def read(self):
        return await self.q.get()

    async def write(self, data):
        self.written.append(data)
        self.q.put_nowait(b"echo:" + data)

    def resize(self, cols, rows):
        self.size = (cols, rows)

    async def close(self):
        self.closed = True
        self.q.put_nowait(b"")


created = []


def build(read_only=False, listing=LISTING, socket="/tmux/default", max_clients=4, fail_create=False):
    created.clear()
    spawned = []

    async def runner(cmd):
        assert cmd[:3] == ("tmux", "-S", "/tmux/default") and cmd[3] in ("list-sessions", "new-session")
        if cmd[3] == "new-session":
            created.append(cmd)
            return "" if not fail_create else None
        return listing

    def spawn(cmd, cols, rows):
        p = FakePty(cmd, cols, rows)
        spawned.append(p)
        return p

    tmux = Tmux(socket, runner=runner, spawn=spawn)
    app = create_app(Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", read_only=read_only,
                              tmux_socket=socket), docker=DockerClient(BASE), poll=False, tmux=tmux)
    return app, spawned


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_parse_sessions():
    assert parse_sessions(LISTING) == [
        {"name": "claude-1", "windows": 2, "attached": 1, "created": 1765000000},
        {"name": "minecraft", "windows": 1, "attached": 0, "created": 1764000000}]
    assert parse_sessions("") == [] and parse_sessions("n'importe quoi") == []


def test_sessions_endpoint():
    app, _ = build()
    with TestClient(app) as c:
        r = c.get("/api/terminal/sessions").json()
        assert r["configured"] is True and [s["name"] for s in r["sessions"]] == ["claude-1", "minecraft"]


def test_not_configured():
    app, _ = build(socket="")
    with TestClient(app) as c:
        assert c.get("/api/terminal/sessions").json() == {"configured": False, "read_only": False, "sessions": []}


def test_attach_io_resize_and_audit():
    app, spawned = build()
    with TestClient(app) as c:
        with c.websocket_connect("/api/terminal/claude-1/ws?cols=100&rows=30") as ws:
            assert json.loads(ws.receive_text()) == {"type": "ready", "read_only": False}
            assert ws.receive_bytes() == b"$ "
            ws.send_bytes(b"ls\r")
            assert ws.receive_bytes() == b"echo:ls\r"
            ws.send_text(json.dumps({"type": "resize", "cols": 120, "rows": 40}))
            ws.send_text("pas du json")  # ignoré sans planter
            ws.send_bytes(b"x")
            assert ws.receive_bytes() == b"echo:x"
            p = spawned[0]
            assert p.size == (120, 40) and p.written == [b"ls\r", b"x"]
            # commande exacte : socket, session exacte (=), pas de shell
            assert p.cmd == ["tmux", "-S", "/tmux/default", "attach-session", "-t", "=claude-1"]
        assert wait_for(lambda: spawned[0].closed)
        assert wait_for(lambda: len(c.get("/api/audit").json()["entries"]) >= 2)
        actions = [e["action"] for e in c.get("/api/audit").json()["entries"]]
        assert "terminal-attach" in actions and "terminal-detach" in actions


def test_initial_size_is_clamped():
    app, spawned = build()
    with TestClient(app) as c:
        with c.websocket_connect("/api/terminal/claude-1/ws?cols=99999&rows=0") as ws:
            ws.receive_text()
        assert spawned[0].size == (500, 2)


@pytest.mark.parametrize("name", ["inconnue", "claude-1 -t minecraft", "claude-1;rm -rf /", "=claude-1", "../x", "claude"])
def test_only_listed_sessions(name):
    app, spawned = build()
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(f"/api/terminal/{name}/ws"):
                pass
    assert spawned == []  # rien n'a été lancé


def test_unknown_session_closes_with_4404():
    app, _ = build()
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect) as e:
            with c.websocket_connect("/api/terminal/inconnue/ws"):
                pass
        assert e.value.code == 4404


def test_foreign_origin_refused():
    app, spawned = build()
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/api/terminal/claude-1/ws", headers={"origin": "https://evil.example"}):
                pass
        assert spawned == []
        with c.websocket_connect("/api/terminal/claude-1/ws", headers={"origin": "http://testserver"}) as ws:
            assert json.loads(ws.receive_text())["type"] == "ready"


def test_read_only_attaches_with_r_and_ignores_input():
    app, spawned = build(read_only=True)
    with TestClient(app) as c:
        with c.websocket_connect("/api/terminal/claude-1/ws") as ws:
            assert json.loads(ws.receive_text())["read_only"] is True
            ws.receive_bytes()
            ws.send_bytes(b"rm -rf /\r")
            time.sleep(0.2)
        assert spawned[0].cmd[-1] == "-r" and spawned[0].written == []


def test_too_many_clients():
    app, spawned = build()
    with TestClient(app) as c:
        wss = [c.websocket_connect("/api/terminal/claude-1/ws") for _ in range(4)]
        opened = [w.__enter__() for w in wss]
        try:
            with pytest.raises(WebSocketDisconnect) as e:
                with c.websocket_connect("/api/terminal/claude-1/ws"):
                    pass
            assert e.value.code == 4429 and len(spawned) == 4
        finally:
            for w in wss:
                w.__exit__(None, None, None)


def test_create_session_default_name_and_audit():
    app, _ = build()
    with TestClient(app) as c:
        r = c.post("/api/terminal/sessions")
        assert r.status_code == 200 and r.json() == {"name": "shell-1"}
        # commande exacte : socket, détaché, nom validé, pas de shell construit à la main
        assert created == [("tmux", "-S", "/tmux/default", "new-session", "-d", "-s", "shell-1")]
        assert wait_for(lambda: any(e["action"] == "terminal-create" for e in c.get("/api/audit").json()["entries"]))


def test_create_session_named():
    app, _ = build()
    with TestClient(app) as c:
        assert c.post("/api/terminal/sessions", json={"name": "build_2"}).json() == {"name": "build_2"}
        assert created[0][-1] == "build_2"


@pytest.mark.parametrize("name", ["", "a b", "x;rm -rf /", "../x", "a" * 33, "é", "-t foo", "claude-1", "minecraft"])
def test_create_session_refuses_bad_or_duplicate_names(name):
    app, _ = build()
    with TestClient(app) as c:
        assert c.post("/api/terminal/sessions", json={"name": name}).status_code == 400
    assert created == []


def test_create_session_needs_a_running_host_server():
    app, _ = build(listing="")  # aucun serveur : new-session démarrerait un tmux DANS le conteneur
    with TestClient(app) as c:
        r = c.post("/api/terminal/sessions")
        assert r.status_code == 400 and "tmux new" in r.json()["detail"]
    assert created == []


def test_create_session_read_only_and_disabled():
    app, _ = build(read_only=True)
    with TestClient(app) as c:
        assert c.post("/api/terminal/sessions").status_code == 403
    assert created == []
    app, _ = build(socket="")
    with TestClient(app) as c:
        assert c.post("/api/terminal/sessions").status_code == 400


def test_create_session_tmux_failure():
    app, _ = build(fail_create=True)
    with TestClient(app) as c:
        assert c.post("/api/terminal/sessions").status_code == 400


def test_error_reports_what_tmux_says():
    import asyncio
    import sys
    # « python -S /tmux/default list-sessions » échoue comme un tmux qui refuse de répondre : l'erreur est rapportée telle quelle
    t = Tmux("/tmux/default", binary=sys.executable)
    assert "can't open file" in asyncio.run(t.error())
    assert asyncio.run(Tmux("/tmux/default", binary="introuvable-xyz").error()) == ""
