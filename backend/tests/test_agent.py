import asyncio
import json
import time

from fastapi.testclient import TestClient

from app.agent import Agents, Live, Runner, RunnerError
from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.permissions import PermissionBroker

from .conftest import BASE

SID = "11111111-2222-3333-4444-555555555555"


def stream(delta=None, **kw):
    return {"type": "stream_event", "parent_tool_use_id": None, "event": delta or {}, **kw}


def test_live_shows_text_as_it_is_written_then_clears_it():
    live = Live(SID, "/p")
    live.feed(stream({"type": "message_start"}))
    live.feed(stream({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}))
    live.feed(stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Bon"}}))
    live.feed(stream({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "jour"}}))
    v = live.view()
    assert v["status"] == "running" and v["blocks"] == [{"type": "text", "name": "", "text": "Bonjour", "target": ""}]
    live.feed({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [{"type": "text", "text": "Bonjour"}]}})
    assert live.view()["blocks"] == []  # le message complet est dans le transcript
    live.feed({"type": "result", "total_cost_usd": 0.1, "duration_ms": 5, "num_turns": 1})
    assert live.view()["status"] == "idle" and live.view()["result"]["cost"] == 0.1


def test_live_tracks_a_subagent_from_start_to_finish():
    live = Live(SID, "/p")
    live.feed({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "Task", "input": {"description": "Cherche les tests", "subagent_type": "Explore"}}]}})
    live.feed({"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [
        {"type": "tool_use", "id": "t2", "name": "Grep", "input": {"pattern": "def test_"}}]}})
    a = live.view()["agents"][0]
    assert (a["title"], a["kind"], a["status"], a["steps"], a["last"]) == ("Cherche les tests", "Explore", "running", 1, "def test_")
    live.feed({"type": "user", "parent_tool_use_id": None, "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}})
    assert live.view()["agents"][0]["status"] == "done"


class FakeRunner(Runner):
    def __init__(self, events=(), down=False):
        super().__init__("/ctl/claude.sock")
        self.calls, self.events, self.down = [], list(events), down

    async def call(self, req, timeout=10):
        if self.down:
            raise RunnerError("Le service atoll-claude ne répond pas")
        self.calls.append(req)
        return {"ok": True}

    async def attach(self, sid):
        for e in self.events:
            yield e
        await asyncio.sleep(0.05)


def app_for(runner, broker=None, **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", **kw)
    return create_app(s, docker=DockerClient(BASE), poll=False, runner=runner, broker=broker)


def test_create_starts_then_sends_and_audits():
    r = FakeRunner()
    with TestClient(app_for(r)) as c:
        assert c.get("/api/agent/status").json()["available"] is True
        out = c.post("/api/agent/sessions", json={"cwd": "/home/u/projet", "text": " bonjour "}).json()
        assert [x["op"] for x in r.calls if x["op"] != "list"] == ["start", "send"]
        start, send = [x for x in r.calls if x["op"] in ("start", "send")]
        assert start == {"op": "start", "sid": out["id"], "cwd": "/home/u/projet", "resume": False, "mode": "default", "model": "default", "account": ""}
        assert send["text"] == "bonjour"
        assert c.get("/api/audit").json()["entries"][0]["action"] == "agent-start"
        assert c.post("/api/agent/sessions", json={"cwd": "relatif", "text": "x"}).status_code == 400
        assert c.post(f"/api/agent/sessions/{out['id']}/interrupt").status_code == 200
        assert c.post("/api/agent/sessions/pas-un-uuid/stop").status_code == 404


def test_runner_down_is_a_clear_502_and_readonly_is_refused():
    with TestClient(app_for(FakeRunner(down=True))) as c:
        assert c.get("/api/agent/status").json()["available"] is False
        r = c.post("/api/agent/sessions", json={"cwd": "/p", "text": "x"})
        assert r.status_code == 502 and "atoll-claude" in r.json()["detail"]
    with TestClient(app_for(FakeRunner(), read_only=True)) as c:
        assert c.post("/api/agent/sessions", json={"cwd": "/p", "text": "x"}).status_code == 403


async def test_permission_request_goes_through_the_broker_and_answers_claude():
    broker = PermissionBroker()
    runner = FakeRunner([{"type": "control_request", "request_id": "r1",
                          "request": {"subtype": "can_use_tool", "tool_name": "Write", "input": {"file_path": "/p/a.txt", "content": "x"}}}])
    agents = Agents(runner, broker, hook_wait=2)
    await agents.ensure(SID, "/p", False)
    for _ in range(50):
        if broker.pending:
            break
        await asyncio.sleep(0.01)
    (rid,) = broker.pending
    assert broker.pending[rid]["tool"] == "Write" and agents.view(SID)["status"] == "waiting"
    broker.decide(rid, "allow", "moi")
    for _ in range(50):
        if any(c["op"] == "respond" for c in runner.calls):
            break
        await asyncio.sleep(0.01)
    resp = next(c for c in runner.calls if c["op"] == "respond")
    assert (resp["request_id"], resp["behavior"], resp["input"]["file_path"]) == ("r1", "allow", "/p/a.txt")
    assert json.dumps(agents.view(SID))  # sérialisable pour le flux SSE


def test_mode_is_chosen_at_start_and_can_change_afterwards():
    r = FakeRunner()
    with TestClient(app_for(r)) as c:
        assert c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "mode": "nimporte"}).status_code == 400
        sid = c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "mode": "bypassPermissions"}).json()["id"]
        assert [x for x in r.calls if x["op"] == "start"][0]["mode"] == "bypassPermissions"
        assert c.post(f"/api/agent/sessions/{sid}/mode", json={"mode": "bypassPermissions"}).status_code == 400
        assert c.post(f"/api/agent/sessions/{sid}/mode", json={"mode": "auto"}).status_code == 200
        assert [x["mode"] for x in r.calls if x["op"] == "start"][-1] == "auto"
        assert r.calls[-1] == {"op": "mode", "sid": sid, "mode": "auto"}
        assert c.get("/api/audit").json()["entries"][0]["action"] == "agent-mode"


async def test_interrupt_refuses_pending_permissions_of_that_session():
    broker = PermissionBroker()
    runner = FakeRunner([{"type": "control_request", "request_id": "r1",
                          "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "ls"}}}])
    agents = Agents(runner, broker, hook_wait=2)
    await agents.ensure(SID, "/p", False)
    for _ in range(50):
        if broker.pending:
            break
        await asyncio.sleep(0.01)
    agents.cancel(SID)
    for _ in range(50):
        if any(c["op"] == "respond" for c in runner.calls):
            break
        await asyncio.sleep(0.01)
    assert next(c for c in runner.calls if c["op"] == "respond")["behavior"] == "deny" and not broker.pending


def test_model_is_chosen_at_start_and_can_change_afterwards():
    r = FakeRunner()
    with TestClient(app_for(r)) as c:
        assert c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "model": "gpt"}).status_code == 400
        sid = c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "model": "opus", "mode": "plan"}).json()["id"]
        assert [(x["model"], x["mode"]) for x in r.calls if x["op"] == "start"][0] == ("opus", "plan")
        assert c.post(f"/api/agent/sessions/{sid}/model", json={"model": "--danger"}).status_code == 400
        assert c.post(f"/api/agent/sessions/{sid}/model", json={"model": "haiku"}).status_code == 200
        assert r.calls[-1] == {"op": "model", "sid": sid, "model": "haiku"}
        assert c.get("/api/audit").json()["entries"][0]["action"] == "agent-model"


def test_running_lists_alive_sessions_with_their_state():
    class ListRunner(FakeRunner):
        async def call(self, req, timeout=10):
            if req["op"] == "list":
                return {"sessions": [{"sid": SID, "cwd": "/p", "alive": True, "running": True},
                                     {"sid": "x" * 36, "cwd": "/q", "alive": False, "running": False}]}
            return await super().call(req, timeout)
    with TestClient(app_for(ListRunner())) as c:
        assert c.get("/api/agent/running").json() == {"sessions": [{"id": SID, "cwd": "/p", "status": "running"}]}
    with TestClient(app_for(FakeRunner(down=True))) as c:
        assert c.get("/api/agent/running").json() == {"sessions": []}


def test_live_reports_the_model_announced_by_claude():
    live = Live(SID, "/p", model="sonnet")
    live.feed({"type": "system", "subtype": "init", "model": "claude-sonnet-5-5"})
    assert (live.view()["model"], live.view()["model_id"]) == ("sonnet", "claude-sonnet-5-5")


async def test_long_turn_notifies_when_done_but_short_turns_and_replays_do_not():
    sent = []

    async def notify(title, text, sid):
        sent.append((title, text, sid))
    result = {"type": "result", "total_cost_usd": 0, "duration_ms": 1, "num_turns": 1}
    runner = FakeRunner([result])
    agents = Agents(runner, PermissionBroker(), hook_wait=2)
    agents.notify = notify
    await agents.ensure(SID, "/home/u/projet", True)
    await asyncio.sleep(0.02)
    assert sent == []  # rejeu d'un ancien résultat : aucun tour lancé ici
    agents.live[SID].turn_start = time.monotonic() - 5
    await agents._follow(agents.live[SID])
    assert sent == []  # tour de 5 s : trop court
    agents.live[SID].turn_start = time.monotonic() - 60
    await agents._follow(agents.live[SID])
    await asyncio.sleep(0.02)
    assert sent == [("Claude a terminé", "projet", SID)]
    await agents._follow(agents.live[SID])
    await asyncio.sleep(0.02)
    assert len(sent) == 1  # une seule notification par tour


def test_account_is_chosen_at_start_and_kept_for_later_messages(tmp_path):
    (tmp_path / "projects").mkdir()
    for name, logged in (("travail", True), ("neuf", False)):
        d = tmp_path / "accounts" / name
        (d / "projects/-p").mkdir(parents=True)
        if logged:
            (d / ".credentials.json").write_text("{}")
    r = FakeRunner()
    with TestClient(app_for(r, claude_home=str(tmp_path))) as c:
        assert c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "account": "inconnu"}).status_code == 400
        assert c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "account": "neuf"}).status_code == 400  # pas encore connecté
        sid = c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "x", "account": "travail"}).json()["id"]
        assert [x["account"] for x in r.calls if x["op"] == "start"] == ["travail"]
        c.post(f"/api/agent/sessions/{sid}/mode", json={"mode": "auto"})
        assert [x["account"] for x in r.calls if x["op"] == "start"][-1] == "travail"  # la session reste sur son compte


def test_account_login_returns_an_anthropic_link_then_takes_the_code_without_logging_it():
    class LoginRunner(FakeRunner):
        url = "https://claude.com/cai/oauth/authorize?code=true"

        async def call(self, req, timeout=10):
            if req["op"] == "login":
                self.calls.append(req)
                return {"url": self.url}
            return await super().call(req, timeout)
    r = LoginRunner()
    with TestClient(app_for(r)) as c:
        assert c.post("/api/agent/accounts/Mauvais Nom/login").status_code in (400, 404)
        assert c.post("/api/agent/accounts/travail/login").json() == {"url": r.url}
        assert c.post("/api/agent/accounts/travail/code", json={"code": " SECRET-CODE-123 "}).status_code == 200
        assert r.calls[-1] == {"op": "login_code", "account": "travail", "code": "SECRET-CODE-123"}
        audit = json.dumps(c.get("/api/audit").json())
        assert "claude-login-code" in audit and "SECRET-CODE" not in audit
        r.url = "https://evil.example/phish"
        assert c.post("/api/agent/accounts/travail/login").status_code == 502  # jamais un lien hors Anthropic
    with TestClient(app_for(LoginRunner(), read_only=True)) as c:
        assert c.post("/api/agent/accounts/travail/login").status_code == 403


PNG_B64 = "iVBORw0KGgo="  # début de PNG : suffisant, Atoll ne décode pas l'image


def test_images_are_checked_then_passed_to_the_service():
    r = FakeRunner()
    with TestClient(app_for(r)) as c:
        sid = c.post("/api/agent/sessions", json={"cwd": "/home/u/p", "text": "", "images": [{"media_type": "image/png", "data": PNG_B64}]}).json()["id"]
        assert [x for x in r.calls if x["op"] == "send"][0]["images"] == [{"media_type": "image/png", "data": PNG_B64}]
        send = lambda **kw: c.post(f"/api/agent/sessions/{sid}/send", json=kw).status_code
        assert send(text="regarde", images=[{"media_type": "image/png", "data": PNG_B64}]) == 200
        assert send(text="") == 400  # ni texte ni image
        assert send(text="x", images=[{"media_type": "image/svg+xml", "data": PNG_B64}]) == 400  # le SVG peut contenir du script
        assert send(text="x", images=[{"media_type": "image/png", "data": "pas du base64 !"}]) == 400
        assert send(text="x", images=[{"media_type": "image/png", "data": PNG_B64}] * 7) == 400
        assert send(text="x", images=[{"media_type": "image/png", "data": "A" * (12 * 1024 * 1024)}]) == 413


def test_runner_builds_the_message_with_images_before_the_text():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("claude_runner", Path(__file__).parents[2] / "scripts" / "claude-runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    img = {"media_type": "image/png", "data": PNG_B64}
    assert runner.user_message(" salut ", None)["message"]["content"] == "salut"
    content = runner.user_message("regarde", [img])["message"]["content"]
    assert [b["type"] for b in content] == ["image", "text"] and content[0]["source"] == {"type": "base64", **img}
    assert runner.user_message("", [img]) is not None and runner.user_message("", []) is None
    assert runner.user_message("x", [{**img, "media_type": "image/svg+xml"}]) is None
    assert runner.user_message("x", [{**img, "data": "a b; rm"}]) is None
    assert runner.user_message("x", [img] * 7) is None


def test_runner_sequence_keeps_growing_once_the_buffer_is_full():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("claude_runner", Path(__file__).parents[2] / "scripts" / "claude-runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    s = runner.Session(SID, "/p")
    for i in range(runner.KEEP + 5):
        s.emit({"i": i})
    assert (s.seq, s.first, len(s.log)) == (runner.KEEP + 5, 5, runner.KEEP)
    assert s.log[s.seq - 1 - s.first] == {"i": runner.KEEP + 4}


def test_runner_schedules_resume_after_usage_limit():
    import importlib.util
    from datetime import datetime, timezone
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("claude_runner", Path(__file__).parents[2] / "scripts" / "claude-runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc).timestamp()
    now = utc(2026, 12, 2, 10, 40)
    assert runner.reset_time("You've hit your 5-hour limit · resets 11:40am (UTC)", now) == utc(2026, 12, 2, 11, 40)
    assert runner.reset_time("resets 1am (Europe/Paris)", now) == utc(2026, 12, 3, 0, 0)  # heure passée : demain
    assert runner.reset_time("weekly limit · resets Dec 9, 6am (UTC)", now) == utc(2026, 12, 9, 6, 0)
    assert runner.reset_time("autre erreur", now) is None

    s = runner.Session(SID, "/p")
    assert runner.watch_limit(s, {"type": "result"}) == 0
    later = runner.time.time() + 3600
    runner.watch_limit(s, {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": later}})
    runner.watch_limit(s, {"type": "assistant", "error": "rate_limit", "message": {"content": []}})
    assert runner.watch_limit(s, {"type": "result"}) == later + 60
    assert runner.watch_limit(s, {"type": "result"}) == 0

    import asyncio
    sent = []

    async def write(msg):
        sent.append(msg["message"]["content"])
    s.write, s.proc = write, type("P", (), {"returncode": None})()
    s.resume_at = past = runner.time.time() - 1
    asyncio.run(runner.resume_later(s, past))
    asyncio.run(runner.resume_later(s, past))  # reprise annulée ou déjà faite : rien de plus
    assert sent == ["continue"] and s.running and s.resume_at == 0
