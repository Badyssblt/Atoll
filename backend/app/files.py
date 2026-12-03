"""Explorateur du dossier partagé : lecture, aperçu, téléchargement, envoi.

Tout chemin reçu est relatif à la racine et résolu (liens symboliques compris) :
rien de ce qui sort de la racine n'est jamais lu ni écrit. Pas de suppression ni de renommage.
"""
import mimetypes
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from .audit import Audit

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


class FileStore:
    def __init__(self, root: str, writable: bool = True, max_upload: int = 500 * 1024**2):
        self.root = Path(root).resolve()
        self.writable = writable
        self.max_upload = max_upload

    def resolve(self, rel: str) -> Path:
        if "\x00" in rel:
            raise HTTPException(400, "Chemin invalide")
        p = (self.root / rel.lstrip("/\\")).resolve()
        if p != self.root and self.root not in p.parents:
            raise HTTPException(403, "Chemin hors du dossier partagé")
        return p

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
                if target != self.root and self.root not in target.parents:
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
        return {"path": here, "parent": None if not here else self.rel(d.parent),
                "entries": entries, "truncated": len(entries) >= MAX_ENTRIES, "writable": self.writable}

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


def make_router(store: FileStore, audit: Audit, actor_of) -> APIRouter:
    r = APIRouter(prefix="/api/files")

    @r.get("")
    def listing(path: str = ""):
        return store.listing(path)

    @r.get("/content")
    def content(path: str, download: bool = False):
        p = store.file(path)
        mime, preview = store.kind_of(p)
        inline = preview == "image" and not download
        return FileResponse(p, media_type=mime if inline else "application/octet-stream", filename=p.name,
                            content_disposition_type="inline" if inline else "attachment", headers=SAFE_HEADERS)

    @r.get("/text")
    def text(path: str):
        return store.text(path)

    @r.put("/upload")
    async def upload(request: Request, path: str, name: str):
        who = actor_of(request)
        if not store.writable:
            await audit.record(who, "upload", f"{path}/{name}", "refused", "dossier en lecture seule")
            raise HTTPException(403, "Envoi désactivé")
        d = store.resolve(path)
        if not d.is_dir():
            raise HTTPException(404, "Dossier introuvable")
        name = store.safe_name(name)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > store.max_upload:
            await audit.record(who, "upload", f"{path}/{name}", "refused", "trop gros")
            raise HTTPException(413, "Fichier trop gros")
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
            raise HTTPException(500, "Écriture impossible") from e
        await audit.record(who, "upload", store.rel(d / final), "ok", f"{size} octets")
        return {"name": final, "size": size}

    return r
