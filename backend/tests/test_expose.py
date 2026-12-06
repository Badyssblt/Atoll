"""Exposition sur Internet (Funnel) : analyse de `tailscale serve status`, ports vérifiés, routeur de la boîte aux lettres."""
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.expose import make_router

spec = importlib.util.spec_from_file_location("atoll_expose", Path(__file__).parents[2] / "scripts" / "atoll-expose.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

STATUS = {"TCP": {"443": {"HTTPS": True}, "8443": {"HTTPS": True}},
          "Web": {"srv.tail1234.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8080"}}},
                  "srv.tail1234.ts.net:8443": {"Handlers": {"/": {"Proxy": "http://100.64.0.1:3001"}}}},
          "AllowFunnel": {"srv.tail1234.ts.net:8443": True, "srv.tail1234.ts.net:443": False}}


def test_parse_funnel_only_lists_what_is_public():
    assert script.parse_funnel(STATUS) == [{"host": "srv.tail1234.ts.net", "port": 8443, "target": 3001}]
    assert script.parse_funnel({}) == []


def test_published_ports_only_on_the_tailscale_ip():
    ps = "100.64.0.1:3001->3001/tcp\n0.0.0.0:80->80/tcp, :::80->80/tcp\n100.64.0.1:8096->8096/tcp, 100.64.0.1:7359->7359/udp\n127.0.0.1:9000->9000/tcp\n"
    assert script.published_ports(ps, "100.64.0.1") == {3001, 8096, 7359}


def test_act_refuses_everything_outside_the_allowlist(monkeypatch):
    calls = []
    monkeypatch.setattr(script, "run", lambda cmd, timeout=60: calls.append(cmd) or type("R", (), {"returncode": 0, "stdout": "100.64.0.1:3001->3001/tcp", "stderr": ""})())
    data = {"tailscale": True, "ip": "100.64.0.1", "host": "srv.ts.net", "funnel": [{"port": 10000, "url": "x", "target": 1}]}
    for line in ("on 443 3001", "on 80 3001", "on 8443 22", "on 8443 3002", "on 10000 3001", "off 443", "on 8443 3001; reboot", "on 8443", "rm -rf /", "off"):
        with pytest.raises(ValueError):
            script.act(line, data)
    assert not any(c[:2] == ["tailscale", "funnel"] for c in calls)  # rien n'a atteint Funnel
    assert script.act("on 8443 3001", data) == "Publiée sur https://srv.ts.net:8443"
    assert calls[-1] == ["tailscale", "funnel", "--bg", "--https=8443", "http://100.64.0.1:3001"]
    assert script.act("off 8443", data).startswith("Le port public 8443")
    assert calls[-1] == ["tailscale", "funnel", "--https=8443", "off"]
    with pytest.raises(ValueError):
        script.act("on 8443 3001", {**data, "tailscale": False})


def test_funnel_errors_say_what_to_do():
    assert "certificats HTTPS" in script.explain("Serve is not enabled on your tailnet. To enable, visit: https://login.tailscale.com/f/serve?node=x (HTTPS certificates)")
    assert "attribut" in script.explain("Funnel is not enabled on your tailnet: add the funnel nodeAttr in the ACL")
    assert script.explain("autre chose") == "autre chose"


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


async def apps():
    return [{"id": "jellyfin", "name": "Jellyfin", "web_port": 8096}]


def make(ctl, admin=True, read_only=False):
    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "admin"
    audit = FakeAudit()
    app = FastAPI()
    app.include_router(make_router(str(ctl), guard, audit, apps, read_only, wait=2, settle=2))
    return TestClient(app), audit


def fake_service(ctl: Path, ok=True):
    def loop():
        end = time.time() + 3
        while time.time() < end:
            box = ctl / "expose"
            if box.exists():
                line = box.read_text()
                box.unlink()
                (ctl / "expose.json").write_text(json.dumps({"ok": ok, "message": f"fait : {line}", "at": int(time.time()) + 1, "funnel": []}))
                return
            time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()


def test_router_publishes_only_installed_web_apps_with_confirmation(tmp_path):
    c, audit = make(tmp_path)
    assert c.get("/api/expose").json()["apps"] == [{"id": "jellyfin", "name": "Jellyfin", "web_port": 8096}]
    assert c.post("/api/expose", json={"app": "jellyfin", "port": 443, "confirm": True}).status_code == 400
    assert c.post("/api/expose", json={"app": "jellyfin", "port": 8443}).status_code == 409                 # confirmation
    assert c.post("/api/expose", json={"app": "atoll", "port": 8443, "confirm": True}).status_code == 404   # pas une app du Centre d'apps
    assert audit.entries[-1][3] == "refused"
    fake_service(tmp_path)
    r = c.post("/api/expose", json={"app": "jellyfin", "port": 8443, "confirm": True})
    assert r.status_code == 200 and r.json()["message"] == "fait : on 8443 8096"   # le port vient d'Atoll, pas du client
    assert audit.entries[-1] == ("admin", "expose-on", "jellyfin", "ok", "port 8443 : fait : on 8443 8096")
    fake_service(tmp_path)
    assert c.post("/api/expose/off", json={"port": 8443}).json()["message"] == "fait : off 8443"


def test_router_guest_read_only_and_missing_service(tmp_path):
    assert make(tmp_path, admin=False)[0].get("/api/expose").status_code == 403
    assert make(tmp_path, admin=False)[0].post("/api/expose", json={"app": "jellyfin", "port": 8443, "confirm": True}).status_code == 403
    c, audit = make(tmp_path, read_only=True)
    assert c.post("/api/expose", json={"app": "jellyfin", "port": 8443, "confirm": True}).status_code == 403
    assert audit.entries[-1][3] == "refused"
    assert make(tmp_path / "absent")[0].post("/api/expose/scan").status_code == 503
