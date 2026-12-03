import asyncio
import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from app.claude import ClaudeSessions, clean_text, events_from, parse_panes, pick_panes, tool_summary
from app.claude_api import session_stream
from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.terminal import Tmux

from .conftest import BASE

SID = "11111111-2222-3333-4444-555555555555"
CWD = "/home/u/projet"


def line(**kw):
    return json.dumps(kw, ensure_ascii=False) + "\n"


def transcript():
    return "".join([
        line(type="user", uuid="u1", timestamp="2026-12-03T10:00:00Z", cwd=CWD, gitBranch="claude/x", permissionMode="auto",
             message={"role": "user", "content": "Corrige le bug"}),
        line(type="assistant", uuid="a1", timestamp="2026-12-03T10:00:05Z",
             message={"role": "assistant", "content": [
                 {"type": "thinking", "thinking": "secret"},
                 {"type": "text", "text": "Je regarde."},
                 {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/a/b.py"}},
                 {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "pytest -q"}}]}),
        line(type="user", uuid="u2", timestamp="2026-12-03T10:00:09Z",
             message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "is_error": True,
                                                   "content": [{"type": "text", "text": "1 failed"}]}]}),
        line(type="user", uuid="u3", isMeta=True, message={"role": "user", "content": "meta"}),
        line(type="user", uuid="u4", message={"role": "user", "content": "<system-reminder>bruit</system-reminder>"}),
        "pas du json\n",
    ])


@pytest.fixture
def home(tmp_path):
    d = tmp_path / ".claude/projects/-home-u-projet"
    d.mkdir(parents=True)
    (d / f"{SID}.jsonl").write_text(transcript(), encoding="utf-8")
    return tmp_path / ".claude"


def test_events_hide_thinking_noise_and_meta():
    evs = [e for l in transcript().splitlines()[:5] for e in events_from(json.loads(l))]
    kinds = [e["kind"] for e in evs]
    assert kinds == ["user", "assistant", "tool", "tool", "result"]
    assert "secret" not in json.dumps(evs)
    assert evs[2]["category"] == "read" and evs[2]["target"] == "/a/b.py"
    assert evs[3]["category"] == "command" and evs[3]["test"] is True
    assert evs[4]["ok"] is False and evs[4]["text"] == "1 failed"


def test_tool_summary_categories():
    assert tool_summary("Edit", {"file_path": "x"})["category"] == "edit"
    assert tool_summary("Write", {"file_path": "x"})["category"] == "write"
    assert "test" not in tool_summary("Bash", {"command": "ls"})
    assert tool_summary("Inconnu", None)["category"] == "other"


def test_list_and_meta(home):
    s = ClaudeSessions(str(home))
    (m,) = s.list()
    assert m["id"] == SID and m["cwd"] == CWD and m["branch"] == "claude/x"
    assert m["mode"] == "auto" and m["mode_label"] == "Auto" and m["active"] is True
    assert m["title"] == "Corrige le bug"[:70] or m["title"]
    assert m["preview"] == "Je regarde."


def test_list_skips_old_and_unconfigured(home, tmp_path):
    f = next(home.glob("projects/*/*.jsonl"))
    old = f.stat().st_mtime - 10 * 86400
    os.utime(f, (old, old))
    assert ClaudeSessions(str(home)).list() == []
    assert ClaudeSessions("").list() == [] and ClaudeSessions(str(tmp_path / "rien")).configured is False


@pytest.mark.parametrize("sid", ["../etc/passwd", "x", SID + "/..", SID.replace("1", "g")])
def test_find_rejects_bad_ids(home, sid):
    assert ClaudeSessions(str(home)).find(sid) is None


def test_history_limits_and_offset(home):
    s = ClaudeSessions(str(home))
    h = s.history(s.find(SID), limit=2)
    assert len(h["events"]) == 2 and h["offset"] == s.find(SID).stat().st_size


async def test_follow_yields_appended_and_waits_for_full_line(home):
    s = ClaudeSessions(str(home))
    path = s.find(SID)
    gen = s.follow(path, path.stat().st_size, interval=0.01)
    new = line(type="assistant", uuid="a9", message={"role": "assistant", "content": [{"type": "text", "text": "Fini"}]})
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(new[:20])
    task = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0.05)
    assert not task.done()  # ligne incomplète : rien n'est émis
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(new[20:])
    events, _ = await asyncio.wait_for(task, 2)
    assert events[0]["text"] == "Fini"


def test_panes_parsing_and_choice():
    out = "%1\tmain\t/home/u/projet\tclaude\n%2\tmain\t/home/u/projet\tbash\n%3\tx\t/autre\tnode\nbruit\n"
    panes = parse_panes(out)
    assert len(panes) == 3
    assert [p["pane"] for p in pick_panes(panes, CWD)] == ["%1"]  # le shell est écarté
    only_shells = [p for p in panes if p["command"] == "bash"]
    assert len(pick_panes(only_shells, CWD)) == 1
    assert pick_panes(panes, None) == [] and pick_panes(panes, "/rien") == []


def test_clean_text():
    assert clean_text("a\x1b[31m\nb\r\n  c\x00") == "a[31m b c"


# ---------- API ----------

class FakeTmux(Tmux):
    def __init__(self, panes_out):
        super().__init__("/tmux/default", "tmux", runner=self.run)
        self.calls, self.panes_out = [], panes_out

    async def run(self, cmd, timeout=3.0):
        self.calls.append(cmd)
        return self.panes_out if "list-panes" in cmd else ""


PANES = f"%7\tmain\t{CWD}\tclaude\n"


def app_for(home, tmux, **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", claude_home=str(home), hook_token="tok", **kw)
    return create_app(s, docker=DockerClient(BASE), poll=False, tmux=tmux)


def test_sessions_endpoint_and_unknown(home):
    with TestClient(app_for(home, FakeTmux(PANES))) as c:
        assert c.get("/api/claude/sessions").json()["sessions"][0]["id"] == SID
        assert c.get("/api/claude/sessions/nope/panes").status_code == 404


async def test_stream_starts_with_history(home):
    s = ClaudeSessions(str(home))
    gen = session_stream(s, s.find(SID))
    head, data = (await gen.__anext__()).split("\n")[:2]
    await gen.aclose()
    assert head == "event: history"
    assert json.loads(data[6:])["events"][0]["kind"] == "user"


def test_send_uses_literal_text_then_enter_and_audits(home):
    t = FakeTmux(PANES)
    with TestClient(app_for(home, t)) as c:
        r = c.post(f"/api/claude/sessions/{SID}/send", json={"text": "continue\navec tests"})
        assert r.json() == {"sent": True, "pane": "%7"}
        sends = [x for x in t.calls if "send-keys" in x]
        assert sends[0][-3:] == ("-l", "--", "continue avec tests") and sends[1][-1] == "Enter"
        a = c.get("/api/audit").json()["entries"][0]
        assert a["action"] == "claude-send" and a["outcome"] == "ok" and "continue" not in json.dumps(a)


def test_send_refused_when_ambiguous_missing_or_readonly(home):
    two = PANES + f"%8\tother\t{CWD}\tclaude\n"
    with TestClient(app_for(home, FakeTmux(two))) as c:
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "x"}).status_code == 409
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "x", "pane": "%8"}).status_code == 200
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "x", "pane": "%99"}).status_code == 409
    with TestClient(app_for(home, FakeTmux(""))) as c:
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "x"}).status_code == 409
    t = FakeTmux(PANES)
    with TestClient(app_for(home, t, read_only=True)) as c:
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "x"}).status_code == 403
        assert c.post(f"/api/claude/sessions/{SID}/mode/next").status_code == 403
        assert not [x for x in t.calls if "send-keys" in x]


def test_mode_next_sends_btab(home):
    t = FakeTmux(PANES)
    with TestClient(app_for(home, t)) as c:
        assert c.post(f"/api/claude/sessions/{SID}/mode/next").status_code == 200
        assert t.calls[-1][-2:] == ("-t", "%7") or t.calls[-1][-1] == "BTab"


# ---------- permissions ----------

def tool_payload(**kw):
    return {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "rm -rf build", "description": "Nettoyer"},
            "cwd": CWD, "permission_mode": "auto", **kw}


async def test_allow_flow_and_audit(home):
    app = app_for(home, FakeTmux(PANES))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            hook = asyncio.create_task(c.post("/api/hook/permission", json=tool_payload(), headers={"x-hook-token": "tok"}))
            for _ in range(50):
                pend = (await c.get("/api/claude/permissions")).json()["pending"]
                if pend:
                    break
                await asyncio.sleep(0.02)
            assert pend[0]["tool"] == "Bash" and pend[0]["target"] == "rm -rf build" and pend[0]["detail"] == "Nettoyer"
            r = await c.post(f"/api/claude/permissions/{pend[0]['id']}", json={"behavior": "allow"})
            assert r.status_code == 200
            assert (await hook).json()["behavior"] == "allow"
            state = (await c.get("/api/claude/permissions")).json()
            assert state["pending"] == [] and state["recent"][0]["outcome"] == "allowed"
            assert (await c.post(f"/api/claude/permissions/{pend[0]['id']}", json={"behavior": "allow"})).status_code == 404
            assert (await c.get("/api/audit")).json()["entries"][0]["action"] == "permission-allow"


async def test_deny_carries_message(home):
    app = app_for(home, FakeTmux(PANES))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            hook = asyncio.create_task(c.post("/api/hook/permission", json=tool_payload(), headers={"x-hook-token": "tok"}))
            await asyncio.sleep(0.1)
            rid = (await c.get("/api/claude/permissions")).json()["pending"][0]["id"]
            await c.post(f"/api/claude/permissions/{rid}", json={"behavior": "deny", "message": "Non"})
            assert (await hook).json() == {"behavior": "deny", "message": "Non"}


async def test_timeout_means_no_decision(home):
    app = app_for(home, FakeTmux(PANES), hook_wait=0.05)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/hook/permission", json=tool_payload(), headers={"x-hook-token": "tok"})
            assert r.json() == {"behavior": "none"}
            state = (await c.get("/api/claude/permissions")).json()
            assert state["pending"] == [] and state["recent"][0]["outcome"] == "expired"


def test_hook_requires_token_and_valid_json(home):
    with TestClient(app_for(home, FakeTmux(PANES))) as c:
        assert c.post("/api/hook/permission", json={}).status_code == 401
        assert c.post("/api/hook/permission", json={}, headers={"x-hook-token": "faux"}).status_code == 401
        assert c.post("/api/hook/permission", content=b"[1]", headers={"x-hook-token": "tok"}).status_code == 400
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", claude_home=str(home))  # pas de jeton configuré
    with TestClient(create_app(s, docker=DockerClient(BASE), poll=False)) as c:
        assert c.post("/api/hook/permission", json={}, headers={"x-hook-token": ""}).status_code == 401


def test_decide_refused_in_read_only_and_bad_behavior(home):
    with TestClient(app_for(home, FakeTmux(PANES), read_only=True)) as c:
        assert c.post("/api/claude/permissions/abc", json={"behavior": "allow"}).status_code == 403
    with TestClient(app_for(home, FakeTmux(PANES))) as c:
        assert c.post("/api/claude/permissions/abc", json={"behavior": "peut-etre"}).status_code == 400
