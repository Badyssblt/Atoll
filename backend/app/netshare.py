"""Partages réseau : dossiers du serveur partagés en SMB (Windows, macOS, Linux, téléphones) par le VPN et, au choix, le réseau local.

Atoll n'a aucun droit sur l'hôte : il gère **un conteneur Samba** (`atoll-samba`, image servercontainers/samba « smbd-only »)
qu'il recrée à chaque changement, avec les dossiers choisis montés dedans. Réservé à l'administrateur, refusé en lecture seule, écrit au journal.

Garde-fous :
- le dossier doit exister sur le disque de l'hôte vu par Fichiers, hors zones système et secrets (`/etc`, `/var`, `/root`, `.ssh`…) ;
- les dossiers de secrets, les fichiers cachés et les clés ne sont jamais visibles dans un partage (`veto files`) ;
- le port 445 n'est publié que sur l'IP Tailscale ; le réseau local est une case à cocher explicite ;
- un partage « invité » (sans mot de passe) est toujours en lecture seule ;
- les mots de passe des comptes sont gardés dans la base d'Atoll (Samba les reçoit à la création du conteneur) et ne sont jamais renvoyés par l'API ni écrits dans le journal.

Pas vérifié sur un vrai serveur : le comportement exact de l'image Samba (voir ROADMAP.md).
"""
import asyncio
import fnmatch
import hashlib
import json
import os
import re
import secrets
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .docker_client import DockerClient, DockerUnavailable
from .files import HIDDEN_PREFIXES, SECRET_DIRS, SECRET_FILES, FileStore

IMAGE = "ghcr.io/servercontainers/samba:smbd-only-latest"
NAME = "atoll-samba"
LABEL = "atoll.netshare"
LABEL_CFG = "atoll.netshare.cfg"  # empreinte de la configuration : le conteneur est recréé quand elle ne correspond plus
UID_BASE = 20000  # uid des comptes : jamais celui du propriétaire des fichiers (1000, déjà pris sinon par « badyss »)
OWNER = "atoll"  # compte Samba qui possède les fichiers créés (même uid que le dossier sur l'hôte)
SHARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,30}$")
USER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")
PATH_RE = re.compile(r"^/[A-Za-z0-9._/ @+-]{1,300}$")  # ni « : » (Binds Docker) ni « ; » (config Samba)
RESERVED = {"root", "nobody", "guest", "admin", "administrator", "ipc", "print", "global", OWNER}
NO_SHARE = ("/etc", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/var", "/root", "/snap", "/opt", "/tmp", *HIDDEN_PREFIXES)
VETO = "/" + "/".join([*sorted(SECRET_DIRS), ".git", *SECRET_FILES]) + "/"  # Samba accepte les jokers * et ?


class ShareError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def check_password(pw: str) -> None:
    if not (8 <= len(pw) <= 64) or any(ord(c) < 32 or ord(c) == 127 for c in pw):
        raise ShareError(400, "Mot de passe : 8 à 64 caractères, sans caractère de contrôle")


class NetShares:
    def __init__(self, db_path: str, docker: DockerClient, files: FileStore | None, bind_ip: str):
        self.docker, self.files, self.bind_ip = docker, files, bind_ip
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        for sql in (
            "CREATE TABLE IF NOT EXISTS net_users (name TEXT PRIMARY KEY, pw TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS net_shares (name TEXT PRIMARY KEY, path TEXT NOT NULL, writable INTEGER NOT NULL, guest INTEGER NOT NULL, users TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS net_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        ):
            self._db.execute(sql)
        self._db.commit()
        self.job: dict | None = None  # {state: 'applying'|'error', step, error}
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._tried = None  # dernière configuration appliquée ou tentée : on ne réessaie pas seul en boucle

    @property
    def enabled(self) -> bool:
        return bool(self.files and self.files.host and self.bind_ip)

    # ---- données ----
    @property
    def lan(self) -> bool:
        row = self._db.execute("SELECT value FROM net_meta WHERE key = 'lan'").fetchone()
        return bool(row and row[0] == "1")

    def set_lan(self, on: bool) -> None:
        self._db.execute("INSERT INTO net_meta (key, value) VALUES ('lan', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", ("1" if on else "0",))
        self._db.commit()

    def users(self) -> list[str]:
        return [r[0] for r in self._db.execute("SELECT name FROM net_users ORDER BY name")]

    def shares(self) -> list[dict]:
        out = []
        for name, path, w, g, users in self._db.execute("SELECT name, path, writable, guest, users FROM net_shares ORDER BY name"):
            out.append({"name": name, "path": path, "writable": bool(w), "guest": bool(g), "users": [u for u in users.split(",") if u]})
        return out

    def set_user(self, name: str, pw: str) -> bool:
        """Crée ou change le mot de passe d'un compte ; vrai si le compte est nouveau."""
        if not USER_RE.match(name) or name in RESERVED:
            raise ShareError(400, "Nom de compte : lettres minuscules, chiffres, - et _ (commence par une lettre), hors noms réservés")
        check_password(pw)
        new = self._db.execute("SELECT 1 FROM net_users WHERE name = ?", (name,)).fetchone() is None
        self._db.execute("INSERT INTO net_users (name, pw) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET pw = excluded.pw", (name, pw))
        self._db.commit()
        return new

    def drop_user(self, name: str) -> None:
        if self._db.execute("DELETE FROM net_users WHERE name = ?", (name,)).rowcount == 0:
            raise ShareError(404, "Compte inconnu")
        for s in self.shares():
            if name in s["users"]:
                users = [u for u in s["users"] if u != name]
                if users or s["guest"]:
                    self._db.execute("UPDATE net_shares SET users = ? WHERE name = ?", (",".join(users), s["name"]))
                else:  # plus personne n'a accès : le partage est retiré plutôt que laissé ouvert ou inutilisable
                    self._db.execute("DELETE FROM net_shares WHERE name = ?", (s["name"],))
        self._db.commit()

    def check_path(self, path: str) -> str:
        """Chemin sur l'hôte : doit être un dossier existant, hors zones système, sans être lui-même un secret."""
        if not self.files or not self.files.host:
            raise ShareError(409, "Le disque du serveur n'est pas monté dans Atoll : impossible de choisir un dossier")
        path = "/" + path.strip().strip("/")
        if not PATH_RE.match(path) or ".." in path.split("/"):
            raise ShareError(400, "Chemin invalide (lettres, chiffres, espaces et . _ - @ + seulement)")
        if path == "/" or any(path == x or path.startswith(x + "/") for x in NO_SHARE):
            raise ShareError(403, "Ce dossier système ne peut pas être partagé")
        try:
            real = self.files.resolve(path)
        except HTTPException as e:
            raise ShareError(e.status_code, e.detail)
        parts = path.strip("/").split("/")
        if any(p in SECRET_DIRS for p in parts) or any(fnmatch.fnmatch(parts[-1], pat) for pat in SECRET_FILES):
            raise ShareError(403, "Ce dossier contient des secrets : non partageable")
        if not real.is_dir():
            raise ShareError(404, "Dossier introuvable sur le serveur")
        return path

    def save_share(self, name: str, path: str, writable: bool, guest: bool, users: list[str]) -> None:
        if not SHARE_RE.match(name) or name.lower() in RESERVED:
            raise ShareError(400, "Nom du partage : lettres, chiffres, - et _ (31 caractères au plus)")
        users = sorted(set(users))
        known = set(self.users())
        if any(u not in known for u in users):
            raise ShareError(400, "Compte inconnu : crée-le d'abord")
        if guest:
            writable, users = False, []  # sans mot de passe : lecture seule, toujours
        elif not users:
            raise ShareError(400, "Choisis au moins un compte, ou ouvre le partage aux invités (lecture seule)")
        path = self.check_path(path)
        self._db.execute(
            "INSERT INTO net_shares (name, path, writable, guest, users) VALUES (?, ?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
            "path = excluded.path, writable = excluded.writable, guest = excluded.guest, users = excluded.users",
            (name, path, int(writable), int(guest), ",".join(users)))
        self._db.commit()

    def drop_share(self, name: str) -> None:
        if self._db.execute("DELETE FROM net_shares WHERE name = ?", (name,)).rowcount == 0:
            raise ShareError(404, "Partage inconnu")
        self._db.commit()

    # ---- conteneur ----
    def owner_uid(self, shares: list[dict]) -> int:
        for s in shares:
            try:
                return os.stat(self.files.resolve(s["path"])).st_uid or 1000  # jamais root
            except (OSError, HTTPException):
                pass
        return 1000

    def body(self) -> dict:
        shares = self.shares()
        env = {"SAMBA_CONF_LOG_LEVEL": "1", "ACCOUNT_" + OWNER: secrets.token_urlsafe(24), "UID_" + OWNER: str(self.owner_uid(shares))}
        pw = dict(self._db.execute("SELECT name, pw FROM net_users"))
        used = {u for s in shares for u in s["users"]}
        for i, u in enumerate(sorted(used)):
            env["ACCOUNT_" + u] = pw[u]
            env["UID_" + u] = str(UID_BASE + i)
        binds = []
        for s in shares:
            sub = f"/shares/{s['name']}"
            binds.append(f"{s['path']}:{sub}" + ("" if s["writable"] else ":ro"))
            who = "guest ok = yes; guest only = yes" if s["guest"] else "guest ok = no; valid users = " + ", ".join(s["users"])
            env["SAMBA_VOLUME_CONFIG_" + s["name"]] = (
                f"[{s['name']}]; path = {sub}; browseable = yes; read only = {'no' if s['writable'] else 'yes'}; {who}; "
                f"force user = {OWNER}; force group = {OWNER}; veto files = {VETO}; hide dot files = yes; delete veto files = no")
        host_ip = "" if self.lan else self.bind_ip
        stable = [e for k, e in sorted(env.items()) if k != "ACCOUNT_" + OWNER]  # le mot de passe du propriétaire change à chaque création
        cfg = hashlib.sha256(json.dumps([stable, binds, host_ip, IMAGE]).encode()).hexdigest()[:16]
        return {
            "Image": IMAGE,
            "Env": [f"{k}={v}" for k, v in env.items()],
            "Labels": {LABEL: "1", LABEL_CFG: cfg, "homelab.group": "Apps", "homelab.description": "Partages réseau (SMB)", "homelab.icon": "folder"},
            "ExposedPorts": {"445/tcp": {}},
            "HostConfig": {
                "Binds": binds, "PortBindings": {"445/tcp": [{"HostIp": host_ip, "HostPort": "445"}]},
                "RestartPolicy": {"Name": "unless-stopped"}, "SecurityOpt": ["no-new-privileges:true"], "Privileged": False,
            },
        }

    async def container(self) -> dict | None:
        for c in await self.docker.list_containers():
            if f"/{NAME}" in c.get("Names", []):
                return c
        return None

    async def state(self) -> str:
        """« absent », « running », « stopped » : l'état du conteneur Samba."""
        try:
            c = await self.container()
        except DockerUnavailable:
            return "unknown"
        return "absent" if not c else "running" if c.get("State") == "running" else "stopped"

    async def sync(self) -> None:
        """Remet le conteneur d'aplomb s'il ne correspond pas à la base (mise à jour d'Atoll, conteneur supprimé) ; une tentative par configuration."""
        if self.job or not self.shares():
            return
        body = self.body()
        cfg = body["Labels"][LABEL_CFG]
        if self._tried == cfg:
            return
        try:
            c = await self.container()
        except DockerUnavailable:
            return
        self._tried = cfg
        if not (c and c.get("Labels", {}).get(LABEL_CFG) == cfg):
            self.apply_later()

    async def apply(self) -> None:
        """Recrée le conteneur Samba d'après la base (ou le retire s'il n'y a plus de partage). Une seule fois à la fois."""
        async with self._lock:
            self._tried = self.body()["Labels"][LABEL_CFG]
            self.job = {"state": "applying", "step": "Préparation", "error": None}
            try:
                old = await self.container()
                if old:
                    self.job["step"] = "Arrêt de l'ancien partage"
                    if old.get("State") == "running":
                        await self.docker.act(old["Id"], "stop")
                    await self.docker.remove(old["Id"])
                if self.shares():
                    self.job["step"] = "Téléchargement de Samba"
                    async for _ in self.docker.pull(IMAGE):
                        pass
                    self.job["step"] = "Démarrage"
                    cid = await self.docker.create(NAME, self.body())
                    await self.docker.act(cid, "start")
                self.job = None
            except DockerUnavailable as e:
                self.job = {"state": "error", "step": None, "error": (str(e)[:300] or "Docker a refusé")}
            except Exception as e:  # noqa: BLE001 — le travail de fond ne doit jamais mourir sans le dire
                self.job = {"state": "error", "step": None, "error": f"{type(e).__name__}: {e}"[:300]}

    def apply_later(self) -> None:
        t = asyncio.create_task(self.apply())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    def addresses(self, name: str) -> dict:
        ip = self.bind_ip
        return {"windows": f"\\\\{ip}\\{name}", "mac": f"smb://{ip}/{name}"}


# ---------- routes ----------

class ShareBody(BaseModel):
    name: str
    path: str
    writable: bool = False
    guest: bool = False
    users: list[str] = []


class UserBody(BaseModel):
    name: str
    password: str


class LanBody(BaseModel):
    lan: bool


class ConfirmBody(BaseModel):
    confirm: bool = False


def make_router(ns: NetShares, audit, actor_of, read_only: bool, guard) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403."""
    r = APIRouter(prefix="/api/netshare")

    async def change(request: Request, action: str, target: str, fn, detail: str = ""):
        who = guard(request)
        if read_only:
            await audit.record(who, action, target, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not ns.enabled:
            raise HTTPException(409, "Le disque du serveur ou l'IP Tailscale n'est pas configuré : partages indisponibles")
        try:
            fn()
        except ShareError as e:
            await audit.record(who, action, target, "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        await audit.record(who, action, target, "ok", detail)
        ns.apply_later()
        return {"applying": True}

    @r.get("")
    async def view(request: Request):
        guard(request)
        if ns.enabled:
            await ns.sync()
        shares = [{**s, **ns.addresses(s["name"])} for s in ns.shares()]
        return {"enabled": ns.enabled, "read_only": read_only, "lan": ns.lan, "bind_ip": ns.bind_ip, "image": IMAGE,
                "state": await ns.state() if ns.enabled else "absent", "job": ns.job, "users": ns.users(), "shares": shares}

    @r.put("/shares")
    async def put_share(body: ShareBody, request: Request):
        return await change(request, "netshare-share", body.name,
                            lambda: ns.save_share(body.name, body.path, body.writable, body.guest, body.users),
                            f"{body.path} ({'invité' if body.guest else 'comptes'}, {'écriture' if body.writable and not body.guest else 'lecture'})")

    @r.delete("/shares/{name}")
    async def del_share(name: str, request: Request, body: ConfirmBody | None = None):
        if not (body and body.confirm):
            guard(request)
            raise HTTPException(409, "confirmation_required")
        return await change(request, "netshare-unshare", name, lambda: ns.drop_share(name), "partage retiré, dossier intact")

    @r.put("/users")
    async def put_user(body: UserBody, request: Request):
        return await change(request, "netshare-user", body.name, lambda: ns.set_user(body.name, body.password), "mot de passe défini")

    @r.delete("/users/{name}")
    async def del_user(name: str, request: Request, body: ConfirmBody | None = None):
        if not (body and body.confirm):
            guard(request)
            raise HTTPException(409, "confirmation_required")
        return await change(request, "netshare-user-drop", name, lambda: ns.drop_user(name), "compte supprimé")

    @r.put("/lan")
    async def put_lan(body: LanBody, request: Request):
        return await change(request, "netshare-lan", "réseau local", lambda: ns.set_lan(body.lan),
                            "ouvert au réseau local" if body.lan else "limité au VPN")

    @r.post("/apply")
    async def reapply(request: Request):
        return await change(request, "netshare-apply", NAME, lambda: None, "conteneur recréé")

    return r
