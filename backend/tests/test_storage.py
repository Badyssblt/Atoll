"""Disques : analyse de lsblk / mdstat / zpool par le service root, refus des ordres hors liste, routeur de la boîte aux lettres."""
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.storage import make_router

spec = importlib.util.spec_from_file_location("atoll_storage", Path(__file__).parents[2] / "scripts" / "atoll-storage.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

LSBLK = {"blockdevices": [
    {"name": "nvme0n1", "size": 1000, "type": "disk", "tran": "nvme", "rm": False, "hotplug": False, "fstype": None,
     "children": [{"name": "nvme0n1p2", "size": 900, "type": "part", "fstype": "ext4", "mountpoint": "/"}]},
    {"name": "sdb", "size": 64, "type": "disk", "tran": "usb", "rm": True, "model": "SanDisk ", "fstype": None,
     "children": [{"name": "sdb1", "size": 63, "type": "part", "fstype": "exfat", "label": "CLÉ USB", "mountpoint": None},
                  {"name": "sdb2", "size": 1, "type": "part", "fstype": "swap", "mountpoint": None}]},
]}

MDSTAT = """Personalities : [raid1]
md0 : active raid1 sdc1[1](F) sda1[0]
      976630464 blocks super 1.2 [2/1] [U_]
      [==>..................]  recovery = 12.6% (123/976) finish=80.1min speed=150000K/sec

md1 : active raid1 sdd1[1] sde1[0]
      1000 blocks super 1.2 [2/2] [UU]

unused devices: <none>
"""


def test_removable_only_usb_devices():
    devs = script.removable(LSBLK)
    assert [d["name"] for d in devs] == ["sdb1", "sdb2"]
    assert devs[0]["model"] == "SanDisk" and devs[0]["mountable"] and not devs[1]["mountable"]


def test_mdstat_and_zfs_parsing():
    md0, md1 = script.parse_mdstat(MDSTAT)
    assert md0["degraded"] and md0["status"] == "U_" and md0["progress"] == {"kind": "recovery", "percent": 12.6}
    assert md0["devices"] == ["sdc1 (en panne)", "sda1"] and md0["level"] == "raid1"
    assert not md1["degraded"] and md1["progress"] is None
    pools = script.parse_zpools("tank\t100\t40\t60\tONLINE\n")
    script.parse_snapshots("tank/data@a\t1\t10\ntank@b\t2\t20\nautre@c\t3\t30\n", pools)
    assert pools[0]["health"] == "ONLINE" and [s["name"] for s in pools[0]["snapshots"]] == ["tank@b", "tank/data@a"]


def test_act_refuses_unknown_targets():
    data = {"devices": script.removable(LSBLK), "datasets": ["tank/data"]}
    for line in ("mount nvme0n1p2", "mount sdb2", "unmount sdb1", "snapshot tank/autre", "snapshot tank/data;rm", "rm -rf /", "mount ../x"):
        with pytest.raises(ValueError):
            script.act(line, data)
    assert script.act("scan", data) == "État relevé."


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def make(ctl, admin=True, read_only=False):
    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "admin"
    audit = FakeAudit()
    app = FastAPI()
    app.include_router(make_router(str(ctl), guard, audit, read_only, wait=2, settle=2))
    return TestClient(app), audit


def fake_service(ctl: Path, ok=True):
    """Joue le rôle du service de l'hôte : lit la boîte aux lettres et écrit l'état."""
    def loop():
        end = time.time() + 3
        while time.time() < end:
            box = ctl / "storage"
            if box.exists():
                line = box.read_text()
                box.unlink()
                (ctl / "storage.json").write_text(json.dumps({"ok": ok, "message": f"fait : {line}", "at": int(time.time()) + 1,
                                                               "devices": [], "raid": [], "zfs": []}))
                return
            time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()


def test_router_orders_are_validated_audited_and_answered(tmp_path):
    c, audit = make(tmp_path)
    assert c.get("/api/storage").json() == {"available": True, "read_only": False, "state": None}
    assert c.post("/api/storage", json={"action": "mount", "target": "sdb1; reboot"}).status_code == 400
    assert c.post("/api/storage", json={"action": "format", "target": "sdb1"}).status_code == 400
    fake_service(tmp_path)
    r = c.post("/api/storage", json={"action": "mount", "target": "sdb1"})
    assert r.status_code == 200 and r.json()["message"] == "fait : mount sdb1"
    assert audit.entries == [("admin", "storage-mount", "sdb1", "ok", "fait : mount sdb1")]


def test_router_guest_read_only_and_missing_service(tmp_path):
    assert make(tmp_path, admin=False)[0].get("/api/storage").status_code == 403
    c, audit = make(tmp_path, read_only=True)
    assert c.post("/api/storage", json={"action": "unmount", "target": "sdb1"}).status_code == 403
    assert audit.entries[0][3] == "refused"
    assert make(tmp_path / "absent")[0].post("/api/storage/scan").status_code == 503
