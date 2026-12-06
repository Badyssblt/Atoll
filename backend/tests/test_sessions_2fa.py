"""Sessions actives et double authentification (TOTP)."""
import time

import pytest
from fastapi.testclient import TestClient

from app.auth import Auth, totp_check, totp_code
from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app

from .conftest import BASE

SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def test_totp_rfc6238_vector():
    # Vecteur de test du RFC 6238 (SHA-1, secret « 12345678901234567890 », t = 59 s → 94287082 : six derniers chiffres 287082)
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp_code(secret, 59 // 30) == "287082"


def test_totp_window_and_replay():
    now = 1_000_000.0
    code = totp_code(SECRET, int(now // 30))
    step = totp_check(SECRET, code, now)
    assert step == int(now // 30)
    assert totp_check(SECRET, code, now, after=step) is None            # même code : refusé
    assert totp_check(SECRET, code, now + 60) is None                   # trop ancien
    assert totp_check(SECRET, totp_code(SECRET, int(now // 30) - 1), now) is not None  # ±30 s
    assert totp_check(SECRET, "12 34", now) is None


@pytest.fixture
def auth():
    return Auth(":memory:", "admin", "motdepasse-long")


def test_login_needs_code_once_enabled(auth):
    auth.totp_enable("admin", "motdepasse-long", SECRET, totp_code(SECRET, int(time.time() // 30)))
    with pytest.raises(PermissionError, match="code_required"):
        auth.login("admin", "motdepasse-long", "k")
    assert auth.login("admin", "faux", "k") is None
    assert auth.login("admin", "motdepasse-long", "k", "000000") is None
    # le code utilisé à l'activation ne sert pas une deuxième fois
    assert auth.login("admin", "motdepasse-long", "k2", totp_code(SECRET, int(time.time() // 30))) is None
    nxt = totp_code(SECRET, int(time.time() // 30) + 1)
    assert auth.login("admin", "motdepasse-long", "k3", nxt)


def test_enable_checks_password_and_code(auth):
    ok = totp_code(SECRET, int(time.time() // 30))
    with pytest.raises(PermissionError):
        auth.totp_enable("admin", "faux", SECRET, ok)
    with pytest.raises(ValueError):
        auth.totp_enable("admin", "motdepasse-long", SECRET, "000000")
    with pytest.raises(ValueError):
        auth.totp_enable("admin", "motdepasse-long", "court", ok)
    assert not auth.has_totp("admin")


def test_sessions_list_and_revoke(auth):
    a = auth.login("admin", "motdepasse-long", "k", ip="1.2.3.4", ua="Firefox")
    b = auth.login("admin", "motdepasse-long", "k", ip="5.6.7.8", ua="Safari")
    s = auth.sessions("admin", a)
    assert len(s) == 2 and [x["current"] for x in s].count(True) == 1
    other = next(x for x in s if not x["current"])
    assert other["ip"] in ("1.2.3.4", "5.6.7.8")
    assert not auth.revoke("admin", "nope") and not auth.revoke("autre", other["id"])
    assert auth.revoke("admin", other["id"])
    assert auth.who(a) and auth.who(b) is None
    auth.login("admin", "motdepasse-long", "k")
    assert auth.revoke_others("admin", a) == 1 and auth.who(a)


def app_client():
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", admin_user="admin", admin_password="pw-assez-long")
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False))


def test_api_flow():
    with app_client() as c:
        assert c.get("/api/auth/sessions").status_code == 403
        assert c.post("/api/auth/login", json={"username": "admin", "password": "pw-assez-long"}).status_code == 200
        assert len(c.get("/api/auth/sessions").json()["sessions"]) == 1
        start = c.post("/api/auth/2fa/start").json()
        assert start["uri"].startswith("otpauth://totp/Atoll:admin?secret=")
        bad = c.post("/api/auth/2fa/enable", json={"password": "faux", "secret": start["secret"], "code": "000000"})
        assert bad.status_code == 403
        code = totp_code(start["secret"], int(time.time() // 30))
        assert c.post("/api/auth/2fa/enable", json={"password": "pw-assez-long", "secret": start["secret"], "code": code}).status_code == 200
        assert c.get("/api/auth/sessions").json()["totp"] is True
        c.post("/api/auth/logout")
        r = c.post("/api/auth/login", json={"username": "admin", "password": "pw-assez-long"})
        assert r.status_code == 401 and r.json()["detail"] == "code_required"
        nxt = totp_code(start["secret"], int(time.time() // 30) + 1)
        assert c.post("/api/auth/login", json={"username": "admin", "password": "pw-assez-long", "code": nxt}).status_code == 200
        assert c.post("/api/auth/2fa/disable", json={"password": "pw-assez-long"}).status_code == 200
        actions = {e["action"] for e in c.get("/api/audit").json()["entries"]}
        assert {"2fa-enable", "2fa-disable"} <= actions


def test_shared_connection_survives_concurrent_threads(tmp_path):
    import threading
    from app.auth import Auth
    auth = Auth(str(tmp_path / "a.db"), "admin", "motdepasse1")
    errors = []

    def hammer():
        try:
            for _ in range(300):
                auth.who("inconnu")
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=hammer) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
