"""Journal d'audit SQLite : chaque action tentée est inscrite, réussie ou non."""
import asyncio
import sqlite3
from datetime import datetime, timezone

SCHEMA = """CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  target TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '')"""


class Audit:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()
        self._lock = asyncio.Lock()

    async def record(self, actor: str, action: str, target: str, outcome: str, detail: str = "") -> None:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        async with self._lock:
            await asyncio.to_thread(self._insert, (ts, actor, action, target, outcome, detail))

    def _insert(self, row) -> None:
        self._db.execute("INSERT INTO audit (ts, actor, action, target, outcome, detail) VALUES (?,?,?,?,?,?)", row)
        self._db.commit()

    def recent(self, limit: int = 50, q: str = "", outcome: str = "") -> list[dict]:
        like = f"%{q.replace('%', '').replace('_', '')}%"
        cur = self._db.execute(
            "SELECT id, ts, actor, action, target, outcome, detail FROM audit "
            "WHERE (? = '' OR outcome = ?) AND (? = '%%' OR action || ' ' || target || ' ' || actor || ' ' || detail LIKE ?) ORDER BY id DESC LIMIT ?",
            (outcome, outcome, like, like, limit))
        keys = ("id", "ts", "actor", "action", "target", "outcome", "detail")
        return [dict(zip(keys, r)) for r in cur.fetchall()]

    def close(self) -> None:
        self._db.close()
