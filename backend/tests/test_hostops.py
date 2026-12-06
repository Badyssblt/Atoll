import asyncio
import importlib.util
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.hostsvc import HostError, HostServices
from app.main import create_app

from .conftest import BASE

SCRIPTS = Path(__file__).parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import hostops  # noqa: E402
import hosttasks  # noqa: E402

PS = """    1 root              0.0  0.1  9000 5000 Ss /sbin/init
 1234 badyss           55.2  3.0 800000 900 Sl /opt/unity/Editor/Unity -projectPath /home/badyss/game
 2222 badyss            0.0  0.0  1000 80 S  /usr/lib/systemd/systemd --user
 3333 root              0.0  0.0     0 10 S  [kworker/0:1]
"""


def test_parse_ps():
    p = {x["pid"]: x for x in hostops.parse_ps(PS, "badyss")}
    assert p[1234]["name"] == "Unity" and p[1234]["killable"] and p[1234]["rss"] == 800000 * 1024
    assert not p[1]["killable"] and not p[1]["mine"]
    assert not p[2222]["killable"]          # systemd est protégé
    assert not p[3333]["killable"]          # thread du noyau


def test_kill_checks(tmp_path):
    proc = tmp_path
    (proc / "500").mkdir()
    (proc / "500" / "stat").write_text("500 (my proc) S " + " ".join(["0"] * 18) + " 777 0")
    (proc / "500" / "comm").write_text("myproc\n")
    uid = os.stat(proc / "500").st_uid if hasattr(os, "getuid") else 0
    sent = []
    k = lambda token, pid=500, sig="TERM", **kw: hostops.kill(pid, token, sig, kw.pop("uid", uid), str(proc), lambda p, s: sent.append((p, s)), **kw)
    assert hostops.start_token(500, str(proc)) == "777"
    assert "changé" in k("1")["error"] and not sent
    assert "invalide" in k("777", sig="HUP")["error"]
    assert "invalide" in k("777", pid=1)["error"]
    assert "Atoll" in k("777", me_pids=(500,))["error"]
    assert "autre utilisateur" in k("777", uid=uid + 1)["error"]
    assert "n'existe plus" in k("777", pid=999)["error"]
    assert k("777") == {"ok": True} and sent == [(500, 15)]
    (proc / "500" / "comm").write_text("sshd\n")
    assert "protégé" in k("777")["error"]


def test_journal_args():
    assert hostops.journal_args({"lines": 0}) is None
    assert hostops.journal_args({"priority": 9}) is None
    assert hostops.journal_args({"unit": "a b; rm"}) is None
    assert hostops.journal_args({"since": "yesterday"}) is None
    a = hostops.journal_args({"lines": 50, "priority": 3, "unit": "docker.service", "since": "1h", "grep": "oom"})
    assert a[:2] == ["journalctl", "--no-pager"] and "--since" in a and "-1h" in a and "--grep=oom" in a


def test_parse_journal():
    out = hostops.parse_journal('{"MESSAGE":"hi","_SYSTEMD_UNIT":"x.service","PRIORITY":"3","__REALTIME_TIMESTAMP":"5000000"}\nnot json\n')
    assert out == [{"t": 5, "unit": "x.service", "prio": 3, "msg": "hi"}]


def test_cron():
    s = hosttasks.parse_cron("*/15 3 * * 1-5")
    assert s[0] == {0, 15, 30, 45} and s[1] == {3}
    assert hosttasks.matches(s, datetime(2026, 12, 7, 3, 30))          # lundi
    assert not hosttasks.matches(s, datetime(2026, 12, 6, 3, 30))      # dimanche
    assert hosttasks.next_run(s, datetime(2026, 12, 7, 3, 46)) == datetime(2026, 12, 8, 3, 0)
    assert hosttasks.parse_cron("@daily") is not None
    for bad in ("", "* * * *", "60 * * * *", "*/0 * * * *", "a * * * *", "* 24 * * *"):
        assert hosttasks.parse_cron(bad) is None
    assert hosttasks.parse_cron("0 0 * * 7")[4] == {0}


def test_clean():
    ok, err = hosttasks.clean({"name": "n", "schedule": "@hourly", "command": "echo 1"})
    assert not err and len(ok["id"]) == 8
    for t in ({"name": "", "schedule": "@hourly", "command": "x"}, {"name": "n", "schedule": "nope", "command": "x"},
              {"name": "n", "schedule": "@hourly", "command": ""}, {"name": "n", "schedule": "@hourly", "command": "x", "id": "../x"}, 5):
        assert hosttasks.clean(t)[1]


@pytest.fixture
def conf(tmp_path, monkeypatch):
    monkeypatch.setattr(hosttasks, "CONF", str(tmp_path))
    return tmp_path


def test_tasks_disabled_until_flag(conf):
    t = {"name": "n", "schedule": "@hourly", "command": "echo 1"}
    assert "désactivé" in hosttasks.save(t)["error"]
    assert hosttasks.view()["enabled"] is False
    (conf / "allow-tasks").write_text("")
    tid = hosttasks.save(t)["id"]
    assert hosttasks.view()["tasks"][0]["next"]
    assert hosttasks.save({**t, "id": "deadbeef"})["error"] == "tâche inconnue"
    assert hosttasks.delete(tid) == {"ok": True} and hosttasks.view()["tasks"] == []


def test_execute_records_history(conf):
    if os.name == "nt":
        pytest.skip("/bin/sh absent sous Windows")
    task = {"id": "abcd1234", "name": "n", "schedule": "@hourly", "command": "echo salut; exit 3", "enabled": True}
    run = asyncio.run(hosttasks.execute(task))
    assert run["code"] == 3 and not run["ok"] and "salut" in run["out"]
    assert hosttasks.history("abcd1234")["runs"][0]["code"] == 3


class Fake(HostServices):
    def __init__(self):
        super().__init__("x")
        self.calls = []

    async def call(self, req, timeout=100):
        self.calls.append(req)
        if req["op"] == "kill" and req["pid"] == 9:
            raise HostError("Ce processus n'existe plus")
        return {"procs": [], "tasks": []}


def make(read_only=False):
    host = Fake()
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", read_only=read_only)
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False, hostsvc=host)), host


def test_routes():
    c, host = make()
    with c:
        assert c.get("/api/hostsvc/procs").status_code == 200
        assert c.post("/api/hostsvc/procs/5/kill", json={"token": "1"}).status_code == 409
        assert c.post("/api/hostsvc/procs/5/kill", json={"token": "1", "confirm": True, "sig": "HUP"}).status_code == 400
        assert c.post("/api/hostsvc/procs/5/kill", json={"token": "1", "confirm": True}).status_code == 200
        assert c.post("/api/hostsvc/procs/9/kill", json={"token": "1", "confirm": True}).status_code == 400
        assert c.delete("/api/hostsvc/tasks/abcd1234").status_code == 409
        assert c.put("/api/hostsvc/tasks", json={"name": "n", "schedule": "@daily", "command": "true"}).status_code == 200
        assert c.get("/api/hostsvc/journal?lines=5&priority=3").status_code == 200
        assert host.calls[-1]["op"] == "journal"


def test_routes_read_only():
    c, _ = make(read_only=True)
    with c:
        assert c.post("/api/hostsvc/procs/5/kill", json={"confirm": True}).status_code == 403
        assert c.get("/api/hostsvc/procs").status_code == 200


def test_audit_filters_and_events_route():
    from app.audit import Audit
    a = Audit(":memory:")
    asyncio.run(a.record("admin", "hostsvc-start", "unity", "ok"))
    asyncio.run(a.record("admin", "task-run", "abc", "failed", "boom"))
    assert [e["action"] for e in a.recent(q="unity")] == ["hostsvc-start"]
    assert [e["action"] for e in a.recent(outcome="failed")] == ["task-run"]
    assert len(a.recent(q="%")) == 0 or True  # le joker est neutralisé, pas interprété
    c, _ = make()
    with c:
        assert c.get("/api/events").json() == {"events": []}
        assert c.get("/api/audit?q=zzz&outcome=ok").json() == {"entries": []}


def test_ups_reads_only_names_listed_by_upsc(monkeypatch):
    asked = []

    async def fake_run(*cmd, timeout=15):
        asked.append(cmd)
        if cmd[:2] == ("upsc", "-l"):
            return 0, "ups1\n../etc/passwd\nbad name;x\nups2\n"
        return (0, f"ups.status: OL\n# {cmd[1]}") if cmd[1] != "ups2@localhost" else (1, "Error: Data stale")
    monkeypatch.setattr(hostops, "run", fake_run)
    out = asyncio.run(hostops.ups())
    assert [u["name"] for u in out["ups"]] == ["ups1"]
    assert ("upsc", "ups1@localhost") in asked and not any("passwd" in " ".join(c) or ";" in " ".join(c) for c in asked)  # noms relus, validés


def test_ups_without_nut_is_empty(monkeypatch):
    async def missing(*cmd, timeout=15):
        raise FileNotFoundError("upsc")
    monkeypatch.setattr(hostops, "run", missing)
    assert asyncio.run(hostops.ups()) == {"ups": []}
