"""Sauvegardes planifiées."""
import time
import zipfile
from datetime import datetime

import pytest
from fastapi import HTTPException

from app.backup import is_due, latest_slot, next_slot, slug, valid_schedule

from .test_auth_files import admin, guest, host, make  # noqa: F401


@pytest.fixture
def adm(host, tmp_path):
    (host / "mnt/jeu/sauvegardes").mkdir()
    with make(host, trash_dir=str(tmp_path / "t")) as c:
        assert c.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200
        yield c


@pytest.fixture
def gst(host, tmp_path):
    with make(host, trash_dir=str(tmp_path / "tg")) as c:
        yield c


DEST = "mnt/jeu/sauvegardes"


def job_body(**kw):
    return {"name": "Mes projets", "sources": ["home/badyss/projets"], "dest": DEST, "schedule": {"type": "manual"}, "keep": 7, **kw}


def run_and_wait(c, jid, timeout=10):
    r = c.post(f"/api/backups/{jid}/run")
    assert r.status_code == 202, r.text
    end = time.time() + timeout
    while time.time() < end:
        runs = c.get(f"/api/backups/{jid}/runs").json()["runs"]
        if runs and runs[0]["status"] != "running":
            return runs[0]
        time.sleep(0.05)
    raise AssertionError("la sauvegarde ne se termine pas")


def names(host):
    return sorted(p.name for p in (host / DEST).iterdir())


# ---------- planning ----------
def test_slug_and_schedule_validation():
    assert slug("Mes Projets é!") == "mes-projets-e" and slug("???") == "sauvegarde"
    assert valid_schedule({"type": "manual"}) == {"type": "manual"}
    assert valid_schedule({"type": "daily", "time": "03:30"})["time"] == "03:30"
    for bad in ({"type": "daily", "time": "25:00"}, {"type": "weekly", "time": "03:00"}, {"type": "weekly", "time": "03:00", "weekday": 9},
                {"type": "hourly"}, {"type": "daily"}):
        with pytest.raises(HTTPException):
            valid_schedule(bad)


def test_slots_and_due():
    daily = {"type": "daily", "time": "03:00"}
    now = datetime(2026, 12, 3, 10, 0)  # jeudi
    assert latest_slot(daily, now) == datetime(2026, 12, 3, 3, 0)
    assert latest_slot(daily, datetime(2026, 12, 3, 2, 0)) == datetime(2026, 12, 2, 3, 0)
    assert next_slot(daily, now) == datetime(2026, 12, 4, 3, 0)
    weekly = {"type": "weekly", "time": "04:00", "weekday": 6}  # dimanche
    assert latest_slot(weekly, now) == datetime(2026, 11, 29, 4, 0)
    assert next_slot(weekly, now) == datetime(2026, 12, 6, 4, 0)
    assert latest_slot({"type": "manual"}, now) is None
    # due : l'horaire de 3 h est passé et la dernière exécution date d'hier → oui ; déjà fait à 3 h 05 → non ; manuel → jamais
    assert is_due(daily, datetime(2026, 12, 2, 12, 0).timestamp(), now)
    assert not is_due(daily, datetime(2026, 12, 3, 3, 5).timestamp(), now)
    assert not is_due({"type": "manual"}, 0, now)
    # un horaire manqué pendant que le serveur était éteint est rattrapé
    assert is_due(daily, datetime(2026, 11, 20, 3, 0).timestamp(), now)


# ---------- exécution ----------
def test_run_creates_archive_without_secrets(adm, host):
    (host / "home/badyss/projets/.env").write_text("S=1")
    (host / "home/badyss/projets/sous").mkdir()
    (host / "home/badyss/projets/sous/b.txt").write_text("b")
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    run = run_and_wait(adm, jid)
    assert run["status"] == "ok" and run["files"] == 2 and run["size"] > 0
    assert run["file"].startswith("mes-projets-") and run["file"].endswith(".zip")
    with zipfile.ZipFile(host / DEST / run["file"]) as z:
        assert sorted(z.namelist()) == ["projets/", "projets/a.txt", "projets/sous/b.txt"]
    assert not any(n.startswith(".zip-") for n in names(host))  # pas de fichier temporaire oublié
    assert adm.get("/api/backups").json()["jobs"][0]["last"]["status"] == "ok"


def test_unchanged_run_is_skipped_then_changed_run_archives(adm, host):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    assert run_and_wait(adm, jid)["status"] == "ok"
    second = run_and_wait(adm, jid)
    assert second["status"] == "skipped" and second["file"] is None and len(names(host)) == 1
    time.sleep(1.1)  # les noms d'archive portent la seconde
    (host / "home/badyss/projets/nouveau.txt").write_text("n")
    third = run_and_wait(adm, jid)
    assert third["status"] == "ok" and len(names(host)) == 2


def test_retention_keeps_last_n(adm, host):
    jid = adm.post("/api/backups", json=job_body(keep=2)).json()["id"]
    for i in range(3):
        (host / f"home/badyss/projets/f{i}.txt").write_text(str(i))
        assert run_and_wait(adm, jid)["status"] == "ok"
        time.sleep(1.1)
    assert len(names(host)) == 2
    ok = [r for r in adm.get(f"/api/backups/{jid}/runs").json()["runs"] if r["status"] == "ok"]
    assert len(ok) == 2 and sorted(r["file"] for r in ok) == names(host)


def test_destination_inside_source_is_not_archived(adm, host):
    jid = adm.post("/api/backups", json=job_body(sources=["mnt/jeu"], dest=DEST)).json()["id"]
    assert run_and_wait(adm, jid)["status"] == "ok"
    time.sleep(1.1)
    (host / "mnt/jeu/film2.mkv").write_bytes(b"y")
    assert run_and_wait(adm, jid)["status"] == "ok"
    for f in names(host):
        with zipfile.ZipFile(host / DEST / f) as z:
            assert not any("sauvegardes" in n for n in z.namelist()), z.namelist()  # pas d'archive dans l'archive


def test_failed_run_when_source_disappears(adm, host):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    import shutil
    shutil.rmtree(host / "home/badyss/projets")
    run = run_and_wait(adm, jid)
    assert run["status"] == "failed" and "source" in run["error"].lower()
    assert names(host) == []
    failed = adm.app.state.backups.failed_runs(0)
    assert [n for n, _ in failed] == ["Mes projets"] and "source" in failed[0][1].lower()
    assert adm.app.state.backups.failed_runs(time.time() + 60) == []  # seulement les échecs récents


def test_concurrent_run_refused(adm):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    adm.app.state.backups._running.add(jid)  # simule une exécution en cours
    assert adm.post(f"/api/backups/{jid}/run").status_code == 409
    assert adm.delete(f"/api/backups/{jid}?confirm=true").status_code == 409


def test_scheduler_tick_runs_due_jobs_only(adm, host):
    b = adm.app.state.backups
    due = adm.post("/api/backups", json=job_body(name="Quotidienne", schedule={"type": "daily", "time": "03:00"})).json()["id"]
    manual = adm.post("/api/backups", json=job_body(name="Manuelle")).json()["id"]
    off = adm.post("/api/backups", json=job_body(name="Eteinte", schedule={"type": "daily", "time": "03:00"}, enabled=False)).json()["id"]
    tomorrow = datetime.fromtimestamp(time.time() + 36 * 3600)  # un horaire de 3 h est passé depuis la création
    started = adm.portal.call(b.tick, tomorrow)
    assert started == [due]
    end = time.time() + 10
    while time.time() < end and adm.get(f"/api/backups/{due}/runs").json()["runs"][0]["status"] == "running":
        time.sleep(0.05)
    assert adm.get(f"/api/backups/{due}/runs").json()["runs"][0]["trigger"] == "planifié"
    assert adm.get(f"/api/backups/{manual}/runs").json()["runs"] == [] and adm.get(f"/api/backups/{off}/runs").json()["runs"] == []
    assert adm.portal.call(b.tick, datetime.now()) == []  # exécutée à l'instant : plus due avant le prochain horaire


# ---------- restauration, suppression ----------
def test_restore_into_new_folder_never_overwrites(adm, host):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    run = run_and_wait(adm, jid)
    (host / "home/badyss/projets/a.txt").write_text("modifié")
    r = adm.post(f"/api/backups/runs/{run['id']}/restore", json={"dest": "home/badyss"})
    assert r.status_code == 201 and r.json()["path"].startswith("home/badyss/restauration-mes-projets-")
    out = host / r.json()["path"]
    assert (out / "projets/a.txt").read_text() == "a"                      # contenu d'origine
    assert (host / "home/badyss/projets/a.txt").read_text() == "modifié"   # l'original n'a pas bougé
    again = adm.post(f"/api/backups/runs/{run['id']}/restore", json={"dest": "home/badyss"}).json()["path"]
    assert again != r.json()["path"]
    assert adm.post(f"/api/backups/runs/{run['id']}/restore", json={"dest": "etc"}).status_code == 403
    assert adm.post(f"/api/backups/runs/{run['id']}/restore", json={"dest": "home/badyss/absent"}).status_code == 404


def test_delete_run_and_job_need_confirmation(adm, host):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    run = run_and_wait(adm, jid)
    assert adm.delete(f"/api/backups/runs/{run['id']}").status_code == 409 and len(names(host)) == 1
    assert adm.delete(f"/api/backups/runs/{run['id']}?confirm=true").status_code == 200 and names(host) == []
    run = run_and_wait(adm, jid)
    assert adm.delete(f"/api/backups/{jid}").status_code == 409
    assert adm.delete(f"/api/backups/{jid}?confirm=true").status_code == 200
    assert adm.get("/api/backups").json()["jobs"] == [] and len(names(host)) == 1  # les archives restent


# ---------- validation et droits ----------
def test_job_validation(adm):
    bad = lambda **kw: adm.post("/api/backups", json=job_body(**kw)).status_code  # noqa: E731
    assert bad(name="  ") == 400
    assert bad(sources=[]) == 400
    assert bad(sources=["home/badyss/projets", "home/badyss/projets"]) == 400
    assert bad(sources=["home/badyss/absent"]) == 404
    assert bad(sources=["home/badyss/.ssh"]) == 403          # secret
    assert bad(dest="etc") == 403                             # zone protégée
    assert bad(dest="home/badyss/absent") == 404
    assert bad(dest="home/badyss/projets") == 400             # la destination est une source
    assert bad(keep=0) == 400 and bad(keep=999) == 400
    assert bad(schedule={"type": "daily", "time": "99:99"}) == 400


def test_update_job(adm):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    r = adm.put(f"/api/backups/{jid}", json=job_body(name="Renommée", keep=3, schedule={"type": "weekly", "time": "04:00", "weekday": 2}))
    assert r.status_code == 200 and r.json()["name"] == "Renommée" and r.json()["schedule"]["weekday"] == 2
    snap = adm.get("/api/backups").json()["jobs"][0]
    assert snap["keep"] == 3 and snap["next_run"] is not None
    assert adm.put("/api/backups/inconnu", json=job_body()).status_code == 404


def test_guest_has_no_access(gst, host):
    assert gst.get("/api/backups").status_code == 403
    assert gst.post("/api/backups", json=job_body()).status_code == 403
    assert gst.post("/api/backups/x/run").status_code == 403


def test_backups_are_audited(adm):
    jid = adm.post("/api/backups", json=job_body()).json()["id"]
    run_and_wait(adm, jid)
    time.sleep(0.2)
    actions = [e["action"] for e in adm.get("/api/audit").json()["entries"]]
    assert "backup-create" in actions and "backup" in actions
