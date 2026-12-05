import importlib.util
import json
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.aptup import STALE_RUNNING, make_router, read_status

spec = importlib.util.spec_from_file_location("atoll_apt", Path(__file__).parents[2] / "scripts" / "atoll-apt.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

LIST = """Listing...
openssl/noble-updates,noble-security 3.0.13-0ubuntu3.5 amd64 [upgradable from: 3.0.13-0ubuntu3.4]
htop/noble 3.3.0-4 amd64 [upgradable from: 3.2.2-2]
N: Il y a une ligne qui n'est pas un paquet
"""


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def client(tmp_path, admin=True, read_only=False, ctl=True):
    audit = FakeAudit()

    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "badyss"

    app = FastAPI()
    app.include_router(make_router(str(tmp_path) if ctl else "", guard, audit, read_only, wait=0.5))
    return TestClient(app), audit


def fake_service(box, state="done"):
    """Joue le rôle d'atoll-apt : prend le mot déposé et écrit un état."""
    seen = []

    def run():
        end = time.time() + 2
        while time.time() < end:
            f = box / "apt"
            if f.exists():
                seen.append(f.read_text())
                f.unlink()
                return
            time.sleep(0.02)

    t = threading.Thread(target=run)
    t.start()
    return seen, t


def test_parse_upgradable_keeps_packages_and_flags_security():
    pkgs = script.parse_upgradable(LIST)
    assert [p["name"] for p in pkgs] == ["openssl", "htop"]
    assert pkgs[0] == {"name": "openssl", "old": "3.0.13-0ubuntu3.4", "new": "3.0.13-0ubuntu3.5", "security": True}
    assert pkgs[1]["security"] is False


def test_reboot_info(tmp_path):
    assert script.reboot_info(str(tmp_path)) == {"reboot_required": False, "reboot_pkgs": []}
    (tmp_path / "reboot-required").write_text("*** System restart required ***")
    (tmp_path / "reboot-required.pkgs").write_text("linux-image-6.8\nlibc6\n")
    assert script.reboot_info(str(tmp_path)) == {"reboot_required": True, "reboot_pkgs": ["linux-image-6.8", "libc6"]}


def test_service_takes_only_known_words_and_never_follows_symlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "BOX", str(tmp_path))
    (tmp_path / "apt").write_text("rm -rf /\n")
    assert script.take("apt") == "rm -rf /" and not (tmp_path / "apt").exists()  # lu, puis supprimé ; main() refuse ce mot
    ran = []
    monkeypatch.setattr(script, "sh", lambda *a, **k: ran.append(a) or 0)
    (tmp_path / "apt").write_text("rm -rf /")
    assert script.main() == 0 and ran == [] and not (tmp_path / "apt.json").exists()  # mot inconnu : rien n'est lancé


@pytest.mark.skipif(not hasattr(os, "O_NOFOLLOW"), reason="O_NOFOLLOW : Linux seulement")
def test_service_never_follows_a_symlink(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "BOX", str(tmp_path))
    target = tmp_path / "secret"
    target.write_text("intact")
    (tmp_path / "apt").symlink_to(target)
    assert script.take("apt") == "" and target.read_text() == "intact"
    (tmp_path / "apt.json").symlink_to(target)  # le fichier d'état est remplacé, jamais écrit à travers le lien
    script.put("apt.json", "{}")
    assert target.read_text() == "intact" and not (tmp_path / "apt.json").is_symlink()


def test_service_runs_update_then_upgrade_and_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "BOX", str(tmp_path))
    cmds = []

    def fake_sh(cmd, log, timeout):
        cmds.append(cmd[len(script.APT):])
        log.write("Réception de…\n")
        return 0
    monkeypatch.setattr(script, "sh", fake_sh)
    monkeypatch.setattr(script, "survey", lambda: {"upgradable": script.parse_upgradable(LIST), "reboot_required": True, "reboot_pkgs": ["libc6"]})
    (tmp_path / "apt").write_text("upgrade")
    script.main()
    assert cmds == [["update"], ["-y", "upgrade"]]  # jamais dist-upgrade ni autoremove
    s = json.loads((tmp_path / "apt.json").read_text())
    assert s["state"] == "done" and s["action"] == "upgrade" and len(s["upgradable"]) == 2 and s["reboot_required"] is True
    assert "Réception" in "\n".join(s["log"])
    (tmp_path / "apt").write_text("check")
    cmds.clear()
    script.main()
    assert cmds == [["update"]]  # « check » ne change rien au système


def test_service_reports_a_failed_update(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "BOX", str(tmp_path))
    monkeypatch.setattr(script, "sh", lambda cmd, log, timeout: 100)
    monkeypatch.setattr(script, "survey", lambda: {"upgradable": [], "reboot_required": False, "reboot_pkgs": []})
    (tmp_path / "apt").write_text("upgrade")
    script.main()
    assert json.loads((tmp_path / "apt.json").read_text())["state"] == "failed"


def test_status_reading(tmp_path):
    assert read_status(str(tmp_path)) == {"state": "unknown"}
    assert read_status("") == {"state": "unknown"}
    (tmp_path / "apt.json").write_text("pas du json")
    assert read_status(str(tmp_path))["state"] == "unknown"
    (tmp_path / "apt.json").write_text(json.dumps({"state": "running", "started": 1000, "upgradable": []}))
    assert read_status(str(tmp_path), now=1100)["state"] == "running"
    (tmp_path / "apt.log").write_text("\n".join(f"ligne {i}" for i in range(40)))
    live = read_status(str(tmp_path), now=1100)
    assert live["log"][-1] == "ligne 39" and len(live["log"]) == 25  # les dernières lignes seulement
    stale = read_status(str(tmp_path), now=1000 + STALE_RUNNING + 1)
    assert stale["state"] == "failed" and "ne répond plus" in stale["log"][-1]


def test_check_and_confirmed_upgrade_reach_the_host_service(tmp_path):
    c, audit = client(tmp_path)
    (tmp_path / "apt.json").write_text(json.dumps({"state": "done", "upgradable": [{"name": "htop"}]}))
    assert c.get("/api/apt").json()["available"] is True
    seen, t = fake_service(tmp_path)
    assert c.post("/api/apt/check").status_code == 200
    t.join()
    assert seen == ["check"]
    assert c.post("/api/apt/upgrade", json={}).status_code == 409  # confirmation obligatoire
    seen, t = fake_service(tmp_path)
    assert c.post("/api/apt/upgrade", json={"confirm": True}).status_code == 200
    t.join()
    assert seen == ["upgrade"]
    assert audit.entries == [("badyss", "apt-check", "système", "ok"), ("badyss", "apt-upgrade", "système", "ok", "1 paquet")]


@pytest.mark.parametrize("kw,status", [({"admin": False}, 403), ({"read_only": True}, 403), ({"ctl": False}, 503)])
def test_refusals(tmp_path, kw, status):
    c, audit = client(tmp_path, **kw)
    assert c.post("/api/apt/check").status_code == status
    assert not (tmp_path / "apt").exists()
    if kw.get("admin") is False:
        assert c.get("/api/apt").status_code == 403


def test_refused_while_one_is_running_and_when_the_service_is_missing(tmp_path):
    c, _ = client(tmp_path)
    (tmp_path / "apt.json").write_text(json.dumps({"state": "running", "started": time.time()}))
    assert c.post("/api/apt/check").status_code == 409
    (tmp_path / "apt.json").unlink()
    assert c.post("/api/apt/check").status_code == 503  # personne ne prend le fichier
    assert not (tmp_path / "apt").exists()
