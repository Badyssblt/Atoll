"""Limite de charge de la batterie : service de l'hôte (liste blanche) et routeur de la boîte aux lettres."""
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.battery import make_router
from app.power import read_supplies

spec = importlib.util.spec_from_file_location("atoll_battery", Path(__file__).parents[2] / "scripts" / "atoll-battery.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def bat(root, name, **files):
    d = root / name
    d.mkdir(parents=True)
    for k, v in {"type": "Battery", "capacity": 100, "status": "Full", **files}.items():
        (d / k).write_text(str(v))


def test_script_only_writes_a_valid_limit_to_a_battery_that_supports_it(tmp_path, monkeypatch):
    bat(tmp_path, "BAT1", charge_control_end_threshold=100)
    bat(tmp_path, "BAT0")
    monkeypatch.setattr(script, "SYS", str(tmp_path))
    for name, pct in (("BAT1", 49), ("BAT1", 101), ("BAT0", 80), ("../BAT1", 80), ("ABSENT", 80)):
        with pytest.raises(ValueError):
            script.apply(name, pct)
    script.apply("BAT1", 80)
    assert (tmp_path / "BAT1/charge_control_end_threshold").read_text() == "80"


def test_script_order_is_saved_and_reapplied_at_boot(tmp_path, monkeypatch):
    bat(tmp_path / "sys", "BAT1", charge_control_end_threshold=100)
    (tmp_path / "box").mkdir()
    for k, v in (("SYS", tmp_path / "sys"), ("BOX", tmp_path / "box"), ("STATE", tmp_path / "state" / "battery.json")):
        monkeypatch.setattr(script, k, str(v))
    (tmp_path / "box/battery").write_text("limit BAT1 75")
    assert script.main() == 0
    assert json.loads((tmp_path / "box/battery.json").read_text())["ok"] is True
    (tmp_path / "sys/BAT1/charge_control_end_threshold").write_text("100")   # le noyau a tout oublié (redémarrage)
    assert script.main() == 0
    assert (tmp_path / "sys/BAT1/charge_control_end_threshold").read_text() == "75"
    (tmp_path / "box/battery").write_text("limit BAT1 80; reboot")
    script.main()
    assert json.loads((tmp_path / "box/battery.json").read_text())["ok"] is False


def test_read_supplies_reports_the_current_limit(tmp_path):
    bat(tmp_path / "class/power_supply", "BAT1", charge_control_end_threshold=80)
    bat(tmp_path / "class/power_supply", "BAT0")
    a, b = read_supplies(tmp_path)
    assert (a["name"], a["can_limit"], a["limit"]) == ("BAT0", False, None)
    assert (b["name"], b["can_limit"], b["limit"]) == ("BAT1", True, 80)


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


async def batteries():
    return [{"name": "BAT1", "can_limit": True}, {"name": "BAT0", "can_limit": False}]


def make(ctl, admin=True, read_only=False):
    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "admin"
    audit = FakeAudit()
    app = FastAPI()
    app.include_router(make_router(str(ctl), guard, audit, batteries, read_only, wait=2, settle=2))
    return TestClient(app), audit


def fake_service(ctl: Path):
    def loop():
        end = time.time() + 3
        while time.time() < end:
            box = ctl / "battery"
            if box.exists():
                line = box.read_text()
                box.unlink()
                (ctl / "battery.json").write_text(json.dumps({"ok": True, "message": f"fait : {line}", "at": int(time.time()) + 1}))
                return
            time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()


def test_router_limits_a_capable_battery_and_audits(tmp_path):
    c, audit = make(tmp_path)
    assert c.post("/api/battery/limit", json={"name": "BAT1", "percent": 40}).status_code == 422
    assert c.post("/api/battery/limit", json={"name": "BAT1; x", "percent": 80}).status_code == 422
    assert c.post("/api/battery/limit", json={"name": "BAT0", "percent": 80}).status_code == 404
    fake_service(tmp_path)
    r = c.post("/api/battery/limit", json={"name": "BAT1", "percent": 80})
    assert r.status_code == 200 and r.json()["message"] == "fait : limit BAT1 80"
    assert audit.entries[-1] == ("admin", "battery-limit", "BAT1", "ok", "80 % : fait : limit BAT1 80")


def test_router_guest_read_only_and_missing_service(tmp_path):
    body = {"name": "BAT1", "percent": 80}
    assert make(tmp_path, admin=False)[0].post("/api/battery/limit", json=body).status_code == 403
    c, audit = make(tmp_path, read_only=True)
    assert c.post("/api/battery/limit", json=body).status_code == 403 and audit.entries[-1][3] == "refused"
    assert make(tmp_path / "absent")[0].post("/api/battery/limit", json=body).status_code == 503
