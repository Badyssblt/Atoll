import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import system
from app.system import host_info, is_newer, latest_of, make_router


def test_latest_ignores_prereleases_and_other_tags():
    assert latest_of(["v1.2.0-rc1", "v1.0.0", "v1.10.0", "v1.9.3", "dev", "latest"]) == "1.10.0"  # 10 > 9 : comparaison numérique
    assert latest_of(["dev"]) is None and latest_of([]) is None


@pytest.mark.parametrize("latest,current,expected", [
    ("1.1.0", "1.0.0", True), ("1.0.0", "1.0.0", False), ("1.0.0", "1.1.0", False),
    ("1.1.0", "dev", None), (None, "1.0.0", None)])
def test_is_newer(latest, current, expected):
    assert is_newer(latest, current) is expected


def test_host_info(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/os-release").write_text('NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 24.04.1 LTS"\n')
    (tmp_path / "var/lib/update-notifier").mkdir(parents=True)
    (tmp_path / "var/lib/update-notifier/updates-available").write_text(
        "\n12 updates can be applied immediately.\n3 of these updates are standard security updates.\n")
    assert host_info(str(tmp_path)) == {"os": "Ubuntu 24.04.1 LTS", "os_updates": 12, "reboot_required": False}
    (tmp_path / "run").mkdir()
    (tmp_path / "run/reboot-required").write_text("*** System restart required ***")
    assert host_info(str(tmp_path))["reboot_required"] is True


def test_host_info_missing_files_and_no_mount(tmp_path):
    assert host_info(str(tmp_path)) == {"os": None, "os_updates": None, "reboot_required": False}
    assert host_info("") == {}


def client(fetch, host_root=""):
    app = FastAPI()
    app.include_router(make_router(host_root, fetch))
    return TestClient(app)


def test_endpoint_reports_update_and_caches_the_lookup(monkeypatch):
    monkeypatch.setattr(system, "VERSION", "1.0.0")
    calls = []

    async def fetch():
        calls.append(1)
        return ["v1.1.0", "v1.0.0"]

    c = client(fetch)
    for _ in range(2):
        assert c.get("/api/system").json() == {"version": "1.0.0", "latest": "1.1.0", "update_available": True, "power": False,
                                               "update_state": "idle", "update_target": None}
    assert len(calls) == 1  # GitHub n'est interrogé qu'une fois par période


def test_endpoint_survives_unreachable_github(monkeypatch):
    monkeypatch.setattr(system, "VERSION", "1.0.0")

    async def fetch():
        return []

    assert client(fetch).get("/api/system").json() == {"version": "1.0.0", "latest": None, "update_available": None, "power": False,
                                                       "update_state": "idle", "update_target": None}


# ---------- redémarrer / éteindre ----------

import threading  # noqa: E402
import time  # noqa: E402

from fastapi import HTTPException  # noqa: E402


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def power_client(tmp_path, read_only=False, admin=True, ctl=True):
    audit = FakeAudit()

    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "badyss"

    async def fetch():
        return []

    app = FastAPI()
    app.include_router(make_router("", fetch, ctl_dir=str(tmp_path) if ctl else "", guard=guard, audit=audit,
                                   read_only=read_only, wait=0.5))
    return TestClient(app), audit


def fake_host_service(box):
    """Joue le rôle d'atoll-power : lit « reboot » ou « poweroff », supprime le fichier."""
    seen = []

    def run():
        end = time.time() + 2
        while time.time() < end:
            f = box / "power"
            if f.exists():
                seen.append(f.read_text())
                f.unlink()
                return
            time.sleep(0.02)

    t = threading.Thread(target=run)
    t.start()
    return seen, t


@pytest.mark.parametrize("action", ["reboot", "poweroff"])
def test_power_hands_the_request_to_the_host_service(tmp_path, action):
    c, audit = power_client(tmp_path)
    assert c.get("/api/system").json()["power"] is True
    seen, t = fake_host_service(tmp_path)
    r = c.post("/api/system/power", json={"action": action, "confirm": True})
    t.join()
    assert r.status_code == 200 and seen == [action]
    assert audit.entries == [("badyss", "system-power", action, "ok", "redémarrage" if action == "reboot" else "arrêt")]


def test_power_needs_confirmation_and_a_known_action(tmp_path):
    c, audit = power_client(tmp_path)
    assert c.post("/api/system/power", json={"action": "reboot"}).status_code == 409
    assert c.post("/api/system/power", json={"action": "rm -rf /", "confirm": True}).status_code == 400
    assert not (tmp_path / "power").exists() and audit.entries == []


def test_power_refused_for_guests_and_read_only(tmp_path):
    c, _ = power_client(tmp_path, admin=False)
    assert c.post("/api/system/power", json={"action": "poweroff", "confirm": True}).status_code == 403
    c, audit = power_client(tmp_path, read_only=True)
    assert c.get("/api/system").json()["power"] is False
    assert c.post("/api/system/power", json={"action": "poweroff", "confirm": True}).status_code == 403
    assert not (tmp_path / "power").exists() and audit.entries[0][3] == "refused"


def test_power_unavailable_without_mailbox_or_host_service(tmp_path):
    c, _ = power_client(tmp_path, ctl=False)
    assert c.get("/api/system").json()["power"] is False
    assert c.post("/api/system/power", json={"action": "reboot", "confirm": True}).status_code == 503
    c, _ = power_client(tmp_path)  # boîte aux lettres présente mais aucun service ne lit le fichier
    assert c.post("/api/system/power", json={"action": "reboot", "confirm": True}).status_code == 503
    assert not (tmp_path / "power").exists()  # la demande non traitée est retirée : elle ne partira pas toute seule plus tard


# ---------- mettre à jour depuis l'interface ----------

import asyncio  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402

from app.system import UpdateWatch  # noqa: E402


def update_client(tmp_path, latest="1.1.0", current="1.0.0", read_only=False, admin=True, ctl=True, monkeypatch=None):
    monkeypatch.setattr(system, "VERSION", current)
    audit = FakeAudit()

    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "badyss"

    async def fetch():
        return [f"v{latest}"] if latest else []

    app = FastAPI()
    app.include_router(make_router("", fetch, ctl_dir=str(tmp_path) if ctl else "", guard=guard, audit=audit,
                                   read_only=read_only, wait=0.5))
    return TestClient(app), audit


def fake_update_service(box):
    """Joue le rôle d'atoll-update : lit le numéro de version et supprime le fichier."""
    seen = []

    def run():
        end = time.time() + 2
        while time.time() < end:
            f = box / "update"
            if f.exists():
                seen.append(f.read_text())
                f.unlink()
                return
            time.sleep(0.02)

    t = threading.Thread(target=run)
    t.start()
    return seen, t


def test_update_hands_the_latest_version_to_the_host_service(tmp_path, monkeypatch):
    c, audit = update_client(tmp_path, monkeypatch=monkeypatch)
    seen, t = fake_update_service(tmp_path)
    r = c.post("/api/system/update", json={"confirm": True})
    t.join()
    assert r.status_code == 200 and r.json() == {"accepted": "1.1.0"} and seen == ["1.1.0"]
    assert audit.entries == [("badyss", "system-update", "atoll", "ok", "1.0.0 → 1.1.0")]


def test_update_refusals_leave_no_trace(tmp_path, monkeypatch):
    c, audit = update_client(tmp_path, monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={}).status_code == 409  # sans confirmation
    c, _ = update_client(tmp_path, admin=False, monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 403  # invité
    c, _ = update_client(tmp_path, current="1.1.0", monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 400  # déjà à jour
    c, _ = update_client(tmp_path, current="dev", monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 400  # image « dev » : version inconnue
    c, _ = update_client(tmp_path, ctl=False, monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 503  # pas de boîte aux lettres
    assert not (tmp_path / "update").exists() and audit.entries == []


def test_update_read_only_is_audited_and_refused(tmp_path, monkeypatch):
    c, audit = update_client(tmp_path, read_only=True, monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 403
    assert audit.entries == [("badyss", "system-update", "atoll", "refused", "mode lecture seule")]


def test_update_refused_while_one_is_running(tmp_path, monkeypatch):
    (tmp_path / "update.status").write_text(json.dumps({"state": "running", "version": "1.1.0"}))
    c, _ = update_client(tmp_path, monkeypatch=monkeypatch)
    assert c.post("/api/system/update", json={"confirm": True}).status_code == 409
    assert c.get("/api/system").json()["update_state"] == "running"


def test_update_fails_cleanly_when_the_host_service_is_missing(tmp_path, monkeypatch):
    c, _ = update_client(tmp_path, monkeypatch=monkeypatch)
    r = c.post("/api/system/update", json={"confirm": True})
    assert r.status_code == 503 and "atoll-update" in r.json()["detail"]
    assert not (tmp_path / "update").exists()


@pytest.mark.parametrize("content,state,target", [
    (json.dumps({"state": "done", "version": "1.1.0"}), "done", "1.1.0"),
    (json.dumps({"state": "failed", "version": "1.1.0"}), "failed", "1.1.0"),
    (json.dumps({"state": "whatever"}), "idle", None), ("pas du json", "idle", None)])
def test_progress_reads_the_host_status_file(tmp_path, content, state, target):
    (tmp_path / "update.status").write_text(content)
    assert UpdateWatch(ctl_dir=str(tmp_path)).progress() == {"state": state, "target": target}


def test_progress_forgets_an_old_status(tmp_path):
    f = tmp_path / "update.status"
    f.write_text(json.dumps({"state": "done", "version": "1.1.0"}))
    old = time.time() - 3600
    os.utime(f, (old, old))
    assert UpdateWatch(ctl_dir=str(tmp_path)).progress()["state"] == "idle"
    assert UpdateWatch().progress()["state"] == "idle"  # pas de boîte aux lettres


def test_watch_publishes_only_changes_and_keeps_last_known_latest(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "VERSION", "1.0.0")
    answers = [["v1.0.0"], ["v1.1.0"], [], []]

    async def fetch():
        return answers.pop(0)

    async def scenario():
        w = UpdateWatch(fetch, ctl_dir=str(tmp_path), check_every=0)
        await w.tick()  # premier relevé : déjà à jour
        gen = w.stream()
        first = json.loads((await gen.__anext__())[6:])
        assert first["update_available"] is False
        nxt = asyncio.create_task(gen.__anext__())
        await asyncio.sleep(0)
        await w.tick()  # 1.1.0 apparaît
        assert json.loads((await nxt)[6:])["update_available"] is True
        await w.tick()  # GitHub injoignable : l'information connue reste
        assert w.view()["latest"] == "1.1.0"
        (tmp_path / "update.status").write_text(json.dumps({"state": "running", "version": "1.1.0"}))
        nxt = asyncio.create_task(gen.__anext__())
        await asyncio.sleep(0)
        await w.tick()
        assert json.loads((await nxt)[6:])["update_state"] == "running"
        await gen.aclose()

    asyncio.run(scenario())
