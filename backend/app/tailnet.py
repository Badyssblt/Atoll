"""Gestion du tailnet depuis Atoll, par l'API de Tailscale : appareils et DNS (domaine du centre d'apps).

C'EST UN POUVOIR LARGE : la clé d'API de Tailscale agit sur tout le tailnet (autoriser ou retirer un appareil, changer
le DNS de tous les appareils). Pour cette raison :
- désactivé par défaut, activé seulement par l'administrateur après un avertissement explicite (`accept_risk`) ;
- refusé tant qu'aucun compte administrateur n'existe (sans connexion, quiconque atteint Atoll aurait cette clé) ;
- la clé n'est jamais renvoyée par l'API, elle n'est lue que pour parler à Tailscale ;
- seules quelques requêtes sont permises (liste blanche méthode + chemin, comme `docker_client.py`), pas l'API entière ;
- chaque action est écrite dans le journal d'audit ; retirer un appareil demande `confirm: true`.
"""
import asyncio
import random
import re
import socket
import sqlite3
import struct

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

KEY_RE = re.compile(r"^tskey-[A-Za-z0-9_-]{8,200}$")
DEVICE_RE = re.compile(r"^[A-Za-z0-9]{1,40}$")
_DEV = r"[A-Za-z0-9]{1,40}"
ALLOWED = (
    ("GET", re.compile(r"^/tailnet/-/devices$")),
    ("GET", re.compile(r"^/tailnet/-/dns/split-dns$")),
    ("PATCH", re.compile(r"^/tailnet/-/dns/split-dns$")),
    ("POST", re.compile(rf"^/device/{_DEV}/authorized$")),
    ("DELETE", re.compile(rf"^/device/{_DEV}$")),
)
DEFAULT_URL = "https://api.tailscale.com/api/v2"


class TailnetError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class TailnetClient:
    def __init__(self, base_url: str, key: str, client: httpx.AsyncClient | None = None):
        self.base, self.key = base_url.rstrip("/"), key
        self._client = client or httpx.AsyncClient(timeout=15)

    async def call(self, method: str, path: str, json=None):
        if not any(m == method and p.match(path) for m, p in ALLOWED):
            raise TailnetError(403, f"Requête Tailscale hors liste blanche : {method} {path[:60]}")
        try:
            r = await self._client.request(method, self.base + path, json=json, headers={"Authorization": f"Bearer {self.key}"})
        except httpx.HTTPError as e:
            raise TailnetError(502, "Tailscale est injoignable") from e
        if r.status_code in (401, 403):
            raise TailnetError(400 if method == "GET" else 502, "Tailscale a refusé la clé d'API (expirée ou sans les droits nécessaires)")
        if r.status_code == 404:
            raise TailnetError(404, "Introuvable chez Tailscale")
        if r.status_code >= 400:
            raise TailnetError(502, f"Tailscale a répondu {r.status_code}")
        return r.json() if r.content else {}

    async def devices(self) -> list[dict]:
        out = []
        for d in (await self.call("GET", "/tailnet/-/devices")).get("devices", []):
            out.append({"id": d.get("id", ""), "name": d.get("name", ""), "hostname": d.get("hostname", ""),
                        "addresses": d.get("addresses", []), "os": d.get("os", ""), "authorized": bool(d.get("authorized", True)),
                        "last_seen": d.get("lastSeen", ""), "tags": d.get("tags", []), "user": d.get("user", ""),
                        "version": d.get("clientVersion", "")})
        return sorted(out, key=lambda d: d["name"])

    async def split_dns(self) -> dict:
        return await self.call("GET", "/tailnet/-/dns/split-dns")

    async def set_split_dns(self, domain: str, nameservers: list[str] | None) -> None:
        await self.call("PATCH", "/tailnet/-/dns/split-dns", {domain: nameservers})

    async def authorize(self, device: str) -> None:
        await self.call("POST", f"/device/{device}/authorized", {"authorized": True})

    async def remove(self, device: str) -> None:
        await self.call("DELETE", f"/device/{device}")


class Access:
    """Activation et clé d'API, dans la base d'Atoll (volume de données, lisible par le seul utilisateur du serveur)."""

    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS tailnet_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self._db.commit()

    @property
    def key(self) -> str:
        row = self._db.execute("SELECT value FROM tailnet_meta WHERE key = 'api_key'").fetchone()
        return row[0] if row else ""

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def enable(self, key: str) -> None:
        self._db.execute("INSERT INTO tailnet_meta (key, value) VALUES ('api_key', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key,))
        self._db.commit()

    def disable(self) -> None:
        self._db.execute("DELETE FROM tailnet_meta WHERE key = 'api_key'")
        self._db.commit()


# ---------- test du DNS ----------

def dns_query(name: str) -> tuple[int, bytes]:
    qid = random.randrange(65536)
    q = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.split(".")) + b"\x00"
    return qid, struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + q + struct.pack(">HH", 1, 1)


def _skip_name(data: bytes, i: int) -> int:
    while True:
        n = data[i]
        if n == 0:
            return i + 1
        if n & 0xC0 == 0xC0:
            return i + 2
        i += 1 + n


def dns_answers(data: bytes, qid: int) -> list[str]:
    """Adresses IPv4 d'une réponse DNS ; liste vide si la réponse ne correspond pas ou n'a pas de réponse."""
    if len(data) < 12:
        return []
    rid, flags, qd, an = struct.unpack(">HHHH", data[:8])
    if rid != qid or flags & 0x000F:
        return []
    i = 12
    try:
        for _ in range(qd):
            i = _skip_name(data, i) + 4
        out = []
        for _ in range(an):
            i = _skip_name(data, i)
            typ, _cls, _ttl, ln = struct.unpack(">HHIH", data[i:i + 10])
            i += 10
            if i + ln > len(data):  # réponse tronquée : on ne devine pas une adresse
                return []
            if typ == 1 and ln == 4:
                out.append(".".join(str(b) for b in data[i:i + 4]))
            i += ln
        return out
    except (IndexError, struct.error):
        return []


def dns_lookup(name: str, server: str, timeout: float = 2.0) -> list[str]:
    qid, packet = dns_query(name)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(packet, (server, 53))
        data, _ = s.recvfrom(1500)
    return dns_answers(data, qid)


# ---------- routes ----------

class AccessBody(BaseModel):
    enabled: bool = False
    api_key: str = ""
    accept_risk: bool = False


class ConfirmBody(BaseModel):
    confirm: bool = False


def make_router(access: Access, routes, audit, actor_of, read_only: bool, guard, login_enabled, api_url: str = DEFAULT_URL) -> APIRouter:
    """`guard(request)` : nom de l'administrateur, 403 sinon. `login_enabled()` : un compte administrateur existe-t-il ?"""
    r = APIRouter(prefix="/api/tailnet")

    def client() -> TailnetClient:
        if not access.enabled:
            raise HTTPException(409, "L'accès au tailnet n'est pas activé")
        return TailnetClient(api_url, access.key)

    async def run(who, action, target, coro, detail=""):
        try:
            res = await coro
        except TailnetError as e:
            await audit.record(who, action, target, "failed", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        await audit.record(who, action, target, "ok", detail)
        return res

    def writable(request: Request) -> str:
        who = guard(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        return who

    @r.get("")
    async def state(request: Request):
        guard(request)
        base = {"enabled": access.enabled, "read_only": read_only, "can_enable": bool(login_enabled()) and not read_only,
                "domain": routes.domain, "server_ip": routes.bind_ip}
        if not access.enabled:
            return base
        try:
            c = client()
            devices, split = await c.devices(), await c.split_dns()
        except TailnetError as e:
            return {**base, "error": e.detail}
        applied = bool(routes.domain) and routes.bind_ip in (split.get(routes.domain) or [])
        return {**base, "devices": devices, "split_dns": split, "dns_applied": applied}

    @r.put("/access")
    async def put_access(body: AccessBody, request: Request):
        who = writable(request)
        if not body.enabled:
            access.disable()
            await audit.record(who, "tailnet-access", "désactivé", "ok", "clé d'API effacée")
            return {"enabled": False}
        if not login_enabled():
            await audit.record(who, "tailnet-access", "activation", "refused", "aucun compte administrateur")
            raise HTTPException(403, "Crée d'abord un compte administrateur : sans connexion, quiconque atteint Atoll aurait accès au tailnet")
        if not body.accept_risk:
            raise HTTPException(409, "risk_not_accepted")
        key = body.api_key.strip()
        if not KEY_RE.match(key):
            raise HTTPException(400, "Clé invalide : elle commence par tskey-")
        devices = await run(who, "tailnet-access", "activation", TailnetClient(api_url, key).devices(), "clé vérifiée")
        access.enable(key)
        return {"enabled": True, "devices": len(devices)}

    @r.post("/devices/{device}/authorize")
    async def authorize(device: str, request: Request):
        who = writable(request)
        if not DEVICE_RE.match(device):
            raise HTTPException(400, "Identifiant d'appareil invalide")
        await run(who, "tailnet-device", device, client().authorize(device), "autorisé")
        return {"authorized": True}

    @r.post("/devices/{device}/remove")
    async def remove(device: str, request: Request, body: ConfirmBody | None = None):
        who = writable(request)
        if not DEVICE_RE.match(device):
            raise HTTPException(400, "Identifiant d'appareil invalide")
        if not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        await run(who, "tailnet-device", device, client().remove(device), "retiré du tailnet")
        return {"removed": True}

    @r.post("/dns/apply")
    async def dns_apply(request: Request):
        who = writable(request)
        if not (routes.domain and routes.bind_ip):
            raise HTTPException(409, "Choisis d'abord un domaine dans Traefik (panneau Adresses)")
        await run(who, "tailnet-dns", routes.domain, client().set_split_dns(routes.domain, [routes.bind_ip]), f"→ {routes.bind_ip}")
        return {"applied": True}

    @r.post("/dns/remove")
    async def dns_remove(request: Request):
        who = writable(request)
        if not routes.domain:
            raise HTTPException(409, "Aucun domaine choisi")
        await run(who, "tailnet-dns", routes.domain, client().set_split_dns(routes.domain, None), "retiré")
        return {"applied": False}

    @r.get("/dns/check")
    async def dns_check(request: Request):
        guard(request)
        if not (routes.domain and routes.bind_ip):
            raise HTTPException(409, "Choisis d'abord un domaine dans Traefik (panneau Adresses)")
        name = f"test.{routes.domain}"
        try:
            answers = await asyncio.to_thread(dns_lookup, name, routes.bind_ip)
        except (OSError, TimeoutError):
            return {"ok": False, "name": name, "answers": [], "detail": "Le serveur DNS ne répond pas : l'app « DNS du tailnet » est-elle installée et démarrée ?"}
        ok = routes.bind_ip in answers
        return {"ok": ok, "name": name, "answers": answers,
                "detail": "" if ok else "Le DNS répond, mais pas avec l'adresse du serveur : le domaine a-t-il changé depuis l'installation de l'app ?"}

    return r
