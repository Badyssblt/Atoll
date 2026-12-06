"""Notifications Web Push : alertes et demandes de permission de Claude envoyées directement à la PWA (téléphone, bureau).

Une paire de clés VAPID est créée au premier démarrage et gardée dans la base. Le contenu passe chiffré par le service de push
du navigateur (Apple, Google, Mozilla) : le serveur n'a besoin que d'un accès sortant à Internet.
"""
import asyncio
import base64
import json
import sqlite3
import time

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_keys (id INTEGER PRIMARY KEY CHECK (id = 1), private TEXT NOT NULL, public TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS push_subs (endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL, created INTEGER NOT NULL);
"""
CLAIMS = {"sub": "https://github.com"}  # Apple exige un « sub » valide ; py_vapid n'accepte qu'un mailto: ou une origine https sans chemin
MAX_SUBS = 20


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def new_keys() -> tuple[str, str]:
    v = Vapid02()
    v.generate_keys()
    private = b64(v.private_key.private_numbers().private_value.to_bytes(32, "big"))
    public = b64(v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    return private, public


class Push:
    def __init__(self, path: str, send=webpush):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        row = self._db.execute("SELECT private, public FROM push_keys").fetchone()
        if not row:
            row = new_keys()
            self._db.execute("INSERT INTO push_keys (id, private, public) VALUES (1, ?, ?)", row)
        self._db.commit()
        self.private, self.public = row
        self._send = send

    def subscribe(self, endpoint: str, p256dh: str, auth: str) -> None:
        self._db.execute("INSERT OR REPLACE INTO push_subs VALUES (?,?,?,?)", (endpoint, p256dh, auth, int(time.time())))
        self._db.execute("DELETE FROM push_subs WHERE endpoint NOT IN (SELECT endpoint FROM push_subs ORDER BY created DESC LIMIT ?)", (MAX_SUBS,))
        self._db.commit()

    def unsubscribe(self, endpoint: str) -> None:
        self._db.execute("DELETE FROM push_subs WHERE endpoint = ?", (endpoint,))
        self._db.commit()

    def has(self, endpoint: str) -> bool:
        return self._db.execute("SELECT 1 FROM push_subs WHERE endpoint = ?", (endpoint,)).fetchone() is not None

    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0]

    def _deliver(self, payload: str) -> int:
        subs = self._db.execute("SELECT endpoint, p256dh, auth FROM push_subs").fetchall()
        sent = 0
        for endpoint, p256dh, auth in subs:
            try:
                self._send({"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}, payload,
                           vapid_private_key=self.private, vapid_claims=dict(CLAIMS), ttl=3600, timeout=10)
                sent += 1
            except WebPushException as e:
                if e.response is not None and e.response.status_code in (404, 410):  # abonnement révoqué par le navigateur
                    self.unsubscribe(endpoint)
            except Exception:  # noqa: BLE001 — un appareil injoignable ne bloque pas les autres
                pass
        return sent

    async def notify(self, title: str, body: str, app: str = "", tag: str = "", **extra) -> int:
        payload = json.dumps({"title": title, "body": body[:500], "app": app, "tag": tag, **extra})
        return await asyncio.to_thread(self._deliver, payload)

    async def permission(self, req: dict) -> None:
        """Demande de permission de Claude : boutons Autoriser / Refuser dans la notification (Android, bureau)."""
        where = req["cwd"].rstrip("/").rsplit("/", 1)[-1]
        await self.notify(f"Claude demande : {req['tool']}", f"{req['target']}" + (f"\n{where}" if where else ""),
                          app="claude", tag=f"perm-{req['id']}", permission=req["id"])

    def close(self) -> None:
        self._db.close()


class SubBody(BaseModel):
    endpoint: str
    keys: dict[str, str] = {}


def make_router(push: Push, guard, audit, actor_of) -> APIRouter:
    r = APIRouter(prefix="/api/push")

    @r.get("")
    async def info(request: Request, endpoint: str = ""):
        guard(request)
        return {"key": push.public, "devices": push.count(), "subscribed": bool(endpoint) and push.has(endpoint)}

    @r.post("/subscribe")
    async def subscribe(body: SubBody, request: Request):
        guard(request)
        p256dh, auth = body.keys.get("p256dh", ""), body.keys.get("auth", "")
        if not body.endpoint.startswith("https://") or len(body.endpoint) > 1000 or not p256dh or not auth:
            raise HTTPException(400, "Abonnement invalide")
        push.subscribe(body.endpoint, p256dh[:200], auth[:100])
        await audit.record(actor_of(request), "push-subscribe", body.endpoint.split("/")[2], "ok")
        return {"devices": push.count()}

    @r.post("/unsubscribe")
    async def unsubscribe(body: SubBody, request: Request):
        guard(request)
        push.unsubscribe(body.endpoint)
        await audit.record(actor_of(request), "push-unsubscribe", body.endpoint.split("/")[2] if "//" in body.endpoint else "", "ok")
        return {"devices": push.count()}

    @r.post("/test")
    async def test(request: Request):
        guard(request)
        return {"sent": await push.notify("Atoll", "Notification de test", tag="test")}

    return r
