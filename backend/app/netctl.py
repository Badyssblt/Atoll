"""Réseau du serveur : ports en écoute, appareils du réseau local, Wake-on-LAN, test de débit, pare-feu (ufw).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne (`scan`, `wake AA:BB:…`, `speedtest`, `allow 8080/tcp`, `delete 3`…)
dans la boîte aux lettres /ctl/net ; le service `atoll-net` (root, scripts/atoll-net.py) revérifie chaque argument, agit, puis
écrit l'état dans /ctl/net.json, que ce module lit. Administrateur seulement, confirmation pour ce qui peut couper l'accès, audit.
Les résultats du test de débit sont gardés dans la base d'Atoll (historique).
"""
import json
import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import ask_host

MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
HISTORY = 30


class WakeBody(BaseModel):
    mac: str


class RuleBody(BaseModel):
    action: str  # allow | deny | delete | enable | disable
    port: int = 0
    proto: str = "tcp"
    source: str = ""
    n: int = 0
    confirm: bool = False


class Speed:
    """Historique des mesures de débit (Mbit/s), dans la base d'Atoll."""

    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS net_speed (at INTEGER PRIMARY KEY, down REAL, up REAL, ping REAL, server TEXT)")
        self._db.commit()

    def add(self, m: dict) -> None:
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO net_speed (at, down, up, ping, server) VALUES (?, ?, ?, ?, ?)",
                             (int(m["at"]), float(m["down"]), float(m["up"]), float(m["ping"]), str(m.get("server", ""))[:80]))
            self._db.execute("DELETE FROM net_speed WHERE at NOT IN (SELECT at FROM net_speed ORDER BY at DESC LIMIT ?)", (HISTORY,))

    def rows(self) -> list[dict]:
        cur = self._db.execute("SELECT at, down, up, ping, server FROM net_speed ORDER BY at DESC")
        return [dict(zip(("at", "down", "up", "ping", "server"), r)) for r in cur.fetchall()]


def read_state(ctl_dir: str) -> dict:
    try:
        d = json.loads((Path(ctl_dir) / "net.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def rule_line(b: RuleBody) -> str:
    """Ligne envoyée au service de l'hôte (qui revérifie tout) ; HTTPException 400 si la demande est incohérente."""
    if b.action in ("enable", "disable"):
        return b.action
    if b.action == "delete":
        if not 1 <= b.n <= 9999:
            raise HTTPException(400, "Numéro de règle invalide")
        return f"delete {b.n}"
    if b.action in ("allow", "deny"):
        if not 1 <= b.port <= 65535 or b.proto not in ("tcp", "udp"):
            raise HTTPException(400, "Port ou protocole invalide")
        if b.source and not re.match(r"^[0-9a-fA-F:.]{2,45}(/\d{1,3})?$", b.source):
            raise HTTPException(400, "Source invalide : une adresse IP ou un réseau comme 192.168.1.0/24")
        return f"{b.action} {b.port}/{b.proto}" + (f" {b.source}" if b.source else "")
    raise HTTPException(400, "Action inconnue")


def make_router(ctl_dir: str, guard, audit, read_only: bool = False, speed: Speed | None = None,
                wait: float = 5.0, settle: float = 20.0, settle_speed: float = 150.0) -> APIRouter:
    import asyncio
    import os

    r = APIRouter(prefix="/api/net")
    speed = speed or Speed(":memory:")
    lock = asyncio.Lock()
    available = lambda: bool(ctl_dir) and os.access(ctl_dir, os.W_OK)  # noqa: E731

    def view(state: dict) -> dict:
        return {"available": available(), "read_only": read_only, "state": state, "speed": speed.rows()}

    async def ask(line: str, who: str, action: str, target: str, long: bool = False) -> dict:
        if not available():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        async with lock:  # une demande à la fois : la boîte aux lettres n'a qu'une place
            st = await ask_host(Path(ctl_dir), "net", line, "atoll-net", wait, settle_speed if long else settle)
        await audit.record(who, action, target[:60], "ok" if st.get("ok") else "failed", str(st.get("message", ""))[:150])
        if not st.get("ok"):
            raise HTTPException(409, str(st.get("message") or "Échec"))
        return st

    def writable() -> None:
        if read_only:
            raise HTTPException(403, "Mode lecture seule")

    @r.get("")
    def get(request: Request):
        guard(request)
        return view(read_state(ctl_dir))

    @r.post("/scan")
    async def scan(request: Request):
        who = guard(request)
        st = await ask("scan", who, "net-scan", "réseau")
        return view(st)

    @r.post("/wake")
    async def wake(body: WakeBody, request: Request):
        who = guard(request)
        writable()
        mac = body.mac.strip().lower()
        if not MAC_RE.match(mac):
            raise HTTPException(400, "Adresse MAC invalide")
        st = await ask(f"wake {mac}", who, "net-wake", mac)
        return {"message": st.get("message", "")}

    @r.post("/speedtest")
    async def speedtest(request: Request):
        who = guard(request)
        writable()
        st = await ask("speedtest", who, "net-speedtest", "débit", long=True)
        if st.get("speed"):
            speed.add(st["speed"])
        return view(st)

    @r.post("/firewall")
    async def firewall(body: RuleBody, request: Request):
        who = guard(request)
        writable()
        line = rule_line(body)
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        # shortcut : la règle se retrouve par son numéro dans le dernier relevé ; l'interface relit la liste après chaque action
        rules = (read_state(ctl_dir).get("firewall") or {}).get("rules", [])
        if body.action == "delete":
            rule = next((x for x in rules if x.get("n") == body.n), None)
            if not rule:
                raise HTTPException(404, "Règle introuvable : relis la liste")
            if "tailscale0" in rule.get("to", ""):  # c'est par là qu'Atoll est joignable
                await audit.record(who, "net-firewall", line, "refused", "règle Tailscale")
                raise HTTPException(409, "Cette règle laisse passer Tailscale : la retirer couperait l'accès à Atoll")
        st = await ask(line, who, "net-firewall", line)
        return view(st)

    return r
