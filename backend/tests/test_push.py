"""Notifications Web Push : clés, abonnements, envoi, nettoyage des abonnements révoqués, branchement sur Claude."""
import asyncio
import json
from types import SimpleNamespace

from pywebpush import WebPushException

from app.permissions import PermissionBroker
from app.push import Push

SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}


def test_keys_are_created_once_and_kept(tmp_path):
    db = str(tmp_path / "a.db")
    first = Push(db)
    key = first.public
    first.close()
    assert len(key) == 87  # point P-256 non compressé (65 octets) en base64url
    assert Push(db).public == key


def test_notify_sends_to_each_device_and_drops_revoked():
    calls = []

    def send(sub, data, **kw):
        calls.append((sub["endpoint"], json.loads(data)))
        if sub["endpoint"].endswith("gone"):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))
    p = Push(":memory:", send=send)
    p.subscribe(SUB["endpoint"], "k", "a")
    p.subscribe("https://push.example/gone", "k", "a")
    assert asyncio.run(p.notify("T", "B", app="claude")) == 1
    assert {c[1]["app"] for c in calls} == {"claude"}
    assert p.count() == 1 and p.has(SUB["endpoint"])


def test_routes_need_admin_and_validate(client):
    assert client.get("/api/push").json()["devices"] == 0  # sans connexion configurée : tout le monde est administrateur
    assert client.post("/api/push/subscribe", json={**SUB, "endpoint": "http://x"}).status_code == 400
    assert client.post("/api/push/subscribe", json=SUB).json() == {"devices": 1}
    assert client.get("/api/push", params={"endpoint": SUB["endpoint"]}).json()["subscribed"] is True
    assert client.post("/api/push/unsubscribe", json=SUB).json() == {"devices": 0}


def test_permission_request_triggers_notification():
    got = []

    async def notify(req):
        got.append(req)

    async def run():
        b = PermissionBroker()
        b.notify = notify
        task = asyncio.create_task(b.request({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/srv/atoll"}, 5))
        await asyncio.sleep(0.05)
        rid = next(iter(b.pending))
        b.decide(rid, "allow", "moi")
        return await task
    assert asyncio.run(run())["behavior"] == "allow"
    assert got[0]["tool"] == "Bash" and got[0]["cwd"] == "/srv/atoll"
