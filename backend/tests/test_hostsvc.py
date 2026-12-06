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


# --- Unity : arrêt après inactivité et build (scripts/hostunity.py, et routes /api/hostsvc/unity-build) ---
import asyncio  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402

import hostunity  # noqa: E402  (scripts/ est déjà dans sys.path : host-services.py l'y ajoute)

TCP = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 00000000:17C0 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 1
   1: 6440000A:17C0 6440000B:D431 01 00000000:00000000 00:00000000 00000000  1000        0 2
   2: 6440000A:D431 6440000B:17C0 01 00000000:00000000 00:00000000 00000000  1000        0 3
"""


def test_unity_viewers_and_idle_rule(monkeypatch):
    assert hostunity.count_established(TCP, 6080) == 1  # 0x17C0 = 6080 : l'écoute (0A) et le port distant ne comptent pas
    assert hostunity.count_established(TCP, 5900) == 0
    monkeypatch.setitem(hostunity.IDLE, "since", None)
    step = hostunity.idle_step
    assert step(0, running=True, watched=False, building=False, minutes=20) is False
    assert step(1199, True, False, False, 20) is False
    assert step(1200, True, False, False, 20) is True
    assert step(1300, True, True, False, 20) is False and hostunity.IDLE["since"] is None  # un écran ouvert remet à zéro
    for args in ((0, True, False, True, 20), (0, True, False, False, 0), (0, False, False, False, 20)):  # build, désactivé, arrêté
        assert step(*args) is False and step(args[0] + 99999, *args[1:]) is False


def test_unity_config_and_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(hostunity, "CONF", str(tmp_path))
    assert hostunity.config()["idle_minutes"] == 20 and not hostunity.check(hostunity.config())[0]
    proj = tmp_path / "jeu"
    (proj / "Assets").mkdir(parents=True)
    (tmp_path / "unity").write_text(f"# réglages\nunity={sys.executable}\nproject={proj}\nidle_minutes=abc\ntarget=PS5\n", encoding="utf-8")
    c = hostunity.config()
    assert c["idle_minutes"] == 20 and hostunity.check(c) == (False, "target doit valoir Linux64 ou Win64")
    c["target"] = "Win64"
    assert hostunity.check(c) == (True, "")
    cmd = hostunity.command(c, "/out", "/out/build.log")
    assert cmd[1:3] == ["-batchmode", "-quit"] and cmd[-4:] == ["-buildWindows64Player", os.path.join("/out", "jeu.exe"), "-logFile", "/out/build.log"]


async def test_unity_build_runs_zips_and_refuses_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(hostunity, "CONF", str(tmp_path))
    proj = tmp_path / "jeu"
    (proj / "Assets").mkdir(parents=True)
    (tmp_path / "unity").write_text(f"unity={sys.executable}\nproject={proj}\noutput={tmp_path / 'out'}\n", encoding="utf-8")
    monkeypatch.setattr(hostunity, "command", lambda c, out, log: [sys.executable, "-c", f"open({log!r}, 'w').write('Build succeeded')"])

    async def no_stop():
        return False
    assert (await hostunity.start(True, no_stop))["error"].startswith("Impossible d'arrêter")  # éditeur ouvert qui ne se ferme pas
    assert hostunity.BUILD == {}
    r = await hostunity.start(False, no_stop)
    assert r["ok"] and (await hostunity.start(False, no_stop))["error"] == "Un build est déjà en cours"
    for _ in range(200):
        if not hostunity.BUILD:
            break
        await asyncio.sleep(0.05)
    last = hostunity.status()["last"]
    assert last["ok"] and last["log"] == "Build succeeded" and last["zip"].endswith(".zip") and Path(last["zip"]).exists()
    assert hostunity.cancel() == {"error": "Aucun build en cours"}


class BuildHost(FakeHost):
    async def call(self, req, timeout=100):
        self.calls.append(req)
        return {"ok": True} if req["op"] != "unity_status" else {"configured": True, "running": None, "last": None}


def test_unity_build_routes_confirm_and_audit():
    host = BuildHost()
    with client(host) as c:
        assert c.get("/api/hostsvc/unity-build").json()["configured"] is True
        assert c.post("/api/hostsvc/unity-build").status_code == 200  # éditeur fermé : pas de confirmation
        assert c.post("/api/hostsvc/unity-build", json={"stop_editor": True}).status_code == 409  # fermer l'éditeur : confirmation
        assert c.post("/api/hostsvc/unity-build", json={"stop_editor": True, "confirm": True}).status_code == 200
        assert c.post("/api/hostsvc/unity-build/cancel").status_code == 409
        assert c.post("/api/hostsvc/unity-build/cancel", json={"confirm": True}).status_code == 200
        assert [x.get("stop_editor") for x in host.calls if x["op"] == "unity_build"] == [False, True]
        actions = [e["action"] for e in c.get("/api/audit").json()["entries"]]
        assert actions.count("unity-build") == 2 and "unity-build-cancel" in actions
    with client(BuildHost(), read_only=True) as c:
        assert c.post("/api/hostsvc/unity-build").status_code == 403
