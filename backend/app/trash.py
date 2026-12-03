"""Corbeille : la suppression récupérable.

Un élément « supprimé » est déplacé dans TRASH_DIR/<id>/<nom> et noté dans SQLite (chemin d'origine, date, taille).
On peut le restaurer (à sa place d'origine, sans jamais écraser : « nom (1) » si le nom est repris), le supprimer
définitivement ou vider la corbeille ; ce qui a plus de TRASH_DAYS jours est purgé automatiquement.

Une corbeille par portée (« host » = disque de l'hôte, « share » = dossier partagé). Elle n'existe que pour une portée
inscriptible : un invité en lecture seule ne voit ni ne touche rien. Le dossier de la corbeille est dans le volume de
données d'Atoll (à côté de la base) : un élément venant d'un autre disque est copié, pas renommé.
"""
import asyncio
import os
import secrets
import shutil
import sqlite3
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

SCHEMA = """CREATE TABLE IF NOT EXISTS trash (
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, orig TEXT NOT NULL, name TEXT NOT NULL,
  is_dir INTEGER NOT NULL, size INTEGER NOT NULL, deleted_at REAL NOT NULL, actor TEXT NOT NULL)"""
SIZE_WALK_LIMIT = 200_000  # fichiers comptés au plus pour afficher une taille


def tree_size(p: Path) -> int:
    """Taille d'un fichier ou d'un dossier (liens non suivis, comptage plafonné)."""
    if p.is_symlink() or p.is_file():
        try:
            return p.lstat().st_size
        except OSError:
            return 0
    total = seen = 0
    for dp, _, fns in os.walk(p):
        for f in fns:
            seen += 1
            if seen > SIZE_WALK_LIMIT:
                return total
            try:
                total += (Path(dp) / f).lstat().st_size
            except OSError:
                pass
    return total


class Trash:
    def __init__(self, db_path: str, directory: str, days: int = 30):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.days = days
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()

    @staticmethod
    def scope_of(store) -> str:
        return "host" if store.host else "share"

    # -- écriture --
    def put(self, store, p: Path, actor: str) -> dict:
        tid = secrets.token_hex(8)
        slot = self.dir / tid
        slot.mkdir()
        is_dir = p.is_dir() and not p.is_symlink()
        size = tree_size(p)
        orig = store.rel(p)
        try:
            shutil.move(str(p), str(slot / p.name))
        except BaseException:
            shutil.rmtree(slot, ignore_errors=True)
            raise
        row = (tid, self.scope_of(store), orig, p.name, int(is_dir), size, time.time(), actor)
        self._db.execute("INSERT INTO trash VALUES (?,?,?,?,?,?,?,?)", row)
        self._db.commit()
        return {"id": tid}

    def items(self, scope: str) -> list[dict]:
        cur = self._db.execute("SELECT id, orig, name, is_dir, size, deleted_at, actor FROM trash WHERE scope = ? ORDER BY deleted_at DESC", (scope,))
        keys = ("id", "orig", "name", "dir", "size", "deleted_at", "actor")
        out = []
        for r in cur.fetchall():
            d = dict(zip(keys, r))
            d["dir"] = bool(d["dir"])
            d["parent"] = d["orig"].rpartition("/")[0]
            out.append(d)
        return out

    def get(self, tid: str, scope: str) -> dict:
        for it in self.items(scope):
            if it["id"] == tid:
                return it
        raise HTTPException(404, "Élément introuvable dans la corbeille")

    def _drop(self, tid: str) -> None:
        shutil.rmtree(self.dir / tid, ignore_errors=True)
        self._db.execute("DELETE FROM trash WHERE id = ?", (tid,))
        self._db.commit()

    def restore(self, store, tid: str, parent: Path) -> str:
        """Remet l'élément dans `parent` (créé si besoin) ; renvoie son nouveau chemin relatif."""
        it = self.get(tid, self.scope_of(store))
        src = self.dir / tid / it["name"]
        if not os.path.lexists(src):
            self._drop(tid)
            raise HTTPException(404, "Le contenu de cet élément a disparu de la corbeille")
        parent.mkdir(parents=True, exist_ok=True)
        name = store.free_name(parent, it["name"])
        shutil.move(str(src), str(parent / name))
        self._drop(tid)
        return store.rel(parent / name)

    def delete(self, tid: str, scope: str) -> None:
        self.get(tid, scope)
        self._drop(tid)

    def empty(self, scope: str) -> int:
        ids = [i["id"] for i in self.items(scope)]
        for tid in ids:
            self._drop(tid)
        return len(ids)

    def purge_old(self, now: float | None = None) -> int:
        limit = (now or time.time()) - self.days * 86400
        ids = [r[0] for r in self._db.execute("SELECT id FROM trash WHERE deleted_at < ?", (limit,)).fetchall()]
        for tid in ids:
            self._drop(tid)
        return len(ids)

    def close(self) -> None:
        self._db.close()


class ConfirmBody(BaseModel):
    confirm: bool = False


def make_router(trash: Trash, scope, audit, read_only: bool) -> APIRouter:
    r = APIRouter(prefix="/api/trash")

    def mine(request: Request):
        store, who = scope(request)
        if not store.writable:  # invité en lecture seule : pas de corbeille
            raise HTTPException(403, "Corbeille réservée à l'administrateur")
        return store, who

    def guard_write(who: str, action: str, target: str):
        if read_only:
            raise HTTPException(403, "Mode lecture seule")

    @r.get("")
    def listing(request: Request):
        store, _ = mine(request)
        items = trash.items(trash.scope_of(store))
        return {"items": items, "days": trash.days, "total": sum(i["size"] for i in items)}

    @r.post("/{tid}/restore")
    async def restore(tid: str, request: Request):
        store, who = mine(request)
        guard_write(who, "restore", tid)
        it = trash.get(tid, trash.scope_of(store))
        parent = store.resolve(it["parent"])
        if not store.write_zone(parent) or store.hidden(parent / it["name"]):
            await audit.record(who, "restore", it["orig"], "refused", "destination protégée")
            raise HTTPException(403, "Impossible de restaurer ici : zone protégée")
        try:
            new = await asyncio.to_thread(trash.restore, store, tid, parent)
        except OSError as e:
            await audit.record(who, "restore", it["orig"], "failed", str(e)[:200])
            raise HTTPException(500, "Restauration impossible") from e
        await audit.record(who, "restore", it["orig"], "ok", f"→ {new}")
        return {"path": new}

    @r.post("/{tid}/purge")
    async def purge(tid: str, body: ConfirmBody, request: Request):
        store, who = mine(request)
        guard_write(who, "purge", tid)
        it = trash.get(tid, trash.scope_of(store))
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        await asyncio.to_thread(trash.delete, tid, trash.scope_of(store))
        await audit.record(who, "purge", it["orig"], "ok")
        return {"deleted": True}

    @r.post("/empty")
    async def empty(body: ConfirmBody, request: Request):
        store, who = mine(request)
        guard_write(who, "trash-empty", "corbeille")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        n = await asyncio.to_thread(trash.empty, trash.scope_of(store))
        await audit.record(who, "trash-empty", "corbeille", "ok", f"{n} élément(s)")
        return {"deleted": n}

    return r
