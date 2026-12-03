"""Sauvegardes planifiées.

Une tâche = des dossiers / fichiers sources + un dossier de destination + un planning (manuel, tous les jours à HH:MM,
toutes les semaines) + un nombre d'archives à garder. Chaque exécution écrit une archive complète
`<nom>-AAAAMMJJ-HHMMSS.zip` dans la destination (écrite sous un nom temporaire puis renommée : jamais d'archive à moitié
écrite). Si rien n'a changé depuis la dernière sauvegarde réussie, l'exécution est « ignorée » et ne crée aucune archive.
Les plus anciennes archives au-delà de la rétention sont supprimées.

Mêmes protections que les Fichiers (portée de la session, secrets et liens symboliques jamais archivés, destination en
zone inscriptible). Restaurer extrait une archive dans un NOUVEAU dossier `restauration-…` : rien n'est jamais écrasé.
Moteur volontairement simple (archives complètes, pas d'incrémental) : voir TODO.md.
"""
import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .files import _extract_zip, _zip_paths, make_admin_scope

BACKUP_MAX_BYTES = 2 * 1024**4
BACKUP_MAX_FILES = 5_000_000
KEEP_FAILED_ROWS = 30
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS backup_jobs (
  id TEXT PRIMARY KEY, scope TEXT NOT NULL, name TEXT NOT NULL, sources TEXT NOT NULL, dest TEXT NOT NULL,
  schedule TEXT NOT NULL, keep INTEGER NOT NULL, enabled INTEGER NOT NULL, created REAL NOT NULL, last_run REAL);
CREATE TABLE IF NOT EXISTS backup_runs (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL, started REAL NOT NULL, finished REAL, status TEXT NOT NULL,
  trigger TEXT NOT NULL, dest TEXT NOT NULL, file TEXT, size INTEGER, files INTEGER, error TEXT, sig TEXT);
"""


# ---------- planning (fonctions pures, testées) ----------
def valid_schedule(s: dict) -> dict:
    kind = s.get("type", "manual")
    if kind == "manual":
        return {"type": "manual"}
    if kind in ("daily", "weekly") and TIME_RE.match(str(s.get("time", ""))):
        out = {"type": kind, "time": s["time"]}
        if kind == "weekly":
            wd = s.get("weekday")
            if not isinstance(wd, int) or isinstance(wd, bool) or not 0 <= wd <= 6:
                raise HTTPException(400, "Jour de la semaine invalide")
            out["weekday"] = wd  # 0 = lundi
        return out
    raise HTTPException(400, "Planning invalide")


def latest_slot(schedule: dict, now: datetime) -> datetime | None:
    """Dernier horaire prévu qui n'est pas dans le futur (heure locale)."""
    if schedule.get("type") not in ("daily", "weekly"):
        return None
    h, m = map(int, schedule["time"].split(":"))
    cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if schedule["type"] == "weekly":
        cand -= timedelta(days=(now.weekday() - schedule["weekday"]) % 7)
        return cand if cand <= now else cand - timedelta(days=7)
    return cand if cand <= now else cand - timedelta(days=1)


def next_slot(schedule: dict, now: datetime) -> datetime | None:
    last = latest_slot(schedule, now)
    if last is None:
        return None
    return last + timedelta(days=7 if schedule["type"] == "weekly" else 1)


def is_due(schedule: dict, last: float, now: datetime) -> bool:
    """Vrai si un horaire prévu est passé depuis la dernière exécution (rattrape un horaire manqué)."""
    slot = latest_slot(schedule, now)
    return slot is not None and last < slot.timestamp()


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:40] or "sauvegarde"


def signature(store, items: list[Path], exclude: tuple[Path, ...]) -> str:
    """Empreinte de ce qui serait archivé (chemin, taille, date) : sert à ignorer une sauvegarde sans changement."""
    h = hashlib.sha256()
    skip = lambda q: any(q == x or x in q.parents for x in exclude)  # noqa: E731

    def feed(fp: Path):
        try:
            st = fp.stat()
        except OSError:
            return
        h.update(f"{store.rel(fp)}|{st.st_size}|{st.st_mtime_ns}\n".encode())

    for it in sorted(items):
        if it.is_symlink() or skip(it):
            continue
        if it.is_file():
            feed(it)
        elif it.is_dir():
            for dp, dns, fns in os.walk(it):
                here = Path(dp)
                dns[:] = sorted(d for d in dns if not (here / d).is_symlink() and not store.hidden(here / d) and not skip(here / d))
                for f in sorted(fns):
                    fp = here / f
                    if not (fp.is_symlink() or store.hidden(fp) or skip(fp) or not fp.is_file()):
                        feed(fp)
    return h.hexdigest()


class JobBody(BaseModel):
    name: str
    sources: list[str]
    dest: str
    schedule: dict = {"type": "manual"}
    keep: int = 7
    enabled: bool = True


class ConfirmBody(BaseModel):
    confirm: bool = False


class RestoreBody(BaseModel):
    dest: str


class Backups:
    def __init__(self, db_path: str, stores: dict, audit):
        self.stores = stores
        self.audit = audit
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.commit()
        self._lock = threading.RLock()
        self._running: set[str] = set()
        self._tasks: set[asyncio.Task] = set()

    # ---------- base de données ----------
    def _q(self, sql: str, args=(), commit=False):
        with self._lock:
            cur = self._db.execute(sql, args)
            rows = cur.fetchall()
            if commit:
                self._db.commit()
            return rows

    @staticmethod
    def _job(r) -> dict:
        keys = ("id", "scope", "name", "sources", "dest", "schedule", "keep", "enabled", "created", "last_run")
        d = dict(zip(keys, r))
        d["sources"] = json.loads(d["sources"])
        d["schedule"] = json.loads(d["schedule"])
        d["enabled"] = bool(d["enabled"])
        return d

    @staticmethod
    def _run(r) -> dict:
        keys = ("id", "job_id", "started", "finished", "status", "trigger", "dest", "file", "size", "files", "error")
        return dict(zip(keys, r))

    RUN_COLS = "id, job_id, started, finished, status, trigger, dest, file, size, files, error"
    JOB_COLS = "id, scope, name, sources, dest, schedule, keep, enabled, created, last_run"

    def get(self, jid: str, scope: str | None = None) -> dict:
        rows = self._q(f"SELECT {self.JOB_COLS} FROM backup_jobs WHERE id = ?", (jid,))
        if not rows or (scope and rows[0][1] != scope):
            raise HTTPException(404, "Sauvegarde introuvable")
        return self._job(rows[0])

    def jobs(self, scope: str) -> list[dict]:
        return [self._job(r) for r in self._q(f"SELECT {self.JOB_COLS} FROM backup_jobs WHERE scope = ? ORDER BY created", (scope,))]

    def runs(self, jid: str, limit: int = 30) -> list[dict]:
        return [self._run(r) for r in self._q(f"SELECT {self.RUN_COLS} FROM backup_runs WHERE job_id = ? ORDER BY started DESC LIMIT ?", (jid, limit))]

    def failed_runs(self, since: float) -> list[tuple[str, str]]:
        """(nom de la tâche, erreur) des sauvegardes échouées depuis `since` (horodatage Unix)."""
        return self._q("SELECT j.name, COALESCE(r.error, '') FROM backup_runs r JOIN backup_jobs j ON j.id = r.job_id "
                       "WHERE r.status = 'failed' AND r.finished > ? ORDER BY r.finished", (since,))

    def get_run(self, rid: str, scope: str) -> tuple[dict, dict]:
        rows = self._q(f"SELECT {self.RUN_COLS} FROM backup_runs WHERE id = ?", (rid,))
        if not rows:
            raise HTTPException(404, "Exécution introuvable")
        run = self._run(rows[0])
        return run, self.get(run["job_id"], scope)

    def snapshot(self, scope: str, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        out = []
        for j in self.jobs(scope):
            last = self.runs(j["id"], 1)
            nxt = next_slot(j["schedule"], now) if j["enabled"] else None
            out.append({**j, "running": j["id"] in self._running, "last": last[0] if last else None,
                        "next_run": nxt.timestamp() if nxt else None})
        return {"jobs": out}

    # ---------- validation ----------
    def check(self, store, body: JobBody) -> dict:
        name = body.name.strip()
        if not 1 <= len(name) <= 60:
            raise HTTPException(400, "Nom invalide (1 à 60 caractères)")
        if not 1 <= len(body.sources) <= 20 or len(set(body.sources)) != len(body.sources):
            raise HTTPException(400, "Choisis de 1 à 20 sources différentes")
        if not 1 <= body.keep <= 365:
            raise HTTPException(400, "Nombre d'archives à garder : de 1 à 365")
        srcs = []
        for s in body.sources:
            p = store.resolve(s)  # 403 si secret ou hors zone
            if not os.path.lexists(p) or p.is_symlink():
                raise HTTPException(404, f"Source introuvable : /{s}")
            srcs.append(p)
        dest = store.resolve(body.dest)
        if not dest.is_dir():
            raise HTTPException(404, "Dossier de destination introuvable")
        if not store.write_zone(dest) or store.hidden(dest):
            raise HTTPException(403, "Destination non inscriptible (zone protégée ou lecture seule)")
        if dest in srcs:
            raise HTTPException(400, "La destination ne peut pas être une des sources")
        return {"name": name, "sources": [store.rel(p) for p in srcs], "dest": store.rel(dest),
                "schedule": valid_schedule(body.schedule), "keep": body.keep, "enabled": body.enabled}

    def create(self, scope: str, v: dict) -> dict:
        jid = secrets.token_hex(6)
        now = time.time()
        self._q("INSERT INTO backup_jobs (id, scope, name, sources, dest, schedule, keep, enabled, created, last_run) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (jid, scope, v["name"], json.dumps(v["sources"]), v["dest"], json.dumps(v["schedule"]), v["keep"], int(v["enabled"]), now, now), commit=True)
        return self.get(jid)

    def update(self, jid: str, v: dict) -> dict:
        self._q("UPDATE backup_jobs SET name=?, sources=?, dest=?, schedule=?, keep=?, enabled=? WHERE id=?",
                (v["name"], json.dumps(v["sources"]), v["dest"], json.dumps(v["schedule"]), v["keep"], int(v["enabled"]), jid), commit=True)
        return self.get(jid)

    def delete(self, jid: str) -> None:
        self._q("DELETE FROM backup_runs WHERE job_id = ?", (jid,), commit=True)
        self._q("DELETE FROM backup_jobs WHERE id = ?", (jid,), commit=True)

    # ---------- exécution ----------
    def _execute(self, store, job: dict, stamp: str, last_sig: str | None) -> dict:
        """Synchrone (appelé dans un thread) : renvoie les champs du résultat."""
        items = [store.resolve(s) for s in job["sources"]]
        items = [i for i in items if os.path.lexists(i)]
        if not items:
            raise HTTPException(404, "Aucune source n'existe plus")
        dest = store.resolve(job["dest"])
        if not dest.is_dir() or not store.write_zone(dest):
            raise HTTPException(403, "Destination indisponible ou non inscriptible")
        sig = signature(store, items, (dest,))
        if last_sig and sig == last_sig:
            return {"status": "skipped", "sig": sig}
        final = store.free_name(dest, f"{slug(job['name'])}-{stamp}.zip")
        tmp = dest / f".zip-{secrets.token_hex(6)}"
        try:
            n = _zip_paths(store, items, tmp, exclude=(dest,), max_bytes=BACKUP_MAX_BYTES, max_files=BACKUP_MAX_FILES)
            os.replace(tmp, dest / final)
        finally:
            tmp.unlink(missing_ok=True)
        return {"status": "ok", "file": final, "size": (dest / final).stat().st_size, "files": n, "sig": sig}

    async def run_job(self, jid: str, actor: str, trigger: str = "manuel") -> dict:
        job = self.get(jid)
        if jid in self._running:
            raise HTTPException(409, "Cette sauvegarde est déjà en cours")
        store = self.stores[job["scope"]]
        rid = secrets.token_hex(8)
        started = time.time()
        self._running.add(jid)
        self._q("INSERT INTO backup_runs (id, job_id, started, status, trigger, dest) VALUES (?,?,?,?,?,?)", (rid, jid, started, "running", trigger, job["dest"]), commit=True)
        self._q("UPDATE backup_jobs SET last_run = ? WHERE id = ?", (started, jid), commit=True)
        task = asyncio.create_task(self._finish(store, job, rid, actor, trigger, started))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return {"id": rid, "status": "running"}

    async def _finish(self, store, job: dict, rid: str, actor: str, trigger: str, started: float):
        last = self._q("SELECT sig FROM backup_runs WHERE job_id = ? AND status = 'ok' AND sig IS NOT NULL ORDER BY started DESC LIMIT 1", (job["id"],))
        stamp = datetime.fromtimestamp(started).strftime("%Y%m%d-%H%M%S")
        try:
            res = await asyncio.to_thread(self._execute, store, job, stamp, last[0][0] if last else None)
            status, err = res["status"], None
        except HTTPException as e:
            res, status, err = {}, "failed", str(e.detail)
        except Exception as e:  # noqa: BLE001 — une sauvegarde ne doit jamais faire tomber l'application
            res, status, err = {}, "failed", (str(e) or e.__class__.__name__)[:300]
        self._q("UPDATE backup_runs SET finished=?, status=?, file=?, size=?, files=?, error=?, sig=? WHERE id=?",
                (time.time(), status, res.get("file"), res.get("size"), res.get("files"), err, res.get("sig"), rid), commit=True)
        if status == "ok":
            await asyncio.to_thread(self._retain, store, job)
        self._running.discard(job["id"])
        await self.audit.record(actor, "backup", job["name"], "ok" if status != "failed" else "failed",
                                f"{trigger} : {status}" + (f" — {res.get('file')}" if res.get("file") else "") + (f" — {err}" if err else ""))

    def _retain(self, store, job: dict) -> None:
        """Garde les `keep` dernières archives réussies de la tâche ; borne aussi l'historique des échecs."""
        oks = self._q("SELECT id, dest, file FROM backup_runs WHERE job_id = ? AND status = 'ok' AND file IS NOT NULL ORDER BY started DESC", (job["id"],))
        for rid, dest, file in oks[job["keep"]:]:
            try:
                d = store.resolve(dest)
                if re.fullmatch(r"[a-z0-9-]+-\d{8}-\d{6}(?: \(\d+\))?\.zip", file) and (d / file).is_file():
                    (d / file).unlink()
            except (HTTPException, OSError):
                pass
            self._q("DELETE FROM backup_runs WHERE id = ?", (rid,), commit=True)
        others = self._q("SELECT id FROM backup_runs WHERE job_id = ? AND status != 'ok' AND status != 'running' ORDER BY started DESC", (job["id"],))
        for (rid,) in others[KEEP_FAILED_ROWS:]:
            self._q("DELETE FROM backup_runs WHERE id = ?", (rid,), commit=True)

    async def tick(self, now: datetime | None = None) -> list[str]:
        """Lance les sauvegardes dont l'horaire est passé. Appelé toutes les 30 s."""
        now = now or datetime.now()
        started = []
        for scope in self.stores:
            for j in self.jobs(scope):
                if j["enabled"] and j["id"] not in self._running and is_due(j["schedule"], j["last_run"] or j["created"], now):
                    try:
                        await self.run_job(j["id"], "planificateur", "planifié")
                        started.append(j["id"])
                    except HTTPException:
                        pass
        return started

    async def wait_idle(self, timeout: float = 30.0) -> None:
        """Attend la fin des exécutions en cours (tests, arrêt propre)."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=timeout)

    # ---------- restauration / suppression d'archive ----------
    def restore(self, store, run: dict, job: dict, target: Path) -> tuple[str, int, int]:
        archive = store.resolve(run["dest"]) / (run["file"] or "")
        if not run["file"] or not archive.is_file():
            raise HTTPException(404, "L'archive n'existe plus")
        stamp = datetime.fromtimestamp(run["started"]).strftime("%Y%m%d-%H%M%S")
        out = target / store.free_name(target, f"restauration-{slug(job['name'])}-{stamp}")
        n, skipped = _extract_zip(store, archive, out, BACKUP_MAX_BYTES, BACKUP_MAX_FILES)
        return store.rel(out), n, skipped

    def drop_run(self, store, run: dict) -> None:
        if run["file"] and re.fullmatch(r"[a-z0-9-]+-\d{8}-\d{6}(?: \(\d+\))?\.zip", run["file"]):
            f = store.resolve(run["dest"]) / run["file"]
            if f.is_file():
                f.unlink()
        self._q("DELETE FROM backup_runs WHERE id = ?", (run["id"],), commit=True)

    def close(self) -> None:
        self._db.close()


def make_router(backups: Backups, scope, auth, audit, read_only: bool) -> APIRouter:
    r = APIRouter(prefix="/api/backups")
    admin_scope = make_admin_scope(scope, auth)

    def mine(request: Request, write: bool = False):
        store, who = admin_scope(request)
        if write and (read_only or not store.writable):
            raise HTTPException(403, "Écriture désactivée (mode lecture seule)")
        return store, who, ("host" if store.host else "share")

    @r.get("")
    def listing(request: Request):
        _, _, label = mine(request)
        return backups.snapshot(label)

    @r.post("", status_code=201)
    async def create(body: JobBody, request: Request):
        store, who, label = mine(request, True)
        job = backups.create(label, backups.check(store, body))
        await audit.record(who, "backup-create", job["name"], "ok")
        return job

    @r.put("/{jid}")
    async def update(jid: str, body: JobBody, request: Request):
        store, who, label = mine(request, True)
        backups.get(jid, label)
        job = backups.update(jid, backups.check(store, body))
        await audit.record(who, "backup-update", job["name"], "ok")
        return job

    @r.delete("/{jid}")
    async def delete(jid: str, request: Request, confirm: bool = False):
        _, who, label = mine(request, True)
        job = backups.get(jid, label)
        if not confirm:
            raise HTTPException(409, "confirmation_required")
        if jid in backups._running:
            raise HTTPException(409, "Cette sauvegarde est en cours")
        backups.delete(jid)
        await audit.record(who, "backup-delete", job["name"], "ok", "les archives déjà créées sont conservées")
        return {"deleted": True}

    @r.post("/{jid}/run", status_code=202)
    async def run(jid: str, request: Request):
        _, who, label = mine(request, True)
        backups.get(jid, label)
        return await backups.run_job(jid, who, "manuel")

    @r.get("/{jid}/runs")
    def runs(jid: str, request: Request):
        _, _, label = mine(request)
        backups.get(jid, label)
        return {"runs": backups.runs(jid)}

    @r.post("/runs/{rid}/restore", status_code=201)
    async def restore(rid: str, body: RestoreBody, request: Request):
        store, who, label = mine(request, True)
        run_, job = backups.get_run(rid, label)
        if run_["status"] != "ok":
            raise HTTPException(400, "Seule une sauvegarde réussie peut être restaurée")
        target = store.resolve(body.dest)
        if not target.is_dir():
            raise HTTPException(404, "Dossier de destination introuvable")
        if not store.write_zone(target) or store.hidden(target):
            await audit.record(who, "backup-restore", job["name"], "refused", "destination protégée")
            raise HTTPException(403, "Destination non inscriptible (zone protégée ou lecture seule)")
        try:
            path, n, skipped = await asyncio.to_thread(backups.restore, store, run_, job, target)
        except HTTPException as e:
            await audit.record(who, "backup-restore", job["name"], "refused", str(e.detail))
            raise
        except OSError as e:
            await audit.record(who, "backup-restore", job["name"], "failed", str(e)[:200])
            raise HTTPException(500, "Restauration impossible") from e
        await audit.record(who, "backup-restore", job["name"], "ok", f"{run_['file']} → {path}")
        return {"path": path, "files": n, "skipped": skipped}

    @r.delete("/runs/{rid}")
    async def drop(rid: str, request: Request, confirm: bool = False):
        store, who, label = mine(request, True)
        run_, job = backups.get_run(rid, label)
        if run_["status"] == "running":
            raise HTTPException(409, "Cette exécution est en cours")
        if not confirm:
            raise HTTPException(409, "confirmation_required")
        await asyncio.to_thread(backups.drop_run, store, run_)
        await audit.record(who, "backup-purge", f"{job['name']} / {run_['file'] or rid}", "ok")
        return {"deleted": True}

    return r
