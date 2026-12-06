"""Assistant de première connexion (code d'installation) et réglages modifiables depuis l'interface."""
import os

import pytest
from fastapi.testclient import TestClient

from app.auth import Auth, new_setup_code
from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app

from .conftest import BASE
from .test_auth_files import host, make  # noqa: F401 — fixtures


def fresh(host, db=":memory:", **kw):
    """Application sans mot de passe en configuration : en attente d'installation."""
    s = Settings(docker_url=BASE, static_dir="/x", db_path=db, files_root=str(host / "srv/partage"), setup_code="ABCD-EFGH-JKLM",
                 files_host_root=str(host), files_host_write=True, files_share_path="/srv/partage", **kw)
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False))


@pytest.fixture
def new(host):
    with fresh(host) as c:
        yield c


SETUP = {"code": "ABCD-EFGH-JKLM", "username": "badyss", "password": "un-long-mot-de-passe"}


def test_code_format():
    c = new_setup_code()
    assert len(c) == 14 and c.count("-") == 2 and not set(c.replace("-", "")) & set("O0I1")


def test_me_reports_pending_setup(new):
    me = new.get("/api/auth/me").json()
    assert me["setup"] is True and me["enabled"] is False and me["role"] == "guest"


def test_setup_creates_admin_and_logs_in(new):
    r = new.post("/api/auth/setup", json=SETUP)
    assert r.status_code == 200 and r.json() == {"user": "badyss", "role": "admin"}
    me = new.get("/api/auth/me").json()
    assert me == {"enabled": True, "setup": False, "user": "badyss", "role": "admin", "oidc": False}
    assert new.get("/api/files").json()["scope"] == "host"  # session administrateur : disque de l'hôte
    assert new.post("/api/auth/setup", json=SETUP).status_code == 404  # une seule fois


def test_setup_then_guest_is_read_only(new, host):
    assert new.get("/api/files").json()["writable"] is True  # avant : comportement d'origine
    new.post("/api/auth/setup", json=SETUP)
    new.post("/api/auth/logout")
    assert new.get("/api/files").json()["writable"] is False
    assert new.post("/api/auth/login", json={"username": "badyss", "password": SETUP["password"]}).status_code == 200


def test_setup_refuses_wrong_code_and_locks_out(new):
    for _ in range(5):
        assert new.post("/api/auth/setup", json={**SETUP, "code": "AAAA-AAAA-AAAA"}).status_code == 403
    assert new.post("/api/auth/setup", json=SETUP).status_code == 429  # même le bon code est refusé après 5 échecs
    assert new.get("/api/auth/me").json()["setup"] is True


def test_setup_code_is_case_and_space_tolerant(new):
    assert new.post("/api/auth/setup", json={**SETUP, "code": " abcd-efgh-jklm "}).status_code == 200


@pytest.mark.parametrize("user,pw,msg", [("Bad Name!", "un-long-mot-de-passe", "Identifiant"), ("", "un-long-mot-de-passe", "Identifiant"),
                                          ("ok", "court", "trop court")])
def test_setup_validates_account(new, user, pw, msg):
    r = new.post("/api/auth/setup", json={**SETUP, "username": user, "password": pw})
    assert r.status_code == 400 and msg in r.json()["detail"]
    assert new.get("/api/auth/me").json()["setup"] is True  # rien n'a été créé


def test_setup_is_audited(new):
    new.post("/api/auth/setup", json={**SETUP, "code": "AAAA-AAAA-AAAA"})
    new.post("/api/auth/setup", json=SETUP)
    rows = new.get("/api/audit").json()["entries"]
    assert [("setup", "refused"), ("setup", "ok")] == [(e["action"], e["outcome"]) for e in reversed(rows) if e["action"] == "setup"]


def test_no_setup_when_password_in_environment(host):
    with make(host) as c:  # ADMIN_PASSWORD défini
        assert c.get("/api/auth/me").json()["setup"] is False
        assert c.post("/api/auth/setup", json=SETUP).status_code == 404


def test_account_survives_restart(host, tmp_path):
    db = str(tmp_path / "a.db")
    with fresh(host, db) as c:
        c.post("/api/auth/setup", json=SETUP)
    with fresh(host, db) as c:  # redémarrage : plus de code, la connexion fonctionne
        assert c.get("/api/auth/me").json()["setup"] is False
        assert c.post("/api/auth/login", json={"username": "badyss", "password": SETUP["password"]}).status_code == 200


def test_random_code_when_none_given(tmp_path):
    a = Auth(":memory:")
    assert a.setup_pending and len(a.setup_code) == 14


# ---------- mot de passe ----------

def test_change_password(new):
    new.post("/api/auth/setup", json=SETUP)
    assert new.post("/api/auth/password", json={"old": "faux", "new": "un-autre-mot-de-passe"}).status_code == 403
    assert new.post("/api/auth/password", json={"old": SETUP["password"], "new": "court"}).status_code == 400
    assert new.post("/api/auth/password", json={"old": SETUP["password"], "new": "un-autre-mot-de-passe"}).status_code == 200
    assert new.get("/api/auth/me").json()["role"] == "admin"  # cet appareil reste connecté
    new.post("/api/auth/logout")
    assert new.post("/api/auth/login", json={"username": "badyss", "password": SETUP["password"]}).status_code == 401
    assert new.post("/api/auth/login", json={"username": "badyss", "password": "un-autre-mot-de-passe"}).status_code == 200


def test_change_password_refused_when_managed_by_environment(host):
    with make(host) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        r = c.post("/api/auth/password", json={"old": "pw", "new": "un-autre-mot-de-passe"})
        assert r.status_code == 400 and "ADMIN_PASSWORD" in r.json()["detail"]


def test_change_password_requires_admin(host):
    with make(host) as c:
        assert c.post("/api/auth/password", json={"old": "pw", "new": "un-autre-mot-de-passe"}).status_code == 403


# ---------- réglages ----------

def test_settings_require_admin(host):
    with make(host) as c:
        assert c.get("/api/settings").status_code == 403
        assert c.put("/api/settings", json={"values": {"trash_days": 5}}).status_code == 403


def test_settings_read_and_write(host, monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    with make(host, hook_token="tok123") as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        j = c.get("/api/settings").json()
        assert j["values"]["trash_days"] == 30 and j["values"]["host_write"] is True
        assert j["info"]["install_dir"] == "/opt/atoll"  # valeur par défaut
        assert j["info"]["hook"] == {"configured": True, "token": "tok123"} and j["info"]["env_password"] is True
        r = c.put("/api/settings", json={"values": {"trash_days": 7, "timezone": "Europe/Paris", "host_write": False}})
        assert r.status_code == 200 and r.json()["values"] == {"trash_days": 7, "timezone": "Europe/Paris", "host_write": False}
        assert c.app.state.trash.days == 7
        assert c.post("/api/files/mkdir", json={"path": "home/badyss", "name": "x"}).status_code == 403  # écriture coupée tout de suite
        c.put("/api/settings", json={"values": {"host_write": True}})
        assert c.post("/api/files/mkdir", json={"path": "home/badyss", "name": "x"}).status_code == 201


@pytest.mark.parametrize("values", [{"trash_days": 0}, {"trash_days": 400}, {"trash_days": "30"}, {"trash_days": True},
                                    {"timezone": "Mars/Olympus"}, {"host_write": "oui"}, {"inconnu": 1}])
def test_settings_validation(host, values):
    with make(host) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert c.put("/api/settings", json={"values": values}).status_code == 400


def test_settings_persist_across_restart(host, tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    db = str(tmp_path / "p.db")
    with fresh(host, db) as c:
        c.post("/api/auth/setup", json=SETUP)
        c.put("/api/settings", json={"values": {"trash_days": 12}})
    with fresh(host, db) as c:
        c.post("/api/auth/login", json={"username": "badyss", "password": SETUP["password"]})
        assert c.get("/api/settings").json()["values"]["trash_days"] == 12


def test_hook_token_hidden_without_login(host):
    with fresh(host, hook_token="secret-token") as c:  # connexion pas encore créée : jamais de jeton
        j = c.get("/api/settings").json()
        assert j["info"]["hook"]["token"] is None


def test_settings_are_audited(host):
    with make(host) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        c.put("/api/settings", json={"values": {"trash_days": 9}})
        e = [x for x in c.get("/api/audit").json()["entries"] if x["action"] == "settings"]
        assert e and e[0]["detail"] == "trash_days=9"


def test_read_only_mode_blocks_settings(host):
    with make(host, read_only=True) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert c.put("/api/settings", json={"values": {"trash_days": 9}}).status_code == 403
