import asyncio
import json
import re

import httpx
import pytest

from app import store as store_mod
from app.docker_client import DockerClient
from app.sso import Authentik, SsoError, check_sso, fill_sso, redirect_regex
from app.store import AppStore, Secrets, container_body, load_catalog
from app.config import Settings

from .conftest import BASE

CATALOG = load_catalog(Settings().store_catalog)
STIRLING = CATALOG["stirling-pdf"]


def fake_authentik(calls, known_app=False):
    """Faux Authentik : renvoie ce que l'API v3 renvoie pour les listes, et note chaque écriture."""
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path.removeprefix("/api/v3")
        assert req.headers["authorization"] == "Bearer jeton"
        if req.method == "GET":
            if path == "/flows/instances/":
                return httpx.Response(200, json={"results": [{"pk": "flow-" + req.url.params["slug"]}]})
            if path == "/propertymappings/provider/scope/":
                return httpx.Response(200, json={"results": [{"pk": "s1"}, {"pk": "s2"}]})
            if path == "/crypto/certificatekeypairs/":
                return httpx.Response(200, json={"results": [{"pk": "cle1"}]})
            if path == "/core/applications/":
                return httpx.Response(200, json={"results": [{"slug": "stirling-pdf"}] if known_app else []})
            return httpx.Response(200, json={"results": []})
        calls.append((req.method, path, json.loads(req.content)))
        return httpx.Response(201, json={"pk": 7})
    return Authentik("http://100.64.0.1:9140", "jeton", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_provision_creates_provider_then_application():
    calls = []
    vals = asyncio.run(fake_authentik(calls).provision("stirling-pdf", "Stirling PDF", "/login/oauth2/code/authentik", "100.64.0.1", "maison.lan"))
    (m1, p1, provider), (m2, p2, app) = calls
    assert (m1, p1, m2, p2) == ("POST", "/providers/oauth2/", "POST", "/core/applications/")
    assert provider["client_id"] == vals["sso_client_id"] == "atoll-stirling-pdf" and provider["client_secret"] == vals["sso_client_secret"]
    assert provider["property_mappings"] == ["s1", "s2"] and provider["signing_key"] == "cle1"
    assert app["provider"] == 7 and app["slug"] == "stirling-pdf"
    assert vals["sso_issuer"] == "http://100.64.0.1:9140/application/o/stirling-pdf/"
    (uri,) = provider["redirect_uris"]
    assert uri["matching_mode"] == "regex" and re.match(uri["url"], "http://pdf.maison.lan:8088/login/oauth2/code/authentik")
    assert re.match(uri["url"], "http://100.64.0.1:8085/login/oauth2/code/authentik")
    assert not re.match(uri["url"], "http://evil.example/login/oauth2/code/authentik")
    assert not re.match(uri["url"], "http://pdf.maison.lan.evil.example/login/oauth2/code/authentik")


def test_provision_reuses_an_existing_application():
    calls = []
    asyncio.run(fake_authentik(calls, known_app=True).provision("stirling-pdf", "Stirling PDF", "/cb", "100.64.0.1", ""))
    assert [c[0] for c in calls] == ["POST", "PATCH"] and calls[1][1] == "/core/applications/stirling-pdf/"


def test_provision_explains_refusals():
    t = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={})))
    with pytest.raises(SsoError, match="jeton"):
        asyncio.run(Authentik("http://x", "mauvais", t).provision("a", "A", "/cb", "100.64.0.1", ""))


def test_regex_and_templates_and_catalog_check():
    assert redirect_regex("/cb", "100.64.0.1") == r"^https?://(100\.64\.0\.1)(:[0-9]+)?/cb$"
    assert fill_sso({"A": "{sso_client_id}:{sso_client_secret}"}, {"sso_client_id": "i", "sso_client_secret": "s"}) == {"A": "i:s"}
    check_sso("x", STIRLING["sso"])
    for bad in ({"callback": "https://evil/x", "env": {"A": "b"}}, {"callback": "/cb", "env": {"A": "{secret:X}x{sso_nope}"}}, {"callback": "/cb", "env": {}}):
        with pytest.raises(AssertionError):
            check_sso("x", bad)


def test_sso_env_reaches_the_container_and_overrides_defaults():
    sso = {"SECURITY_OAUTH2_CLIENTID": "atoll-stirling-pdf", "DOCKER_ENABLE_SECURITY": "true"}
    body = container_body(STIRLING, {8080: 8085}, "stirling-pdf", "/srv/apps", "100.64.0.1", sso_env=sso)
    assert "DOCKER_ENABLE_SECURITY=true" in body["Env"] and "DOCKER_ENABLE_SECURITY=false" not in body["Env"]
    assert "SECURITY_OAUTH2_CLIENTID=atoll-stirling-pdf" in body["Env"]


@pytest.fixture
def store(mock_docker):
    s = AppStore(DockerClient(BASE), CATALOG, "/srv/apps", "100.64.0.1", secrets=Secrets(":memory:"))
    return s


def run_sso(store, mock, authentik_env, provision, monkeypatch):
    from .conftest import container
    mock.get("/containers/json").mock(return_value=httpx.Response(200, json=[
        {**container("abcdef123456", "authentik"), "Labels": {store_mod.LABEL: "authentik"}, "State": "running",
         "Ports": [{"PrivatePort": 9000, "PublicPort": 9140, "Type": "tcp"}]}]))
    mock.get(url__regex=r".*/containers/abcdef123456/json").mock(return_value=httpx.Response(200, json={"Config": {"Env": authentik_env}}))

    class Fake:
        def __init__(self, base, token):
            self.base, self.token = base, token

        async def provision(self, *a):
            return await provision(self, *a)
    monkeypatch.setattr(store_mod, "Authentik", Fake)
    return asyncio.run(store.sso_env(STIRLING, "maison.lan"))


def test_store_connects_an_app_to_authentik(store, mock_docker, monkeypatch):
    async def ok(self, *a):
        assert (self.base, self.token) == ("http://100.64.0.1:9140", "jeton") and a[0] == "stirling-pdf"
        return {"sso_issuer": "http://i/", "sso_client_id": "id", "sso_client_secret": "sec"}
    env = run_sso(store, mock_docker, ["AUTHENTIK_BOOTSTRAP_TOKEN=jeton"], ok, monkeypatch)
    assert env["SECURITY_OAUTH2_ISSUER"] == "http://i/" and env["SECURITY_SSOAUTOLOGIN"] == "true"
    assert "configurée" in store.sso_notes["stirling-pdf"]


def test_store_installs_without_sso_when_authentik_cannot_be_reached(store, mock_docker, monkeypatch):
    assert run_sso(store, mock_docker, ["AUTRE=1"], None, monkeypatch) == {} and "sans jeton" in store.sso_notes["stirling-pdf"]

    async def boom(self, *a):
        raise SsoError("Authentik ne répond pas")
    assert run_sso(store, mock_docker, ["AUTHENTIK_BOOTSTRAP_TOKEN=jeton"], boom, monkeypatch) == {} and "ne répond pas" in store.sso_notes["stirling-pdf"]
