"""Explorateur de fichiers, avec deux portées selon la session :

  invité         : le dossier partagé (FILES_ROOT), en lecture seule dès que la connexion est activée ;
  administrateur : tout le disque de l'hôte (FILES_HOST_ROOT, monté dans le conteneur), moins les secrets
                   (clés SSH, mots de passe, /proc…) ; l'écriture exige en plus FILES_HOST_WRITE=1 et un
                   volume monté en écriture, et reste interdite dans /etc, /boot, /usr, /var…

Tout chemin reçu est relatif à la racine de la portée et résolu (liens symboliques compris) :
rien de ce qui en sort n'est jamais lu ni écrit. Créer, renommer et supprimer sont réservés à l'administrateur,
inscrits au journal d'audit, et la suppression demande une confirmation.
"""
import errno
import fnmatch
import mimetypes
import os
import re
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .audit import Audit
from .auth import COOKIE, Auth

MAX_ENTRIES = 2000
TEXT_LIMIT = 200_000
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/bmp"}
TEXT_SUFFIXES = {".txt", ".md", ".log", ".json", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".env",
                 ".py", ".js", ".ts", ".svelte", ".html", ".css", ".sh", ".xml", ".csv", ".properties", ".cs", ".gd"}
# Aperçu en ligne : rien d'actif (le SVG et le HTML ne sont servis qu'en téléchargement).
SAFE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}
_BAD_NAME = re.compile(r"[\x00-\x1f/\\]")

# Portée « disque entier » : ce qui n'est jamais montré, ni lu, ni écrit.
HIDDEN_PREFIXES = ("/proc", "/sys", "/dev", "/run", "/var/run", "/var/lib/docker", "/var/lib/containerd")
SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".kube", ".docker", ".password-store"}
SECRET_FILES = (".env", ".env.*", "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx",
                ".netrc", ".git-credentials", ".pgpass", "shadow*", "gshadow*", "ssh_host_*", "authorized_keys", "homelab.db*")
# Visibles en lecture, jamais modifiables depuis l'app.
WRITE_PROTECTED = ("/etc", "/boot", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/var", "/root", "/snap", "/opt")
MIN_DEPTH = 3  # on ne supprime ni ne renomme « /home », « /srv/partage »… seulement ce qui est au-dessous


class FileStore:
    def __init__(self, root: str, writable: bool = True, max_upload: int = 500 * 1024**2, host: bool = False,
                 deny: tuple[str, ...] = (), share_path: str = ""):
        self.root = Path(root).resolve()
        self.writable = writable
        self.max_upload = max_upload
        self.host = host  # portée « disque entier » : règles de secrets et zones protégées
        self.deny = tuple(d.rstrip("/") for d in deny if d.startswith("/"))
        self.share_path = share_path.rstrip("/")  # où se trouve le dossier partagé sur l'hôte (raccourci)

    # -- règles de la portée « disque entier » --
    def host_path(self, p: Path) -> str:
        r = p.relative_to(self.root).as_posix()
        return "/" if r == "." else "/" + r

    def hidden(self, p: Path) -> bool:
        if not self.host:
            return False
        hp = self.host_path(p)
        if any(hp == x or hp.startswith(x + "/") for x in HIDDEN_PREFIXES + self.deny):
            return True
        parts = hp.strip("/").split("/")
        return any(c in SECRET_DIRS for c in parts) or any(fnmatch.fnmatch(parts[-1], pat) for pat in SECRET_FILES if parts[-1])

    def write_zone(self, p: Path) -> bool:
        """Vrai si l'on peut écrire à cet endroit (en plus de self.writable)."""
        if not self.writable:
            return False
        if not self.host:
            return True
        hp = self.host_path(p)
        return not any(hp == x or hp.startswith(x + "/") for x in WRITE_PROTECTED)

    def resolve(self, rel: str) -> Path:
        if "\x00" in rel:
            raise HTTPException(400, "Chemin invalide")
        p = (self.root / rel.lstrip("/\\")).resolve()
        if p != self.root and self.root not in p.parents:
            raise HTTPException(403, "Chemin hors de la zone autorisée")
        if self.hidden(p):
            raise HTTPException(403, "Zone protégée")
        return p

    def places(self) -> list[dict]:
        out = []
        if self.host:
            out.append({"name": "Disque", "path": ""})
            if self.share_path and (self.root / self.share_path.lstrip("/")).is_dir():
                out.append({"name": "Dossier partagé", "path": self.share_path.strip("/")})
            home = self.root / "home"
            if home.is_dir():
                out += [{"name": e.name, "path": f"home/{e.name}"} for e in sorted(os.scandir(home), key=lambda e: e.name.casefold())
                        if e.is_dir() and not e.name.startswith(".")][:8]
            out += [{"name": f"/{b}", "path": b} for b in ("srv", "mnt", "media") if (self.root / b).is_dir()]
        else:
            out.append({"name": "Dossier partagé", "path": ""})
            out += [{"name": e.name, "path": e.name} for e in sorted(os.scandir(self.root), key=lambda e: e.name.casefold())
                    if e.is_dir() and not e.name.startswith(".")][:12]
        return out

    def rel(self, p: Path) -> str:
        r = p.relative_to(self.root).as_posix()
        return "" if r == "." else r

    @staticmethod
    def kind_of(p: Path) -> tuple[str | None, str | None]:
        mime = mimetypes.guess_type(p.name)[0]
        if mime in IMAGE_TYPES:
            return mime, "image"
        if p.suffix.lower() in TEXT_SUFFIXES or (mime or "").startswith("text/"):
            return mime, "text"
        return mime, None

    def listing(self, rel: str) -> dict:
        d = self.resolve(rel)
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        entries = []
        try:
            for e in os.scandir(d):
                try:
                    st = e.stat()  # suit les liens : une cible hors racine est écartée plus bas
                    target = Path(e.path).resolve()
                except OSError:
                    continue
                if (target != self.root and self.root not in target.parents) or self.hidden(target):
                    continue
                is_dir = e.is_dir()
                mime, preview = (None, None) if is_dir else self.kind_of(Path(e.name))
                entries.append({
                    "name": e.name, "dir": is_dir, "size": None if is_dir else st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                    "mime": mime, "preview": preview,
                })
                if len(entries) >= MAX_ENTRIES:
                    break
        except PermissionError as e:
            raise HTTPException(403, "Accès refusé") from e
        entries.sort(key=lambda x: (not x["dir"], x["name"].casefold()))
        here = self.rel(d)
        return {"path": here, "parent": None if not here else self.rel(d.parent), "entries": entries,
                "truncated": len(entries) >= MAX_ENTRIES, "writable": self.write_zone(d),
                "scope": "host" if self.host else "share", "root_name": "Disque" if self.host else "Partage",
                "places": self.places()}

    def file(self, rel: str) -> Path:
        p = self.resolve(rel)
        if not p.is_file():
            raise HTTPException(404, "Fichier introuvable")
        return p

    def text(self, rel: str) -> dict:
        p = self.file(rel)
        with open(p, "rb") as f:
            raw = f.read(TEXT_LIMIT + 1)
        if b"\x00" in raw[:4096]:
            raise HTTPException(415, "Fichier binaire")
        return {"name": p.name, "text": raw[:TEXT_LIMIT].decode("utf-8", "replace"),
                "truncated": len(raw) > TEXT_LIMIT}

    def safe_name(self, name: str) -> str:
        name = name.strip()
        if not name or name in (".", "..") or _BAD_NAME.search(name) or len(name.encode()) > 255:
            raise HTTPException(400, "Nom de fichier invalide")
        return name

    def free_name(self, d: Path, name: str) -> str:
        if not (d / name).exists():
            return name
        stem, dot, ext = name.rpartition(".") if "." in name.strip(".") else (name, "", "")
        for i in range(1, 1000):
            cand = f"{stem} ({i}){dot}{ext}"
            if not (d / cand).exists():
                return cand
        raise HTTPException(409, "Trop de fichiers du même nom")


class NameBody(BaseModel):
    path: str
    name: str


class MoveBody(BaseModel):
    path: str  # élément à déplacer
    dest: str  # dossier de destination


class DeleteBody(BaseModel):
    path: str
    recursive: bool = False
    confirm: bool = False


def make_router(guest: FileStore, admin: FileStore, auth: Auth, audit: Audit, actor_of) -> APIRouter:
    r = APIRouter(prefix="/api/files")

    def scope(request: Request) -> tuple[FileStore, str]:
        """(portée, nom de l'acteur) selon la session ; sans session valide : invité."""
        s = auth.who(request.cookies.get(COOKIE))
        return (admin, s[0]) if s and s[1] == "admin" else (guest, actor_of(request))

    @r.get("")
    def listing(request: Request, path: str = ""):
        return scope(request)[0].listing(path)

    @r.get("/content")
    def content(request: Request, path: str, download: bool = False):
        store = scope(request)[0]
        p = store.file(path)
        mime, preview = store.kind_of(p)
        inline = preview == "image" and not download
        return FileResponse(p, media_type=mime if inline else "application/octet-stream", filename=p.name,
                            content_disposition_type="inline" if inline else "attachment", headers=SAFE_HEADERS)

    @r.get("/text")
    def text(request: Request, path: str):
        return scope(request)[0].text(path)

    async def refuse(who, action, target, detail, status=403):
        await audit.record(who, action, target, "refused", detail)
        raise HTTPException(status, detail)

    def writable_dir(store: FileStore, d: Path):
        if not store.write_zone(d):
            return "Écriture impossible ici : " + ("zone protégée du système" if store.writable else "lecture seule")
        return None

    @r.put("/upload")
    async def upload(request: Request, path: str, name: str):
        store, who = scope(request)
        d = store.resolve(path)
        if msg := writable_dir(store, d):
            await refuse(who, "upload", f"{path}/{name}", msg)
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        name = store.safe_name(name)
        if store.hidden(d / name):
            await refuse(who, "upload", f"{path}/{name}", "Nom réservé")
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > store.max_upload:
            await refuse(who, "upload", f"{path}/{name}", "Fichier trop gros", 413)
        tmp = d / f".upload-{secrets.token_hex(6)}"
        size = 0
        try:
            with open(tmp, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > store.max_upload:
                        raise HTTPException(413, "Fichier trop gros")
                    out.write(chunk)
            final = store.free_name(d, name)
            os.replace(tmp, d / final)
        except HTTPException as e:
            tmp.unlink(missing_ok=True)
            await audit.record(who, "upload", f"{path}/{name}", "refused", e.detail)
            raise
        except OSError as e:
            tmp.unlink(missing_ok=True)
            await audit.record(who, "upload", f"{path}/{name}", "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "upload", store.rel(d / final), "ok", f"{size} octets")
        return {"name": final, "size": size}

    @r.post("/mkdir", status_code=201)
    async def mkdir(body: NameBody, request: Request):
        store, who = scope(request)
        d = store.resolve(body.path)
        name = store.safe_name(body.name)
        target = f"{store.rel(d)}/{name}".lstrip("/")
        if msg := writable_dir(store, d):
            await refuse(who, "mkdir", target, msg)
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        if store.hidden(d / name):
            await refuse(who, "mkdir", target, "Nom réservé")
        try:
            (d / name).mkdir()
        except FileExistsError:
            raise HTTPException(409, "Un élément porte déjà ce nom")
        except OSError as e:
            await audit.record(who, "mkdir", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "mkdir", target, "ok")
        return {"name": name}

    def entry(store: FileStore, path: str) -> Path:
        p = store.resolve(path)
        if p == store.root or not os.path.lexists(p):
            raise HTTPException(404, "Élément introuvable")
        return p

    def deep_enough(store: FileStore, p: Path) -> bool:
        return not store.host or len(p.relative_to(store.root).parts) >= MIN_DEPTH

    @r.post("/rename")
    async def rename(body: NameBody, request: Request):
        store, who = scope(request)
        p = entry(store, body.path)
        name = store.safe_name(body.name)
        target = store.rel(p)
        if msg := writable_dir(store, p.parent):
            await refuse(who, "rename", target, msg)
        if not deep_enough(store, p) or store.hidden(p.parent / name):
            await refuse(who, "rename", target, "Cet élément ne peut pas être renommé")
        if (p.parent / name).exists():
            raise HTTPException(409, "Un élément porte déjà ce nom")
        try:
            os.rename(p, p.parent / name)
        except OSError as e:
            await audit.record(who, "rename", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "rename", target, "ok", f"→ {name}")
        return {"name": name}

    @r.post("/move")
    async def move(body: MoveBody, request: Request):
        """Déplace un élément dans un autre dossier (jamais d'écrasement : 409 si le nom existe déjà)."""
        store, who = scope(request)
        p = entry(store, body.path)
        d = store.resolve(body.dest)
        target = store.rel(p)
        if msg := writable_dir(store, p.parent) or writable_dir(store, d):
            await refuse(who, "move", target, msg)
        if not deep_enough(store, p) or store.hidden(d / p.name):
            await refuse(who, "move", target, "Cet élément ne peut pas être déplacé")
        if not d.is_dir():
            raise HTTPException(404, "Dossier de destination introuvable")
        if d == p or p in d.parents:
            raise HTTPException(400, "Impossible de déplacer un dossier dans lui-même")
        if d == p.parent:
            raise HTTPException(400, "L'élément est déjà dans ce dossier")
        if os.path.lexists(d / p.name):
            raise HTTPException(409, "Un élément porte déjà ce nom dans le dossier de destination")
        try:
            shutil.move(str(p), str(d / p.name))
        except OSError as e:
            await audit.record(who, "move", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "move", target, "ok", f"→ {store.rel(d) or '/'}")
        return {"name": p.name}

    @r.post("/delete")
    async def delete(body: DeleteBody, request: Request):
        store, who = scope(request)
        p = entry(store, body.path)
        target = store.rel(p)
        if msg := writable_dir(store, p.parent):
            await refuse(who, "delete", target, msg)
        if not deep_enough(store, p):
            await refuse(who, "delete", target, "Cet élément ne peut pas être supprimé")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        try:
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif body.recursive:
                shutil.rmtree(p)
            else:
                p.rmdir()  # refuse un dossier non vide
        except OSError as e:
            if e.errno == errno.ENOTEMPTY:
                await audit.record(who, "delete", target, "refused", "dossier non vide")
                raise HTTPException(409, "Le dossier n'est pas vide")
            await audit.record(who, "delete", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "delete", target, "ok", "récursif" if body.recursive else "")
        return {"deleted": True}

    return r


def _os_error(e: OSError) -> tuple[int, str]:
    if e.errno == errno.EROFS:
        return 403, "Le disque est monté en lecture seule."
    if e.errno in (errno.EACCES, errno.EPERM):
        return 403, "Droits insuffisants pour cette opération."
    if e.errno == errno.ENOSPC:
        return 507, "Plus de place sur le disque."
    return 500, "Opération impossible."
