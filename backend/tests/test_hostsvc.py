import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.hostsvc import HostError, HostServices
from app.main import create_app

from .conftest import BASE

SCRIPT = Path(__file__).parents[2] / "scripts" / "host-services.py"
spec = importlib.util.spec_from_file_location("host_services", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

SERVICE = {"name": "unity-editor", "description": "Unity", "missing": False, "state": "inactive", "sub": "dead", "enabled": False, "memory": None}


class FakeHost(HostServices):
    def __init__(self, down=False):
        super().__init__("/ctl/services.sock")
        self.calls, self.down = [], down

    async def call(self, req, timeout=100):
        if self.down:
            raise HostError("Le service atoll-services ne répond pas")
        self.calls.append(req)
        if req["op"] == "list":
            return {"services": [SERVICE]}
        if req["name"] != "unity-editor":
            raise HostError("service inconnu")
        return {"ok": True}


def client(host, **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", **kw)
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False, hostsvc=host))


def test_list_start_and_confirmed_stop_are_audited():
    host = FakeHost()
    with client(host) as c:
        v = c.get("/api/hostsvc").json()
        assert v["available"] is True and v["services"] == [SERVICE]
        assert c.post("/api/hostsvc/unity-editor/start").status_code == 200
        assert c.post("/api/hostsvc/unity-editor/stop").status_code == 409  # arrêter / redémarrer demandent une confirmation
        assert c.post("/api/hostsvc/unity-editor/restart", json={"confirm": True}).status_code == 200
        assert [x["action"] for x in host.calls if x["op"] == "do"] == ["start", "restart"]
        assert c.post("/api/hostsvc/nope/start").status_code == 404
        assert c.post("/api/hostsvc/unity-editor/rm", json={"confirm": True}).status_code == 404  # action hors liste
        assert c.post("/api/hostsvc/a;b/start").status_code == 404
        actions = {(e["action"], e["outcome"]) for e in c.get("/api/audit").json()["entries"]}
        assert {("hostsvc-start", "ok"), ("hostsvc-restart", "ok"), ("hostsvc-start", "failed")} <= actions


def test_read_only_and_service_down():
    with client(FakeHost(), read_only=True) as c:
        assert c.post("/api/hostsvc/unity-editor/start").status_code == 403
    with client(FakeHost(down=True)) as c:
        assert c.get("/api/hostsvc").json() == {"available": False, "read_only": False, "services": []}
        assert c.post("/api/hostsvc/unity-editor/start").status_code == 502


def test_helper_allowlist_file_and_systemctl_output(tmp_path, monkeypatch):
    f = tmp_path / "list"
    f.write_text("# commentaire\nunity-editor.service  # éditeur\nunity-editor\n\n../etc/passwd\nnovnc\n", encoding="utf-8")
    monkeypatch.setattr(script, "ALLOW", str(f))
    assert script.allowed() == ["unity-editor", "novnc"]  # doublons, chemins et commentaires écartés
    monkeypatch.setattr(script, "ALLOW", str(tmp_path / "absent"))
    assert script.allowed() == []

    out = ("Id=unity-editor.service\nDescription=Unity Editor\nLoadState=loaded\nActiveState=active\nSubState=running\n"
           "UnitFileState=disabled\nMemoryCurrent=2900000000\n\nId=ghost.service\nDescription=ghost.service\nLoadState=not-found\n"
           "ActiveState=inactive\nSubState=dead\nUnitFileState=\nMemoryCurrent=[not set]\n")
    found = script.parse_show(out)
    assert script.view("unity-editor", found["unity-editor"]) == {
        "name": "unity-editor", "description": "Unity Editor", "missing": False, "state": "active", "sub": "running",
        "enabled": False, "memory": 2900000000}
    assert script.view("ghost", found["ghost"])["missing"] is True and script.view("ghost", found["ghost"])["memory"] is None


async def test_helper_refuses_unlisted_services_and_unknown_actions(tmp_path, monkeypatch):
    f = tmp_path / "list"
    f.write_text("unity-editor\n", encoding="utf-8")
    monkeypatch.setattr(script, "ALLOW", str(f))
    ran = []

    async def fake(*args):
        ran.append(args)
        return 0, ""
    monkeypatch.setattr(script, "systemctl", fake)
    assert (await script.handle({"op": "do", "name": "sshd", "action": "stop"}))["error"] == "service inconnu"
    assert (await script.handle({"op": "do", "name": "unity-editor", "action": "mask"}))["error"] == "action inconnue"
    assert (await script.handle({"op": "shell", "cmd": "id"}))["error"] == "ordre inconnu"
    assert ran == []  # rien n'a été lancé
    assert await script.handle({"op": "do", "name": "unity-editor", "action": "stop"}) == {"ok": True}
    assert ran == [("stop", "unity-editor.service")]
