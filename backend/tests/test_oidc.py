"""Connexion à Atoll avec Authentik : flux code + PKCE, droits par groupe, états à usage unique, comptes « sso: » séparés des comptes locaux."""
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.auth import COOKIE, Auth, make_router as auth_router
from app.oidc import make_router, pkce
from app.sso import SsoError, redirect_regex

ISSUER = "http://100.64.0.1:9140/application/o/atoll/"
BASE = "https://serveur.tail1234.ts.net"


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def authentik(groups=("authentik Admins",), token_ok=True):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"authorization_endpoint": "http://100.64.0.1:9140/application/o/authorize/",
                                             "token_endpoint": "http://100.64.0.1:9140/application/o/token/",
                                             "userinfo_endpoint": "http://100.64.0.1:9140/application/o/userinfo/"})
        if p.endswith("/token/"):
            form = parse_qs(req.content.decode())
            assert form["code_verifier"] and form["client_secret"] == ["secret"] and form["redirect_uri"] == [BASE + "/api/auth/oidc/callback"]
            return httpx.Response(200 if token_ok else 400, json={"access_token": "at"})
        if p.endswith("/userinfo/"):
            assert req.headers["authorization"] == "Bearer at"
            return httpx.Response(200, json={"preferred_username": "alice", "groups": list(groups)})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def make(tmp_path, groups=("authentik Admins",), token_ok=True, configured=True, read_only=False, admin=True):
    auth, audit, calls = Auth(str(tmp_path / "a.db"), "admin", "motdepasse-long"), FakeAudit(), []

    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "admin"

    async def provision(host):
        calls.append(host)
        return {"sso_issuer": ISSUER, "sso_client_id": "atoll-atoll", "sso_client_secret": "secret"}
    if configured:
        auth.oidc_save({"issuer": ISSUER, "client_id": "atoll-atoll", "client_secret": "secret", "group": "authentik Admins", "base": BASE})
    app = FastAPI()
    app.include_router(auth_router(auth, audit, lambda r: "x"))
    app.include_router(make_router(auth, audit, provision, guard, read_only, authentik(groups, token_ok)))
    return TestClient(app, base_url=BASE, follow_redirects=False), auth, audit, calls


def start(c):
    r = c.get("/api/auth/oidc/login")
    assert r.status_code in (302, 307)
    return parse_qs(urlparse(r.headers["location"]).query)["state"][0], r


def test_pkce_challenge_matches_verifier():
    import base64, hashlib
    v, ch = pkce()
    assert ch == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


def test_login_redirects_to_authentik_with_pkce_and_state_cookie(tmp_path):
    c, *_ = make(tmp_path)
    state, r = start(c)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert r.headers["location"].startswith("http://100.64.0.1:9140/application/o/authorize/")
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["atoll-atoll"] and q["redirect_uri"] == [BASE + "/api/auth/oidc/callback"]
    assert f"hl_oidc={state}" in r.headers["set-cookie"] and "samesite=lax" in r.headers["set-cookie"].lower()
    assert c.get("/api/auth/me").json()["oidc"] is True


def test_admin_group_member_gets_an_admin_session(tmp_path):
    c, auth, audit, _ = make(tmp_path)
    state, _ = start(c)
    r = c.get("/api/auth/oidc/callback", params={"code": "c1", "state": state})
    assert r.status_code == 200 and "location.replace" in r.text and COOKIE in r.headers["set-cookie"]
    me = c.get("/api/auth/me").json()
    assert (me["user"], me["role"]) == ("sso:alice", "admin")
    assert audit.entries[-1][:2] == ("sso:alice", "login")
    # le jeton d'état ne sert qu'une fois
    assert c.get("/api/auth/oidc/callback", params={"code": "c1", "state": state}).status_code == 403


def test_other_accounts_and_bad_states_are_refused(tmp_path):
    c, auth, audit, _ = make(tmp_path, groups=("famille",))
    state, _ = start(c)
    r = c.get("/api/auth/oidc/callback", params={"code": "c1", "state": state})
    assert r.status_code == 403 and "authentik Admins" in r.text and COOKIE not in r.headers.get("set-cookie", "")
    assert audit.entries[-1][3] == "refused"
    assert c.get("/api/auth/oidc/callback", params={"code": "c1", "state": "inconnu"}).status_code == 403
    c2, *_ = make(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path)
    state, _ = start(c2)
    c2.cookies.clear()                                                      # cookie d'état absent : connexion forcée par un tiers
    assert c2.get("/api/auth/oidc/callback", params={"code": "c1", "state": state}).status_code == 403


def test_failed_code_exchange_gives_no_session(tmp_path):
    c, *_ = make(tmp_path, token_ok=False)
    state, _ = start(c)
    assert c.get("/api/auth/oidc/callback", params={"code": "c1", "state": state}).status_code == 403
    assert c.get("/api/auth/me").json()["user"] is None


def test_login_from_another_address_is_bounced_to_the_registered_one(tmp_path):
    c, *_ = make(tmp_path)
    r = c.get("/api/auth/oidc/login", headers={"host": "100.64.0.1:8000"})
    assert r.headers["location"] == BASE + "/api/auth/oidc/login"


def test_not_configured_means_404_and_no_button(tmp_path):
    c, *_ = make(tmp_path, configured=False)
    assert c.get("/api/auth/oidc/login").status_code == 404
    assert c.get("/api/auth/me").json()["oidc"] is False


def test_connect_is_admin_only_confirmed_and_registers_this_address(tmp_path):
    c, auth, audit, calls = make(tmp_path, configured=False)
    assert c.post("/api/auth/oidc/connect", json={}).status_code == 409
    assert c.post("/api/auth/oidc/connect", json={"confirm": True, "group": ""}).status_code == 400
    assert c.post("/api/auth/oidc/connect", json={"confirm": True, "group": "famille-admins"}).json() == {"ok": True, "group": "famille-admins"}
    assert calls == ["serveur.tail1234.ts.net"] and auth.oidc_load()["group"] == "famille-admins" and auth.oidc_load()["base"] == BASE
    assert c.get("/api/auth/oidc").json()["configured"] is True
    assert c.delete("/api/auth/oidc").json() == {"ok": True} and auth.oidc_load() == {}
    assert make(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, admin=False)[0].post("/api/auth/oidc/connect", json={"confirm": True}).status_code == 403
    assert make(tmp_path / "y" if (tmp_path / "y").mkdir() is None else tmp_path, read_only=True)[0].post("/api/auth/oidc/connect", json={"confirm": True}).status_code == 403


def test_sso_sessions_survive_restart_but_local_names_cannot_collide(tmp_path):
    c, auth, *_ = make(tmp_path)
    tok = auth.oidc_login("alice")
    assert auth.who(tok) == ("sso:alice", "admin")
    auth.close()
    again = Auth(str(tmp_path / "a.db"), "admin", "motdepasse-long")
    assert again.who(tok) == ("sso:alice", "admin")          # le nettoyage au démarrage garde les sessions Authentik
    from app.auth import USER_RE
    assert not USER_RE.match("sso:alice")                      # un compte local ne peut pas porter ce nom


def test_redirect_regex_accepts_the_atoll_address():
    rx = redirect_regex("/api/auth/oidc/callback", "100.64.0.1", "", "serveur.tail1234.ts.net")
    assert re.match(rx, BASE + "/api/auth/oidc/callback") and re.match(rx, "https://serveur.tail1234.ts.net:8443/api/auth/oidc/callback")
    assert not re.match(rx, "https://evil.example/api/auth/oidc/callback") and not re.match(rx, BASE + "/autre")
