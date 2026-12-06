import asyncio
import base64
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
    assert m["title"] == "Corrige le bug"
    assert m["preview"] == "Je regarde."


def test_list_skips_old_and_unconfigured(home, tmp_path):
    f = next(home.glob("projects/*/*.jsonl"))
    old = f.stat().st_mtime - 30 * 86400
    os.utime(f, (old, old))
    assert ClaudeSessions(str(home)).list() == []
    assert ClaudeSessions("").list() == [] and ClaudeSessions(str(tmp_path / "rien")).configured is False


def session_file(home, sid, records, folder="-home-u-projet"):
    d = home / "projects" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.jsonl").write_text("".join(line(**r) for r in records), encoding="utf-8")


def convo(uuid="u1", first="Corrige le bug", extra=()):
    return [dict(type="user", uuid=uuid, timestamp="2026-12-03T10:00:00Z", cwd=CWD, message={"role": "user", "content": first}),
            dict(type="assistant", uuid=uuid + "a", timestamp="2026-12-03T10:00:05Z",
                 message={"role": "assistant", "content": [{"type": "text", "text": "Fait."}]}), *extra]


def test_title_is_the_generated_one_not_the_first_message(home):
    other = "22222222-2222-3333-4444-555555555555"
    session_file(home, other, [dict(type="ai-title", aiTitle="Corriger le bug du menu", sessionId=other), *convo("v1")])
    m = next(x for x in ClaudeSessions(str(home)).list() if x["id"] == other)
    assert m["title"] == "Corriger le bug du menu" and m["renamed"] is False


def test_renamed_title_beats_generated_title(home):
    other = "22222222-2222-3333-4444-555555555555"
    session_file(home, other, [dict(type="ai-title", aiTitle="Titre IA"), *convo("v1"), dict(type="custom-title", customTitle="Mon nom")])
    m = next(x for x in ClaudeSessions(str(home)).list() if x["id"] == other)
    assert m["title"] == "Mon nom" and m["renamed"] is True


def test_title_and_first_message_come_from_the_start_of_a_long_session(home):
    """Le titre IA est écrit une seule fois, au début : un fichier plus long que la zone lue en fin ne doit pas le perdre."""
    other = "22222222-2222-3333-4444-555555555555"
    filler = [dict(type="user", uuid=f"f{i}", message={"role": "user", "content": "message intermédiaire " + "x" * 400}) for i in range(1500)]
    session_file(home, other, [dict(type="ai-title", aiTitle="Titre du début"), *convo("v1", "Premier message"), *filler])
    m = next(x for x in ClaudeSessions(str(home)).list() if x["id"] == other)
    assert m["title"] == "Titre du début"
    session_file(home, other, [*convo("v1", "Premier message"), *filler])  # sans titre : le vrai premier message, pas un du milieu
    assert next(x for x in ClaudeSessions(str(home)).list() if x["id"] == other)["title"] == "Premier message"


def test_resumed_session_is_listed_once(home):
    """--resume recopie l'historique dans un nouveau fichier : une seule entrée (la plus récente), avec le nombre de reprises."""
    old, new = "22222222-2222-3333-4444-555555555555", "33333333-2222-3333-4444-555555555555"
    session_file(home, old, convo("r1"))
    session_file(home, new, [*convo("r1"), dict(type="user", uuid="r2", message={"role": "user", "content": "Et ensuite ?"})])
    t = next(home.glob(f"projects/*/{old}.jsonl")).stat().st_mtime
    os.utime(next(home.glob(f"projects/*/{old}.jsonl")), (t - 100, t - 100))
    ids = [m["id"] for m in ClaudeSessions(str(home)).list()]
    assert ids.count(new) == 1 and old not in ids
    assert next(m for m in ClaudeSessions(str(home)).list() if m["id"] == new)["resumed"] == 1


def test_files_without_a_real_conversation_are_hidden(home):
    for i, records in enumerate([[dict(type="last-prompt", lastPrompt="x")],  # rien d'autre
                                 [dict(type="user", uuid="s1", message={"role": "user", "content": "Bonjour"})]]):  # aucune réponse
        session_file(home, f"4444444{i}-2222-3333-4444-555555555555", records)
    assert [m["id"] for m in ClaudeSessions(str(home)).list()] == [SID]


@pytest.mark.parametrize("sid", ["../etc/passwd", "x", SID + "/..", SID.replace("1", "g")])
def test_find_rejects_bad_ids(home, sid):
    assert ClaudeSessions(str(home)).find(sid) is None


def test_history_limits_and_offset(home):
    s = ClaudeSessions(str(home))
    h = s.history(s.find(SID), limit=2)
    assert len(h["events"]) == 2 and h["offset"] == s.find(SID).stat().st_size


def long_session(home, n=1200):
    """Une longue conversation : bien plus que ce qu'une lecture de la fin du fichier ramènerait."""
    sid = "77777777-2222-3333-4444-555555555555"
    records = []
    for i in range(n):
        records.append(dict(type="user", uuid=f"q{i}", timestamp="2026-12-03T10:00:00Z", cwd=CWD,
                            message={"role": "user", "content": f"question {i} " + "x" * 300}))
        records.append(dict(type="assistant", uuid=f"r{i}",
                            message={"role": "assistant", "content": [{"type": "text", "text": f"réponse {i}"}]}))
    session_file(home, sid, records)
    return ClaudeSessions(str(home)), sid


def test_history_reaches_the_very_first_message_by_pages(home):
    s, sid = long_session(home)
    path = s.find(sid)
    assert path.stat().st_size > 600_000
    h = s.history(path, limit=200)
    assert h["total"] == 2400 and h["start"] == 2200 and h["events"][-1]["text"] == "réponse 1199"
    texts, before = [], h["start"]
    while before > 0:  # on remonte page par page jusqu'au début
        page = s.history(path, limit=500, before=before)
        texts = [e["text"] for e in page["events"]] + texts
        before = page["start"]
    assert texts[0].startswith("question 0 ") and len(texts) == 2200
    assert s.history(path, limit=10, before=0)["events"] == []  # rien avant le début


def test_history_only_rereads_what_was_appended(home):
    s, sid = long_session(home, 20)
    path = s.find(sid)
    first = s.history(path)
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(line(type="assistant", uuid="nouveau", message={"role": "assistant", "content": [{"type": "text", "text": "ajout"}]}))
        f.write('{"type": "assistant", "uuid": "coupe"')  # ligne en cours d'écriture : pas encore comptée
    again = s.history(path)
    assert again["total"] == first["total"] + 1 and again["events"][-1]["text"] == "ajout"
    assert again["offset"] < path.stat().st_size  # la ligne partielle sera lue par le suivi, une fois complète


PNG_BYTES = bytes([137, 80, 78, 71, 13, 10, 26, 10]) + b"image"
PNG = base64.b64encode(PNG_BYTES).decode()
IMG_UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def image_session(home, media="image/png", data=PNG):
    session_file(home, SID2, [dict(type="user", uuid=IMG_UUID, message={"role": "user", "content": [
        {"type": "text", "text": "Regarde"}, {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}]}),
        *convo("v9")[1:]])


SID2 = "88888888-2222-3333-4444-555555555555"


def test_images_are_events_and_served_from_the_transcript(home):
    image_session(home)
    s = ClaudeSessions(str(home))
    events = s.history(s.find(SID2))["events"]
    (img,) = [e for e in events if e["kind"] == "image"]
    assert img == {"id": f"{IMG_UUID}:1", "ts": None, "kind": "image", "uuid": IMG_UUID, "index": 1, "media": "image/png"}  # pas de base64 dans l'événement
    assert s.image(s.find(SID2), IMG_UUID, 1) == (base64.b64decode(PNG), "image/png")
    c = TestClient(app_for(home, FakeTmux(PANES)))
    r = c.get(f"/api/claude/sessions/{SID2}/images/{IMG_UUID}/1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == PNG_BYTES
    assert c.get(f"/api/claude/sessions/{SID2}/images/{IMG_UUID}/0").status_code == 404  # le bloc 0 est du texte
    assert c.get(f"/api/claude/sessions/{SID2}/images/{IMG_UUID}/9").status_code == 404
    assert c.get(f"/api/claude/sessions/{SID2}/images/..%2Fx/1").status_code == 404


def test_unsafe_image_types_are_ignored(home):
    image_session(home, media="image/svg+xml")
    s = ClaudeSessions(str(home))
    assert not [e for e in s.history(s.find(SID2))["events"] if e["kind"] == "image"]
    assert s.image(s.find(SID2), IMG_UUID, 1) is None


def test_earlier_endpoint(home):
    s, sid = long_session(home, 50)
    c = TestClient(app_for(home, FakeTmux(PANES)))
    r = c.get(f"/api/claude/sessions/{sid}/events", params={"before": 40, "limit": 10})
    assert r.status_code == 200 and r.json()["start"] == 30 and len(r.json()["events"]) == 10
    assert c.get("/api/claude/sessions/{}/events".format("../x"), params={"before": 1}).status_code == 404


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


class StartTmux(FakeTmux):
    """Serveur tmux avec une session « main » ; `new-session` fait apparaître un shell dans le dossier demandé."""
    def __init__(self, panes_out=""):
        super().__init__(panes_out)

    async def run(self, cmd, timeout=3.0):
        self.calls.append(cmd)
        if "list-sessions" in cmd:
            return "main\t1\t0\t1"
        if "new-session" in cmd:
            self.panes_out += f"%9\t{cmd[cmd.index('-s') + 1]}\t{cmd[cmd.index('-c') + 1]}\tbash\n"
        return self.panes_out if "list-panes" in cmd else ""


def test_start_opens_a_tmux_shell_in_the_project_and_resumes(home):
    t = StartTmux()
    with TestClient(app_for(home, t)) as c:
        assert c.post(f"/api/claude/sessions/{SID}/start").json() == {"started": True}
        new = next(x for x in t.calls if "new-session" in x)
        assert new[-4:] == ("-s", "claude-11111111", "-c", CWD)
        sends = [x for x in t.calls if "send-keys" in x]
        assert sends[0][-3:] == ("-l", "--", f"claude --resume {SID}") and sends[1][-1] == "Enter"
        assert c.get("/api/audit").json()["entries"][0]["action"] == "claude-start"


def test_start_reuses_the_only_shell_and_refuses_when_busy_or_readonly(home):
    t = StartTmux(f"%3\tclaude\t{CWD}\tbash\n")
    with TestClient(app_for(home, t)) as c:
        assert c.post(f"/api/claude/sessions/{SID}/start").status_code == 200
        assert not [x for x in t.calls if "new-session" in x]
    with TestClient(app_for(home, t)) as c:  # un shell n'est pas Claude : on propose de le lancer, on n'y écrit pas
        assert c.get(f"/api/claude/sessions/{SID}/panes").json()["sendable"] is False
        assert c.get(f"/api/claude/sessions/{SID}/panes").json()["startable"] is True
        assert c.post(f"/api/claude/sessions/{SID}/send", json={"text": "rm -rf x"}).status_code == 409
    with TestClient(app_for(home, StartTmux(PANES))) as c:  # claude tourne déjà
        assert c.get(f"/api/claude/sessions/{SID}/panes").json()["startable"] is False
        assert c.post(f"/api/claude/sessions/{SID}/start").status_code == 409
    with TestClient(app_for(home, StartTmux(), read_only=True)) as c:
        assert c.post(f"/api/claude/sessions/{SID}/start").status_code == 403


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


def test_usage_model_and_context_count_each_message_once(home):
    usage = {"input_tokens": 10, "output_tokens": 50, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200}
    msg = lambda i, block: line(type="assistant", uuid=f"m{i}", timestamp="2026-12-03T10:01:00Z", message={
        "id": "msg_1", "role": "assistant", "model": "claude-opus-5-5", "usage": usage, "content": [block]})
    path = home / "projects/-home-u-projet" / f"{SID}.jsonl"
    with open(path, "a", encoding="utf-8") as f:  # un message, deux lignes (une par bloc), même usage
        f.write(msg(1, {"type": "text", "text": "ok"}) + msg(2, {"type": "tool_use", "id": "t9", "name": "TodoWrite",
                "input": {"todos": [{"content": "Lire", "status": "completed"}, {"content": "Corriger", "status": "in_progress"}]}}))
        f.write(line(type="assistant", uuid="m3", message={"id": "msg_s", "model": "<synthetic>", "usage": {"input_tokens": 0}, "content": []}))
    s = ClaudeSessions(str(home))
    h = s.history(path)
    assert h["usage"] == usage
    m = s.meta(path)
    assert (m["model"], m["context"]) == ("claude-opus-5-5", 1210)
    todo = next(e for e in h["events"] if e.get("todos"))
    assert todo["todos"] == [{"text": "Lire", "status": "completed"}, {"text": "Corriger", "status": "in_progress"}]


def test_images_that_claude_looked_at_are_shown_from_the_tool_result(home):
    seen = "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee"
    session_file(home, SID2, [dict(type="user", uuid=IMG_UUID, message={"role": "user", "content": "Montre"}),
        dict(type="user", uuid=seen, message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [
            {"type": "text", "text": "capture"}, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}},
            {"type": "image", "source": {"type": "base64", "media_type": "image/svg+xml", "data": PNG}}]}]}),
        *convo("v9")[1:]])
    s = ClaudeSessions(str(home))
    path = s.find(SID2)
    (img,) = [e for e in s.history(path)["events"] if e["kind"] == "image"]  # le SVG est écarté
    assert (img["uuid"], img["index"], img["sub"], img["tool"]) == (seen, 0, 1, True) and "data" not in img
    assert s.image(path, seen, 0, 1) == (PNG_BYTES, "image/png")
    assert s.image(path, seen, 0, 0) is None and s.image(path, seen, 0, 9) is None and s.image(path, seen, 1, 1) is None
    r = TestClient(app_for(home, FakeTmux(PANES))).get(f"/api/claude/sessions/{SID2}/images/{seen}/0?sub=1")
    assert r.status_code == 200 and r.content == PNG_BYTES


def test_accounts_sessions_are_listed_found_and_tagged(home):
    other = "99999999-2222-3333-4444-555555555555"
    acc = home / "accounts" / "travail"
    session_file(home, SID2, convo("w1"), folder="-home-u-projet")
    (acc / "projects/-home-u-projet").mkdir(parents=True)
    (acc / "projects/-home-u-projet" / f"{other}.jsonl").write_text("".join(line(**r) for r in convo("w2", "Autre compte")), encoding="utf-8")
    (acc / ".credentials.json").write_text("{}")
    (home / "accounts" / "mauvais nom").mkdir(parents=True)  # nom refusé : jamais passé à Claude
    s = ClaudeSessions(str(home))
    assert s.accounts() == [{"name": "travail", "logged": True}]
    assert s.find(other) == acc / "projects/-home-u-projet" / f"{other}.jsonl"
    by_id = {m["id"]: m["account"] for m in s.list()}
    assert by_id[other] == "travail" and by_id[SID2] == ""
    c = TestClient(app_for(home, FakeTmux(PANES)))
    assert c.get("/api/claude/accounts").json() == {"accounts": [{"name": "travail", "logged": True}]}
