"""Performance du processeur (mode silencieux) et courbe de température sur plusieurs jours.

Atoll n'a aucun droit sur l'hôte : il lit l'état du processeur dans /sys (visible du conteneur) et, pour le changer, dépose un mot
(`quiet`, `balanced` ou `full`) dans /ctl/perf ; le service root `atoll-perf` (scripts/atoll-perf.py, voir install.sh) l'applique.
La courbe : un relevé par minute (température la plus chaude, charge) gardé 7 jours dans la base.
"""
import asyncio
import os
import sqlite3
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import hand_over

MODES = {"quiet": (1, 70), "balanced": (1, 100), "full": (0, 100)}  # (turbo coupé, % de la fréquence maximale) : voir atoll-perf.py
LABELS = {"quiet": "Silencieux", "balanced": "Équilibré", "full": "Performance"}
KEEP_DAYS = 7
PERIODS = {1: 60, 6: 360, 24: 1440, 168: 10080}  # heures → minutes ; on renvoie au plus ~240 points
SCHEMA = "CREATE TABLE IF NOT EXISTS temp_log (t INTEGER PRIMARY KEY, temp REAL, cpu REAL)"


def _int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def read_state(cpu_root: str) -> dict:
    """État lu dans /sys : pilote, turbo, plafond de fréquence et mode qui y correspond (`custom` si ce n'est aucun des trois)."""
    root = Path(cpu_root)
    ps = root / "intel_pstate"
    if (ps / "no_turbo").exists():
        no_turbo, pct = _int(ps / "no_turbo"), _int(ps / "max_perf_pct")
        driver = "intel_pstate"
    else:
        boost = _int(root / "cpufreq" / "boost")
        no_turbo = None if boost is None else int(not boost)
        top = _int(next(iter(sorted(root.glob("cpu[0-9]*/cpufreq/cpuinfo_max_freq"))), Path("/x")))
        cur = _int(next(iter(sorted(root.glob("cpu[0-9]*/cpufreq/scaling_max_freq"))), Path("/x")))
        pct = round(cur * 100 / top) if top and cur else None
        driver = "cpufreq" if top else None
    mode = next((m for m, v in MODES.items() if no_turbo is not None and pct is not None and (no_turbo, pct) == v), "custom")
    if driver is None or (no_turbo is None and pct is None):
        return {"driver": None, "mode": None, "no_turbo": None, "max_pct": None}
    return {"driver": driver, "mode": mode, "no_turbo": None if no_turbo is None else bool(no_turbo), "max_pct": pct}


class TempLog:
    def __init__(self, path: str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()

    def add(self, t: int, temp: float | None, cpu: float | None) -> None:
        if temp is None:
            return
        self._db.execute("INSERT OR REPLACE INTO temp_log (t, temp, cpu) VALUES (?,?,?)", (t, temp, cpu))
        self._db.execute("DELETE FROM temp_log WHERE t < ?", (t - KEEP_DAYS * 86400,))
        self._db.commit()

    def series(self, hours: int, now: int | None = None, points: int = 240) -> list[dict]:
        """Relevés des `hours` dernières heures, regroupés en `points` paquets au plus (maximum de température, charge moyenne)."""
        now = now or int(time.time())
        start = now - hours * 3600
        step = max(60, (hours * 3600) // points)
        rows = self._db.execute(
            "SELECT (t - ?) / ? AS b, MAX(t), MAX(temp), AVG(cpu) FROM temp_log WHERE t >= ? GROUP BY b ORDER BY b",
            (start, step, start)).fetchall()
        return [{"t": r[1], "temp": round(r[2], 1), "cpu": None if r[3] is None else round(r[3], 1)} for r in rows]

    async def run(self, monitor, every: float = 60.0) -> None:
        while True:
            snap = monitor.snapshot or {}
            gpu = (snap.get("gpus") or [{}])[0]
            cpu = snap.get("cpu") or {}
            temp = cpu.get("temperature")
            if temp is None:
                temp = max([t["value"] for t in snap.get("temperatures", [])] + [gpu.get("temperature") or 0], default=0) or None
            try:
                await asyncio.to_thread(self.add, int(time.time()), temp, cpu.get("percent"))
            except sqlite3.Error:
                pass
            await asyncio.sleep(every)

    def close(self) -> None:
        self._db.close()


class ModeBody(BaseModel):
    mode: str


def make_router(log: TempLog, cpu_root: str, ctl_dir: str, guard, audit, read_only: bool = False, wait: float = 5.0) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403 (seul le changement de mode est réservé)."""
    r = APIRouter(prefix="/api/perf")
    can = lambda: bool(ctl_dir) and not read_only and os.access(ctl_dir, os.W_OK)  # noqa: E731

    @r.get("")
    async def view(hours: int = 24):
        if hours not in PERIODS:
            raise HTTPException(400, "Période inconnue (1, 6, 24 ou 168 heures)")
        state = read_state(cpu_root)
        return {**state, "can_set": can() and state["driver"] is not None, "read_only": read_only,
                "labels": LABELS, "hours": hours, "series": await asyncio.to_thread(log.series, hours)}

    @r.post("/mode")
    async def set_mode(body: ModeBody, request: Request):
        who = guard(request)
        if body.mode not in MODES:
            raise HTTPException(400, "Mode inconnu")
        if read_only:
            await audit.record(who, "perf-mode", body.mode, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        if read_state(cpu_root)["driver"] is None:
            raise HTTPException(409, "Ce processeur n'expose pas de réglage de performance")
        await audit.record(who, "perf-mode", body.mode, "ok", LABELS[body.mode])
        await hand_over(Path(ctl_dir), "perf", body.mode, "atoll-perf", wait)
        return {"accepted": body.mode}

    return r
