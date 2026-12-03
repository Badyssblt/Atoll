"""Explorateur de fichiers, avec deux portées selon la session :

  invité         : le dossier partagé (FILES_ROOT), en lecture seule dès que la connexion est activée ;
  administrateur : tout le disque de l'hôte (FILES_HOST_ROOT, monté dans le conteneur), moins les secrets
                   (clés SSH, mots de passe, /proc…) ; l'écriture exige en plus FILES_HOST_WRITE=1 et un
                   volume monté en écriture, et reste interdite dans /etc, /boot, /usr, /var…

Tout chemin reçu est relatif à la racine de la portée et résolu (liens symboliques compris) :
rien de ce qui en sort n'est jamais lu ni écrit. Créer, renommer et supprimer sont réservés à l'administrateur,
inscrits au journal d'audit, et la suppression demande une confirmation.
"""
import asyncio
import errno
import fnmatch
import mimetypes
import os
import re
import secrets
import shutil
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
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
ZIP_MAX_BYTES = 4 * 1024**3   # taille cumulée maximale d'une archive créée ou extraite
ZIP_MAX_FILES = 50_000
SEARCH_MAX = 300
SEARCH_SECONDS = 3.0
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


class PathsBody(BaseModel):
    paths: list[str]
    name: str | None = None


class PathBody(BaseModel):
    path: str


class CopyBody(BaseModel):
    path: str
    dest: str


class DeleteBody(BaseModel):
    path: str
    recursive: bool = False
    confirm: bool = False


def _zip_paths(store: "FileStore", items: list[Path], out_path: Path, exclude: tuple[Path, ...] = (),
               max_bytes: int | None = None, max_files: int | None = None) -> int:
    """Écrit un zip des éléments (dossiers parcourus en entier). Secrets, zones protégées et liens symboliques sont
    écartés ; refuse au-delà de ZIP_MAX_BYTES / ZIP_MAX_FILES. Renvoie le nombre de fichiers archivés."""
    max_bytes = ZIP_MAX_BYTES if max_bytes is None else max_bytes  # lus à l'appel (limites modifiables dans les tests)
    max_files = ZIP_MAX_FILES if max_files is None else max_files
    total = count = 0
    skip = lambda q: any(q == x or x in q.parents for x in exclude)  # noqa: E731 — ex. le dossier de destination d'une sauvegarde
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        def add(fp: Path, arc: str):
            nonlocal total, count
            try:
                size = fp.stat().st_size
                total += size
                count += 1
                if total > max_bytes or count > max_files:
                    raise HTTPException(413, "Archive trop volumineuse")
                z.write(fp, arc)
            except (PermissionError, FileNotFoundError):
                count -= 1  # illisible : on passe
        for it in items:
            if it.is_symlink() or skip(it):
                continue
            if it.is_file():
                add(it, it.name)
            elif it.is_dir():
                z.writestr(zipfile.ZipInfo(it.name + "/"), "")
                for dp, dns, fns in os.walk(it):
                    here = Path(dp)
                    dns[:] = [d for d in dns if not (here / d).is_symlink() and not store.hidden(here / d) and not skip(here / d)]
                    rel = here.relative_to(it.parent).as_posix()
                    if here != it and not dns and not fns:
                        z.writestr(zipfile.ZipInfo(rel + "/"), "")
                    for f in fns:
                        fp = here / f
                        if fp.is_symlink() or store.hidden(fp) or skip(fp) or not fp.is_file():
                            continue
                        add(fp, fp.relative_to(it.parent).as_posix())
    return count


def _extract_zip(store: "FileStore", archive: Path, dest: Path, max_bytes: int | None = None,
                 max_files: int | None = None) -> tuple[int, int]:
    """Extrait `archive` dans `dest` (créé ici). Protégé contre les chemins évadés (« ../ », absolus), les liens
    symboliques, les secrets et les bombes (taille réelle comptée à l'écriture). Renvoie (fichiers, ignorés)."""
    max_bytes = ZIP_MAX_BYTES if max_bytes is None else max_bytes
    max_files = ZIP_MAX_FILES if max_files is None else max_files
    count = skipped = total = 0
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if len(infos) > max_files or sum(i.file_size for i in infos) > max_bytes:
            raise HTTPException(413, "Archive trop volumineuse")
        dest.mkdir()
        try:
            for i in infos:
                parts = PurePosixPath(i.filename).parts
                if (not parts or i.filename.startswith("/") or "\\" in i.filename or ".." in parts
                        or any(_BAD_NAME.search(x) for x in parts)):
                    skipped += 1
                    continue
                if (i.external_attr >> 16) & 0o170000 == 0o120000:  # lien symbolique
                    skipped += 1
                    continue
                target = dest.joinpath(*parts)
                if store.hidden(target):
                    skipped += 1
                    continue
                if i.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(target, "wb") as out:
                    while chunk := src.read(1 << 20):
                        total += len(chunk)
                        if total > max_bytes:
                            raise HTTPException(413, "Archive trop volumineuse")
                        out.write(chunk)
                count += 1
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
    return count, skipped


def make_scope(guest: "FileStore", admin: "FileStore", auth: Auth, actor_of):
    """Renvoie `scope(request) -> (portée, acteur)` : l'administrateur voit le disque de l'hôte, sinon invité."""
    def scope(request: Request) -> tuple["FileStore", str]:
        s = auth.who(request.cookies.get(COOKIE))
        return (admin, s[0]) if s and s[1] == "admin" else (guest, actor_of(request))
    return scope


def make_admin_scope(scope, auth: Auth):
    """Comme `scope`, mais refuse tout ce qui n'est pas l'administrateur (ou tout le monde si la connexion est désactivée)."""
    def admin_scope(request: Request) -> tuple["FileStore", str]:
        if auth.enabled:
            s = auth.who(request.cookies.get(COOKIE))
            if not (s and s[1] == "admin"):
                raise HTTPException(403, "Réservé à l'administrateur")
        return scope(request)
    return admin_scope


def make_router(guest: FileStore, admin: FileStore, auth: Auth, audit: Audit, actor_of, trash=None) -> APIRouter:
    r = APIRouter(prefix="/api/files")
    scope = make_scope(guest, admin, auth, actor_of)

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

    @r.post("/newfile", status_code=201)
    async def newfile(body: NameBody, request: Request):
        store, who = scope(request)
        d = store.resolve(body.path)
        name = store.safe_name(body.name)
        target = f"{store.rel(d)}/{name}".lstrip("/")
        if msg := writable_dir(store, d):
            await refuse(who, "newfile", target, msg)
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        if store.hidden(d / name):
            await refuse(who, "newfile", target, "Nom réservé")
        try:
            with open(d / name, "x"):
                pass
        except FileExistsError:
            raise HTTPException(409, "Un élément porte déjà ce nom")
        except OSError as e:
            await audit.record(who, "newfile", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "newfile", target, "ok")
        return {"name": name}

    @r.post("/copy", status_code=201)
    async def copy(body: CopyBody, request: Request):
        """Copie (ou duplique) un élément dans un dossier ; en cas de nom pris, « nom (1) ». Secrets non copiés."""
        store, who = scope(request)
        p = entry(store, body.path)
        d = store.resolve(body.dest)
        target = store.rel(p)
        if msg := writable_dir(store, d):
            await refuse(who, "copy", target, msg)
        if not d.is_dir():
            raise HTTPException(404, "Dossier de destination introuvable")
        if p.is_dir() and (d == p or p in d.parents):
            raise HTTPException(400, "Impossible de copier un dossier dans lui-même")
        name = store.free_name(d, p.name)
        if store.hidden(d / name):
            await refuse(who, "copy", target, "Nom réservé")

        def work():
            if p.is_dir() and not p.is_symlink():
                shutil.copytree(p, d / name, symlinks=True, ignore=lambda dp, names: [n for n in names if store.hidden(Path(dp) / n)])
            else:
                shutil.copy2(p, d / name, follow_symlinks=False)
        try:
            await asyncio.to_thread(work)
        except OSError as e:
            await audit.record(who, "copy", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "copy", target, "ok", f"→ {store.rel(d / name)}")
        return {"name": name}

    @r.post("/compress", status_code=201)
    async def compress(body: PathsBody, request: Request):
        """Archive un ou plusieurs éléments d'un même dossier en .zip, à côté d'eux."""
        store, who = scope(request)
        if not body.paths or len(body.paths) > 500:
            raise HTTPException(400, "Sélection invalide")
        items = [entry(store, x) for x in body.paths]
        parent = items[0].parent
        if any(i.parent != parent for i in items):
            raise HTTPException(400, "Les éléments doivent être dans le même dossier")
        target = store.rel(items[0])
        if msg := writable_dir(store, parent):
            await refuse(who, "compress", target, msg)
        base = store.safe_name(body.name) if body.name else (items[0].name if len(items) == 1 else "Archive")
        if not base.lower().endswith(".zip"):
            base += ".zip"
        name = store.free_name(parent, base)
        if store.hidden(parent / name):
            await refuse(who, "compress", target, "Nom réservé")
        tmp = parent / f".zip-{secrets.token_hex(6)}"
        try:
            count = await asyncio.to_thread(_zip_paths, store, items, tmp)
            os.replace(tmp, parent / name)
        except HTTPException as e:
            tmp.unlink(missing_ok=True)
            await audit.record(who, "compress", target, "refused", e.detail)
            raise
        except OSError as e:
            tmp.unlink(missing_ok=True)
            await audit.record(who, "compress", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "compress", target, "ok", f"{len(items)} élément(s), {count} fichier(s) → {name}")
        return {"name": name, "files": count}

    @r.post("/extract", status_code=201)
    async def extract(body: PathBody, request: Request):
        """Extrait une archive .zip dans un dossier du même nom, à côté d'elle."""
        store, who = scope(request)
        p = entry(store, body.path)
        target = store.rel(p)
        if msg := writable_dir(store, p.parent):
            await refuse(who, "extract", target, msg)
        if not p.is_file() or p.suffix.lower() != ".zip":
            raise HTTPException(400, "Seules les archives .zip peuvent être extraites")
        name = store.free_name(p.parent, p.stem or "Archive")
        if store.hidden(p.parent / name):
            await refuse(who, "extract", target, "Nom réservé")
        try:
            count, skipped = await asyncio.to_thread(_extract_zip, store, p, p.parent / name)
        except zipfile.BadZipFile:
            raise HTTPException(400, "Archive illisible ou corrompue")
        except HTTPException as e:
            await audit.record(who, "extract", target, "refused", e.detail)
            raise
        except OSError as e:
            await audit.record(who, "extract", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "extract", target, "ok", f"{count} fichier(s) → {name}" + (f", {skipped} ignoré(s)" if skipped else ""))
        return {"name": name, "files": count, "skipped": skipped}

    @r.get("/download-zip")
    async def download_zip(request: Request, path: str):
        """Télécharge un dossier (ou un fichier) en .zip."""
        store, who = scope(request)
        p = entry(store, path)
        fd, tmp = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            await asyncio.to_thread(_zip_paths, store, [p], Path(tmp))
        except BaseException:
            os.unlink(tmp)
            raise
        await audit.record(who, "download-zip", store.rel(p), "ok")
        return FileResponse(tmp, media_type="application/zip", filename=f"{p.name}.zip", headers=SAFE_HEADERS,
                            background=BackgroundTask(os.unlink, tmp))

    @r.get("/search")
    async def search(request: Request, path: str = "", q: str = ""):
        """Recherche par nom dans un dossier et ses sous-dossiers (insensible à la casse, 300 résultats, 3 s)."""
        store = scope(request)[0]
        d = store.resolve(path)
        q = q.strip().casefold()
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        if not q or len(q) > 100:
            raise HTTPException(400, "Recherche invalide")

        def work():
            out, truncated, t0 = [], False, time.monotonic()
            for dp, dns, fns in os.walk(d):
                here = Path(dp)
                dns[:] = [x for x in dns if not (here / x).is_symlink() and not store.hidden(here / x)]
                for n, is_dir in [(x, True) for x in dns] + [(x, False) for x in fns]:
                    if q not in n.casefold():
                        continue
                    fp = here / n
                    if store.hidden(fp):
                        continue
                    try:
                        st = fp.stat()
                    except OSError:
                        continue
                    mime, preview = (None, None) if is_dir else store.kind_of(Path(n))
                    out.append({"name": n, "dir": is_dir, "parent": store.rel(here), "size": None if is_dir else st.st_size,
                                "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                                "mime": mime, "preview": preview})
                    if len(out) >= SEARCH_MAX:
                        return out, True
                if time.monotonic() - t0 > SEARCH_SECONDS:
                    return out, True
            return out, truncated
        results, truncated = await asyncio.to_thread(work)
        results.sort(key=lambda x: (not x["dir"], x["name"].casefold()))
        return {"results": results, "truncated": truncated}

    @r.post("/trash")
    async def trash_item(body: PathBody, request: Request):
        """Place un élément dans la corbeille (récupérable pendant TRASH_DAYS jours), au lieu de le supprimer."""
        if trash is None:
            raise HTTPException(404, "Corbeille désactivée")
        store, who = scope(request)
        p = entry(store, body.path)
        target = store.rel(p)
        if msg := writable_dir(store, p.parent):
            await refuse(who, "trash", target, msg)
        if not deep_enough(store, p):
            await refuse(who, "trash", target, "Cet élément ne peut pas être supprimé")
        try:
            item = await asyncio.to_thread(trash.put, store, p, who)
        except OSError as e:
            await audit.record(who, "trash", target, "failed", str(e)[:200])
            raise HTTPException(*_os_error(e)) from e
        await audit.record(who, "trash", target, "ok", item["id"])
        return {"id": item["id"], "name": p.name}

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
