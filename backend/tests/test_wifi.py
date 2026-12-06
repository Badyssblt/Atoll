"""Wi-Fi allumé / éteint : service de l'hôte (rfkill, garde-fou filaire) et routeur de la boîte aux lettres."""
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.wifi import make_router, read_wifi

spec = importlib.util.spec_from_file_location("atoll_wifi", Path(__file__).parents[2] / "scripts" / "atoll-wifi.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def sysfs(root: Path, radio=True, wired=True, soft="0", hard="0"):
    if radio:
        d = root / "class/rfkill/rfkill0"
        d.mkdir(parents=True)
        (d / "type").write_text("wlan\n"); (d / "soft").write_text(soft + "\n"); (d / "hard").write_text(hard + "\n")
        bt = root / "class/rfkill/rfkill1"                   # une radio Bluetooth : jamais touchée
        bt.mkdir(parents=True)
        (bt / "type").write_text("bluetooth\n"); (bt / "soft").write_text("0\n")
    net = root / "class/net"
    for name, kind, up in (("wlan0", "wifi", "down"), ("enp3s0", "eth", "up" if wired else "down"), ("docker0", "virt", "up")):
        (net / name).mkdir(parents=True)
        (net / name / "operstate").write_text(up + "\n")
        if kind != "virt":
            (net / name / "device").mkdir()
        if kind == "wifi":
            (net / name / "wireless").mkdir()
    return root


def test_read_wifi_tells_radio_state_and_wired_link(tmp_path):
    assert read_wifi(str(sysfs(tmp_path / "a"))) == {"present": True, "enabled": True, "hard": False, "wired": True}
    assert read_wifi(str(sysfs(tmp_path / "b", soft="1", wired=False))) == {"present": True, "enabled": False, "hard": False, "wired": False}
    assert read_wifi(str(sysfs(tmp_path / "c", hard="1")))["hard"] is True
    assert read_wifi(str(sysfs(tmp_path / "d", radio=False)))["present"] is False   # docker0 ne compte pas comme câble


@pytest.fixture
def host(tmp_path, monkeypatch):
    box = tmp_path / "box"
    box.mkdir()
    monkeypatch.setattr(script, "BOX", str(box))
    monkeypatch.setattr(script, "SYS", str(tmp_path / "sys"))
    return box, tmp_path / "sys"


def answer(box):
    return json.loads((box / "wifi.json").read_text())


def test_host_blocks_only_wifi_and_keeps_it_across_orders(host):
    box, root = host
    sysfs(root)
    (box / "wifi").write_text("off")
    script.main()
    assert (root / "class/rfkill/rfkill0/soft").read_text() == "1" and (root / "class/rfkill/rfkill1/soft").read_text().strip() == "0"
    assert answer(box)["ok"] is True and not (box / "wifi").exists()
    (box / "wifi").write_text("on")
    script.main()
    assert (root / "class/rfkill/rfkill0/soft").read_text() == "0"


def test_host_refuses_off_without_cable_unknown_orders_and_missing_radio(host):
    box, root = host
    sysfs(root, wired=False)
    (box / "wifi").write_text("off")
    script.main()
    assert answer(box)["ok"] is False and "filaire" in answer(box)["message"]
    assert (root / "class/rfkill/rfkill0/soft").read_text().strip() == "0"
    (box / "wifi").write_text("off; reboot")
    script.main()
    assert answer(box)["ok"] is False and "inconnu" in answer(box)["message"]
    (box / "wifi").write_text("on")
    script.main()
    assert answer(box)["ok"] is True                                                 # allumer reste toujours permis


def test_host_without_radio_or_order_does_nothing(host):
    box, root = host
    sysfs(root, radio=False)
    (box / "wifi").write_text("on")
    script.main()
    assert answer(box)["ok"] is False
    (box / "wifi.json").unlink()
    script.main()                                                                    # pas d'ordre : rien n'est écrit
    assert not (box / "wifi.json").exists()


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def make(sys_root, ctl, admin=True, read_only=False):
    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "admin"
    audit, app = FakeAudit(), FastAPI()
    app.include_router(make_router(str(sys_root), str(ctl), guard, audit, read_only, wait=2, settle=3))
    return TestClient(app), audit


def fake_host(ctl: Path, ok=True, message="Wi-Fi éteint"):
    def loop():
        end = time.time() + 3
        while time.time() < end:
            if (ctl / "wifi").exists():
                (ctl / "wifi").unlink()
                (ctl / "wifi.json").write_text(json.dumps({"ok": ok, "message": message, "at": int(time.time()) + 1}))
                return
            time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()


def test_router_switches_wifi_and_audits(tmp_path):
    root, ctl = sysfs(tmp_path / "sys"), tmp_path / "ctl"
    ctl.mkdir()
    c, audit = make(root, ctl)
    assert c.get("/api/wifi").json() == {"present": True, "enabled": True, "hard": False, "wired": True, "can_set": True}
    fake_host(ctl)
    assert c.post("/api/wifi", json={"enabled": False}).status_code == 200
    assert audit.entries[-1][:3] == ("admin", "wifi", "off")
    fake_host(ctl, ok=False, message="Aucune connexion filaire")
    r = c.post("/api/wifi", json={"enabled": True})
    assert r.status_code == 409 and "filaire" in r.json()["detail"] and audit.entries[-1][3] == "failed"


def test_router_refuses_without_cable_radio_rights_or_service(tmp_path):
    ctl = tmp_path / "ctl"
    ctl.mkdir()
    no_cable = make(sysfs(tmp_path / "a", wired=False), ctl)[0]
    assert no_cable.post("/api/wifi", json={"enabled": False}).status_code == 409
    no_radio = make(sysfs(tmp_path / "b", radio=False), ctl)[0]
    assert no_radio.post("/api/wifi", json={"enabled": True}).status_code == 404
    root = sysfs(tmp_path / "c")
    assert make(root, ctl, admin=False)[0].get("/api/wifi").status_code == 403
    c, audit = make(root, ctl, read_only=True)
    assert c.post("/api/wifi", json={"enabled": False}).status_code == 403 and audit.entries[-1][3] == "refused"
    assert c.get("/api/wifi").json()["can_set"] is False
    assert make(root, tmp_path / "absent")[0].post("/api/wifi", json={"enabled": False}).status_code == 503
