"""Espace disque façon WinDirStat : ce qui prend le plus de place sous un dossier.

Lecture seule. Mêmes portées que Fichiers (invité : dossier partagé ; administrateur : disque de l'hôte) et mêmes zones
invisibles (/proc, secrets…). Un seul parcours à la fois (protège le serveur), résultat gardé 10 minutes.
"""
import asyncio
import heapq
import os
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

SCAN_LIMIT = 2_000_000   # entrées vues au plus par parcours
SCAN_SECONDS = 90.0      # au-delà, résultat partiel
TOP_FILES = 30
MAX_CHILDREN = 300
CACHE_TTL = 600.0
CACHE_MAX = 16


def scan(store, rel: str, limit: int = SCAN_LIMIT, seconds: float = SCAN_SECONDS) -> dict:
    """Taille de chaque élément de `rel` (sous-dossiers comptés en entier) et plus gros fichiers. Liens jamais suivis."""
    root = store.resolve(rel)
    if not root.is_dir():
        raise HTTPException(404, "Dossier introuvable")
    deadline = time.monotonic() + seconds
    seen = 0
    partial = False
    top: list[tuple[int, str]] = []  # tas des plus gros fichiers (taille, chemin)

    def note(size: int, p: str) -> None:
        if len(top) < TOP_FILES or size > top[0][0]:
            if store.hidden(Path(p)):  # un secret compte dans les totaux mais n'est jamais nommé
                return
            (heapq.heappush if len(top) < TOP_FILES else heapq.heapreplace)(top, (size, p))

    def tick() -> bool:
        """Compte une entrée ; faux (et résultat partiel) au-delà de la limite ou du délai."""
        nonlocal seen, partial
        seen += 1
        if seen > limit or (seen % 4096 == 0 and time.monotonic() > deadline):
            partial = True
        return not partial

    def walk(d: Path) -> tuple[int, int]:
        total = files = 0
        stack = [d]
        while stack and not partial:
            try:
                it = os.scandir(stack.pop())
            except OSError:
                continue
            with it:
                for e in it:
                    if not tick():
                        break
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if not store.hidden(Path(e.path)):
                                stack.append(Path(e.path))
                            continue
                        size = e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    total += size
                    files += 1
                    note(size, e.path)
        return total, files

    children = []
    try:
        entries = list(os.scandir(root))
    except PermissionError as e:
        raise HTTPException(403, "Accès refusé") from e
    for e in entries:
        if not tick():
            break
        p = Path(e.path)
        try:
            if e.is_symlink() or store.hidden(p):
                continue
            if e.is_dir(follow_symlinks=False):
                size, files = walk(p)
                children.append({"name": e.name, "path": store.rel(p), "dir": True, "size": size, "files": files})
            else:
                size = e.stat(follow_symlinks=False).st_size
                note(size, e.path)
                children.append({"name": e.name, "path": store.rel(p), "dir": False, "size": size, "files": 1})
        except OSError:
            continue
    children.sort(key=lambda c: -c["size"])
    try:
        du = shutil.disk_usage(root)
        disk = {"total": du.total, "used": du.used, "free": du.free}
    except OSError:
        disk = None
    here = store.rel(root)
    return {
        "path": here, "parent": None if not here else store.rel(root.parent), "scope": "host" if store.host else "share",
        "size": sum(c["size"] for c in children), "files": sum(c["files"] for c in children),
        "children": children[:MAX_CHILDREN], "more": max(0, len(children) - MAX_CHILDREN),
        "largest": [{"path": store.rel(Path(p)), "name": Path(p).name, "size": s} for s, p in sorted(top, reverse=True)],
        "disk": disk, "partial": partial, "scanned_at": int(time.time()),
    }


def make_router(scope) -> APIRouter:
    """`scope(request) -> (portée, acteur)` comme pour Fichiers."""
    r = APIRouter(prefix="/api/usage")
    lock = asyncio.Lock()
    cache: dict[tuple[str, str], tuple[float, dict]] = {}

    @r.get("")
    async def usage(request: Request, path: str = "", refresh: bool = False):
        store = scope(request)[0]
        key = ("host" if store.host else "share", store.rel(store.resolve(path)))
        hit = cache.get(key)
        if hit and not refresh and time.monotonic() - hit[0] < CACHE_TTL:
            return {**hit[1], "cached": True}
        async with lock:
            result = await asyncio.to_thread(scan, store, path)
        if len(cache) >= CACHE_MAX:
            cache.pop(min(cache, key=lambda k: cache[k][0]))
        cache[key] = (time.monotonic(), result)
        return {**result, "cached": False}

    return r
