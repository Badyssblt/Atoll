import json
import struct

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.tailnet import ALLOWED, TailnetClient, TailnetError, dns_answers, dns_query

from .conftest import BASE

TS = "https://ts.test/api/v2"
KEY = "tskey-api-abcdefgh1234"


@pytest.fixture
def ts():
    with respx.mock(base_url=TS, assert_all_called=False) as m:
        m.get("/tailnet/-/devices").mock(return_value=httpx.Response(200, json={"devices": [
            {"id": "n123", "name": "serveur.tail1.ts.net", "hostname": "serveur", "addresses": ["100.64.0.1"], "os": "linux",
             "authorized": True, "lastSeen": "2026-12-04T10:00:00Z", "clientVersion": "1.80"}]}))
        m.get("/tailnet/-/dns/split-dns").mock(return_value=httpx.Response(200, json={}))
        yield m


def make(tmp_path, password="pw", **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=str(tmp_path / "db.sqlite"), store_bind_ip="100.64.0.1",
                 traefik_dir=str(tmp_path), tailscale_api_url=TS, admin_password=password, **kw)
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False))


def login(c):
    assert c.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200


def enable(c):
    return c.put("/api/tailnet/access", json={"enabled": True, "api_key": KEY, "accept_risk": True})


def test_disabled_by_default_and_needs_admin(ts, tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/tailnet").status_code == 403  # invité
        login(c)
        s = c.get("/api/tailnet").json()
        assert s["enabled"] is False and s["can_enable"] is True and "devices" not in s
        assert c.post("/api/tailnet/dns/apply").status_code == 409  # pas activé


def test_enabling_requires_warning_accepted_valid_key_and_login(ts, tmp_path):
    with make(tmp_path) as c:
        login(c)
        assert c.put("/api/tailnet/access", json={"enabled": True, "api_key": KEY}).json()["detail"] == "risk_not_accepted"
        assert c.put("/api/tailnet/access", json={"enabled": True, "api_key": "nimporte", "accept_risk": True}).status_code == 400
        ts.get("/tailnet/-/devices").mock(return_value=httpx.Response(401))
        assert enable(c).status_code == 400  # Tailscale refuse la clé
        assert c.get("/api/tailnet").json()["enabled"] is False
        ts.get("/tailnet/-/devices").mock(return_value=httpx.Response(200, json={"devices": []}))
        assert enable(c).json() == {"enabled": True, "devices": 0}
    # sans compte administrateur : refusé, sinon quiconque atteint Atoll aurait la clé
    with make(tmp_path, password="") as c:
        r = c.put("/api/tailnet/access", json={"enabled": True, "api_key": KEY, "accept_risk": True})
        assert r.status_code == 403 and "administrateur" in r.json()["detail"]


def test_key_is_never_returned_and_can_be_erased(ts, tmp_path):
    with make(tmp_path) as c:
        login(c)
        assert enable(c).status_code == 200
        s = c.get("/api/tailnet").json()
        assert KEY not in json.dumps(s) and s["devices"][0]["name"] == "serveur.tail1.ts.net"
        assert c.put("/api/tailnet/access", json={"enabled": False}).json() == {"enabled": False}
        assert c.get("/api/tailnet").json()["enabled"] is False
        acts = [(e["action"], e["outcome"]) for e in c.get("/api/audit").json()["entries"]]
        assert ("tailnet-access", "ok") in acts
        assert KEY not in json.dumps(c.get("/api/audit").json())


def test_dns_apply_sets_split_dns_for_the_chosen_domain(ts, tmp_path):
    patch = ts.patch("/tailnet/-/dns/split-dns").mock(return_value=httpx.Response(200, json={}))
    with make(tmp_path) as c:
        login(c)
        enable(c)
        assert c.post("/api/tailnet/dns/apply").status_code == 409  # pas de domaine
        assert c.put("/api/traefik/domain", json={"domain": "maison.lan"}).status_code == 200
        assert c.post("/api/tailnet/dns/apply").json() == {"applied": True}
        assert json.loads(patch.calls[0].request.content) == {"maison.lan": ["100.64.0.1"]}
        assert patch.calls[0].request.headers["authorization"] == f"Bearer {KEY}"
        ts.get("/tailnet/-/dns/split-dns").mock(return_value=httpx.Response(200, json={"maison.lan": ["100.64.0.1"]}))
        assert c.get("/api/tailnet").json()["dns_applied"] is True
        assert c.post("/api/tailnet/dns/remove").json() == {"applied": False}
        assert json.loads(patch.calls[1].request.content) == {"maison.lan": None}


def test_remove_device_needs_confirmation_and_valid_id(ts, tmp_path):
    delete = ts.delete("/device/n123").mock(return_value=httpx.Response(200))
    with make(tmp_path) as c:
        login(c)
        enable(c)
        assert c.post("/api/tailnet/devices/n123/remove", json={}).json()["detail"] == "confirmation_required"
        assert not delete.called
        assert c.post("/api/tailnet/devices/..%2Fx/remove", json={"confirm": True}).status_code in (400, 404)
        assert c.post("/api/tailnet/devices/n123/remove", json={"confirm": True}).json() == {"removed": True}
        assert delete.called


def test_read_only_refuses_everything_and_failures_are_audited(ts, tmp_path):
    with make(tmp_path, read_only=True) as c:
        login(c)
        assert c.put("/api/tailnet/access", json={"enabled": True, "api_key": KEY, "accept_risk": True}).status_code == 403
    with make(tmp_path) as c:
        login(c)
        enable(c)
        ts.post("/device/n123/authorized").mock(return_value=httpx.Response(500))
        assert c.post("/api/tailnet/devices/n123/authorize").status_code == 502
        assert ("tailnet-device", "failed") in [(e["action"], e["outcome"]) for e in c.get("/api/audit").json()["entries"]]


@pytest.mark.anyio
async def test_client_only_speaks_allowed_requests():
    c = TailnetClient(TS, KEY)
    for method, path in [("GET", "/tailnet/-/acl"), ("POST", "/tailnet/-/keys"), ("DELETE", "/tailnet/-/devices"),
                         ("GET", "/device/a/../b"), ("PUT", "/tailnet/-/dns/split-dns")]:
        with pytest.raises(TailnetError) as e:
            await c.call(method, path)
        assert e.value.status == 403
    assert len(ALLOWED) == 5


def reply(qid, ip="100.64.0.1", rcode=0, answers=1):
    q = dns_query("test.maison.lan")[1][12:]
    head = struct.pack(">HHHHHH", qid, 0x8180 | rcode, 1, answers, 0, 0)
    rr = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + bytes(int(x) for x in ip.split("."))
    return head + q + rr * answers


def test_dns_packet_roundtrip():
    qid, packet = dns_query("test.maison.lan")
    assert packet[12:].startswith(b"\x04test\x06maison\x03lan\x00")
    assert dns_answers(reply(qid), qid) == ["100.64.0.1"]
    assert dns_answers(reply(qid), qid + 1) == [] and dns_answers(reply(qid, rcode=3, answers=0), qid) == []
    assert dns_answers(b"\x00\x01", qid) == [] and dns_answers(reply(qid)[:-2], qid) == []


def test_dns_check(ts, tmp_path, monkeypatch):
    from app import tailnet
    with make(tmp_path) as c:
        login(c)
        assert c.get("/api/tailnet/dns/check").status_code == 409  # pas de domaine
        c.put("/api/traefik/domain", json={"domain": "maison.lan"})

        def lookup(name, server):
            assert (name, server) == ("test.maison.lan", "100.64.0.1")
            return ["100.64.0.1"]
        monkeypatch.setattr(tailnet, "dns_lookup", lookup)
        assert c.get("/api/tailnet/dns/check").json() == {"ok": True, "name": "test.maison.lan", "answers": ["100.64.0.1"], "detail": ""}
        monkeypatch.setattr(tailnet, "dns_lookup", lambda n, s: ["10.0.0.9"])
        assert c.get("/api/tailnet/dns/check").json()["ok"] is False
        def down(n, s):
            raise TimeoutError
        monkeypatch.setattr(tailnet, "dns_lookup", down)
        assert "ne répond pas" in c.get("/api/tailnet/dns/check").json()["detail"]
