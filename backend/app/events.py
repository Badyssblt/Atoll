"""Centre de notifications : historique durable des alertes (disque, température, conteneur tombé, sauvegarde échouée), lisible dans Atoll
même sans ntfy. Gardé 30 jours, 500 lignes au plus."""
import sqlite3
import time

from fastapi import APIRouter, Request

SCHEMA = """CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL)"""
KEEP_DAYS, KEEP_ROWS = 30, 500


class Events:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()

    def add(self, kind: str, text: str, now: float | None = None) -> None:
        t = int(now or time.time())
        self._db.execute("INSERT INTO events (t, kind, text) VALUES (?,?,?)", (t, kind, text[:500]))
        self._db.execute("DELETE FROM events WHERE t < ? OR id <= (SELECT MAX(id) FROM events) - ?", (t - KEEP_DAYS * 86400, KEEP_ROWS))
        self._db.commit()

    def recent(self, limit: int = 100) -> list[dict]:
        cur = self._db.execute("SELECT id, t, kind, text FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(zip(("id", "t", "kind", "text"), r)) for r in cur.fetchall()]

    def close(self) -> None:
        self._db.close()


def make_router(events: Events, guard) -> APIRouter:
    r = APIRouter(prefix="/api/events")

    @r.get("")
    async def listing(request: Request, limit: int = 100):
        guard(request)
        return {"events": events.recent(max(1, min(limit, KEEP_ROWS)))}

    return r
