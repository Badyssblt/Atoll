"""Copie hors site (restic) : service de l'hôte (secrets, état, rétention), routeur de la boîte aux lettres, alerte."""
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.alerts import Alerts
from app.offsite import STALE_HOURS, make_router, problem

spec = importlib.util.spec_from_file_location("atoll_offsite", Path(__file__).parents[2] / "scripts" / "atoll-offsite.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

SUMMARY = json.dumps({"message_type": "summary", "snapshot_id": "abcdef1234567890", "total_files_processed": 12, "data_added": 2048, "total_bytes_processed": 9000})


def conf_file(tmp_path, **over):
    c = {"repo": "sftp:alice:secret@hote:/sauv", "password": "mdp", "paths": [str(tmp_path)], "env": {"AWS_ACCESS_KEY_ID": "k", "bad name": "x"}, **over}
    p = tmp_path / "offsite.json"
    p.write_text(json.dumps(c))
    return str(p)


@pytest.fixture
def host(tmp_path, monkeypatch):
    box, state = tmp_path / "box", tmp_path / "state"
    box.mkdir()
    for k, v in (("BOX", box), ("STATE_DIR", state), ("CONF", conf_file(tmp_path))):
        monkeypatch.setattr(script, k, str(v))
    monkeypatch.setattr(script.shutil, "which", lambda name: "/usr/bin/restic")
    return box, state


def fake_restic(monkeypatch, backup_rc=0, init_ok=True, repo_exists=True, forget_rc=0):
    calls = []

    def run(conf, *args, timeout=0):
        calls.append(args)
        out, rc = "", 0
        if args[0] == "cat":
            rc = 0 if repo_exists else 1
        elif args[0] == "init":
            rc = 0 if init_ok else 1
        elif args[0] == "backup":
            out, rc = SUMMARY, backup_rc
        elif args[0] == "forget":
            rc = forget_rc
        return subprocess.CompletedProcess(["restic", *args], rc, out, "boum" if rc else "")
    monkeypatch.setattr(script, "restic", run)
    return calls


def test_credentials_never_appear_in_the_published_state():
    assert script.hide_credentials("sftp:alice:secret@hote:22/sauv") == "sftp:alice@hote:22/sauv"
    assert script.hide_credentials("s3:s3.amazonaws.com/seau") == "s3:s3.amazonaws.com/seau"
    assert "secret" not in script.hide_credentials("rest:https://alice:secret@hote/depot")


def test_conf_is_validated_and_env_names_filtered(tmp_path):
    c = script.load_conf(conf_file(tmp_path))
    assert c["env"] == {"AWS_ACCESS_KEY_ID": "k"} and c["keep"] == {"daily": 7, "weekly": 4, "monthly": 6}
    assert script.load_conf(conf_file(tmp_path, password="")) is None and script.load_conf(str(tmp_path / "absent")) is None
    assert script.load_conf(conf_file(tmp_path, paths=["relatif", str(tmp_path)]))["paths"] == [str(tmp_path)]
    env = script.restic_env(c)
    assert env["RESTIC_PASSWORD"] == "mdp" and env["RESTIC_REPOSITORY"].startswith("sftp:")


def test_successful_run_prunes_after_backup_and_publishes_without_secrets(host, monkeypatch, tmp_path):
    box, state = host
    calls = fake_restic(monkeypatch)
    st = script.run_once(script.load_conf())
    assert [c[0] for c in calls] == ["cat", "backup", "forget"]                      # forget seulement après la copie
    assert st["ok"] and st["snapshot"] == "abcdef12" and st["files"] == 12 and st["added"] == 2048
    published = (box / "offsite.json").read_text()
    assert "mdp" not in published and "secret" not in published and json.loads(published)["last_success"] == st["at"]


def test_first_run_initialises_the_repository_and_failures_keep_last_success(host, monkeypatch):
    calls = fake_restic(monkeypatch, repo_exists=False)
    ok = script.run_once(script.load_conf(), now=1000)
    assert [c[0] for c in calls][:2] == ["cat", "init"] and ok["ok"]
    fake_restic(monkeypatch, backup_rc=1)
    bad = script.run_once(script.load_conf())
    assert bad["ok"] is False and "a échoué" in bad["message"] and bad["last_success"] == ok["last_success"]   # le dernier succès n'est pas effacé
    calls = fake_restic(monkeypatch, backup_rc=1)
    script.run_once(script.load_conf())
    assert "forget" not in [c[0] for c in calls]                                     # jamais de nettoyage après une copie ratée


def test_unreadable_files_still_count_and_missing_folder_or_restic_is_reported(host, monkeypatch, tmp_path):
    fake_restic(monkeypatch, backup_rc=3)
    st = script.run_once(script.load_conf())
    assert st["ok"] and "illisibles" in st["message"]
    assert script.run_once(script.load_conf() | {"paths": ["/dossier/absent"]})["message"].startswith("Dossier introuvable")
    monkeypatch.setattr(script.shutil, "which", lambda name: None)
    assert "restic n'est pas installé" in script.run_once(script.load_conf())["message"]


def test_mailbox_only_understands_run_and_not_configured_publishes_state(host, monkeypatch):
    box, _ = host
    calls = fake_restic(monkeypatch)
    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(flock=lambda *a: None, LOCK_EX=2, LOCK_NB=4))   # absent sous Windows
    monkeypatch.setattr(script.sys, "argv", ["atoll-offsite.py"])
    (box / "offsite").write_text("run; rm -rf /")                                      # ordre inconnu : rien n'est lancé
    script.main()
    assert calls == [] and not (box / "offsite").exists()
    (box / "offsite").write_text("run")
    script.main()
    assert [c[0] for c in calls][:2] == ["cat", "backup"]
    monkeypatch.setattr(script, "CONF", str(box / "absent.json"))
    script.run_once(None)
    assert json.loads((box / "offsite.json").read_text())["configured"] is False


def test_problem_text_for_alerts():
    now = 10_000_000
    ok = {"configured": True, "ok": True, "last_success": now - 3600}
    assert problem(ok, now) is None and problem(None, now) is None and problem({"configured": False}, now) is None
    assert problem({**ok, "running": True, "ok": False}, now) is None
    assert "échouée : disque plein" in problem({**ok, "ok": False, "message": "disque plein"}, now)
    assert "depuis plus d'un jour et demi" in problem({**ok, "last_success": now - (STALE_HOURS + 1) * 3600}, now)
    assert "pour l'instant" in problem({"configured": True}, now)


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
    audit, app = FakeAudit(), FastAPI()
    app.include_router(make_router(str(ctl), guard, audit, read_only, wait=2))
    return TestClient(app), audit


def taker(ctl: Path):
    def loop():
        end = time.time() + 3
        while time.time() < end:
            if (ctl / "offsite").exists():
                (ctl / "offsite").unlink()
                return
            time.sleep(0.05)
    threading.Thread(target=loop, daemon=True).start()


def test_router_runs_only_when_configured_idle_and_allowed(tmp_path):
    c, audit = make(tmp_path)
    assert c.post("/api/offsite/run").status_code == 409                                # pas configurée
    state = {"configured": True, "ok": True, "last_success": int(time.time())}
    (tmp_path / "offsite.json").write_text(json.dumps({**state, "running": True}))
    assert c.post("/api/offsite/run").status_code == 409                                # déjà en cours
    (tmp_path / "offsite.json").write_text(json.dumps(state))
    taker(tmp_path)
    assert c.post("/api/offsite/run").json() == {"started": True}
    assert audit.entries[-1][:2] == ("admin", "offsite-run")
    v = c.get("/api/offsite").json()
    assert v["available"] and v["state"]["configured"] and v["problem"] is None


def test_router_guest_read_only_and_missing_service(tmp_path):
    assert make(tmp_path, admin=False)[0].get("/api/offsite").status_code == 403
    assert make(tmp_path, admin=False)[0].post("/api/offsite/run").status_code == 403
    c, audit = make(tmp_path, read_only=True)
    assert c.post("/api/offsite/run").status_code == 403 and audit.entries[-1][3] == "refused"
    assert make(tmp_path / "absent")[0].post("/api/offsite/run").status_code == 503


def test_config_from_atoll_is_tested_then_saved_and_secret_kept_when_blank(host, monkeypatch, tmp_path):
    box, _ = host
    calls = fake_restic(monkeypatch)
    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(flock=lambda *a: None, LOCK_EX=2, LOCK_NB=4))
    monkeypatch.setattr(script.sys, "argv", ["atoll-offsite.py"])
    new = {"repo": "/mnt/disque", "password": "", "env": {}, "paths": [str(tmp_path)]}
    (box / "offsite-config").write_text(json.dumps(new))
    script.main()
    saved = json.loads(Path(script.CONF).read_text())
    assert saved["repo"] == "/mnt/disque" and saved["password"] == "mdp" and saved["env"] == {"AWS_ACCESS_KEY_ID": "k"}
    assert not (box / "offsite-config").exists() and json.loads((box / "offsite-config.json").read_text())["ok"] is True
    assert [c[0] for c in calls] == ["cat", "cat", "backup", "forget"]               # test du dépôt, puis la première copie


def test_config_refused_keeps_the_previous_one_and_never_leaks_the_password(host, monkeypatch, tmp_path):
    box, _ = host
    before = Path(script.CONF).read_text()
    fake_restic(monkeypatch, repo_exists=False, init_ok=False)
    for bad in ({"repo": "/x", "password": "p", "paths": [str(tmp_path)]}, {"repo": "/x", "password": "p", "paths": [str(tmp_path / "absent")]},
                {"repo": "", "paths": []}, ["pas", "un", "objet"]):
        (box / "offsite-config").write_text(json.dumps(bad))
        script.main()
        answer = json.loads((box / "offsite-config.json").read_text())
        assert answer["ok"] is False and answer["message"]
    assert Path(script.CONF).read_text() == before
    assert "motdepasse" not in script.hide_credentials("sftp:alice:motdepasse@hote:/d")


def test_router_config_sends_a_private_file_and_reports_the_host_answer(tmp_path):
    c, audit = make(tmp_path)
    body = {"repo": "/mnt/d", "password": "mdp", "paths": ["/srv/data"], "env": {"B2_ACCOUNT_ID": "x"}}
    seen = {}

    def host_loop(ok, message=""):
        def loop():
            end = time.time() + 3
            while time.time() < end:
                f = tmp_path / "offsite-config"
                if f.exists():
                    seen["mode"] = f.stat().st_mode & 0o777
                    seen["body"] = json.loads(f.read_text())
                    f.unlink()
                    (tmp_path / "offsite-config.json").write_text(json.dumps({"at": int(time.time()) + 1, "ok": ok, "message": message}))
                    return
                time.sleep(0.05)
        threading.Thread(target=loop, daemon=True).start()

    host_loop(True)
    assert c.post("/api/offsite/config", json=body).json() == {"ok": True}
    assert seen["body"]["password"] == "mdp" and (seen["mode"] == 0o600 or sys.platform == "win32")
    assert audit.entries[-1][1] == "offsite-config" and "mdp" not in str(audit.entries)
    host_loop(False, "Dépôt injoignable")
    r = c.post("/api/offsite/config", json=body)
    assert r.status_code == 400 and "injoignable" in r.json()["detail"]
    assert c.post("/api/offsite/config", json={**body, "paths": ["relatif"]}).status_code == 400
    assert c.post("/api/offsite/config", json={**body, "env": {"mauvais nom": "x"}}).status_code == 400
    assert make(tmp_path, admin=False)[0].post("/api/offsite/config", json=body).status_code == 403
    assert make(tmp_path, read_only=True)[0].post("/api/offsite/config", json=body).status_code == 403


def test_alerts_report_offsite_problem_once():
    sent = []

    async def send(text):
        sent.append(text)
        return True
    state = {"text": "Copie hors site échouée : x"}
    a = Alerts("u", 90, SimpleNamespace(snapshot={}), SimpleNamespace(snapshot={}), SimpleNamespace(failed_runs=lambda s: []), send=send,
               offsite=lambda: state["text"])
    import asyncio
    asyncio.run(a.tick())
    asyncio.run(a.tick())
    assert sent == ["Copie hors site échouée : x"]
