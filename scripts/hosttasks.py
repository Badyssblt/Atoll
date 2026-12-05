"""Planificateur de tâches pour Atoll (module de scripts/host-services.py, sous l'utilisateur de l'hôte, jamais root).

Des commandes écrites dans l'interface (nom, horaire « cron » à cinq champs, commande) s'exécutent à l'heure dite avec `/bin/sh -c`, dans
le dossier personnel de l'utilisateur, avec un délai maximal d'une heure. Chaque exécution laisse une ligne d'historique (code de sortie,
durée, fin de la sortie). Tout est gardé dans ~/.config/atoll (tasks.json, task-runs/).

C'est exactement le pouvoir d'un `crontab -e` donné à l'administrateur d'Atoll : il est donc DÉSACTIVÉ tant que l'utilisateur n'a pas créé
lui-même, sur le serveur, le fichier ~/.config/atoll/allow-tasks (Atoll ne peut pas le créer).
"""
import asyncio
import json
import os
import re
import signal
import time
import uuid
from datetime import datetime, timedelta

CONF = os.environ.get("ATOLL_CONF_DIR", os.path.join(os.path.expanduser("~"), ".config", "atoll"))
FLAG = "allow-tasks"
KEEP_RUNS = 20
OUT_MAX = 4000
TIMEOUT = 3600
ALIASES = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0", "@monthly": "0 0 1 * *"}
RANGES = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]  # minute, heure, jour du mois, mois, jour de la semaine (0 et 7 = dimanche)
ID_RE = re.compile(r"^[0-9a-f]{8}$")
RUNNING: dict[str, float] = {}


def enabled() -> bool:
    return os.path.exists(os.path.join(CONF, FLAG))


def parse_field(text: str, lo: int, hi: int) -> set[int] | None:
    out: set[int] = set()
    for part in text.split(","):
        base, _, step = part.partition("/")
        if step and (not step.isdigit() or int(step) < 1):
            return None
        if base == "*":
            a, b = lo, hi
        elif "-" in base:
            x, _, y = base.partition("-")
            if not (x.isdigit() and y.isdigit()):
                return None
            a, b = int(x), int(y)
        elif base.isdigit():
            a = b = int(base)
            if step:
                b = hi
        else:
            return None
        if not (lo <= a <= b <= hi):
            return None
        out.update(range(a, b + 1, int(step) if step else 1))
    return out or None


def parse_cron(expr: str):
    """(minutes, heures, jours, mois, jours de semaine, jour_libre, semaine_libre) ou None si l'horaire est invalide."""
    expr = ALIASES.get(expr.strip(), expr).strip()
    fields = expr.split()
    if len(fields) != 5:
        return None
    sets = [parse_field(f, lo, hi) for f, (lo, hi) in zip(fields, RANGES)]
    if any(s is None for s in sets):
        return None
    sets[4] = {d % 7 for d in sets[4]}
    return (*sets, fields[2].startswith("*"), fields[4].startswith("*"))


def day_matches(spec, d) -> bool:
    _, _, doms, months, dows, dom_free, dow_free = spec
    if d.month not in months:
        return False
    in_dom, in_dow = d.day in doms, (d.isoweekday() % 7) in dows
    return (in_dom and in_dow) if dom_free or dow_free else (in_dom or in_dow)  # règle de cron : jour du mois OU de la semaine si les deux sont fixés


def matches(spec, dt: datetime) -> bool:
    return dt.minute in spec[0] and dt.hour in spec[1] and day_matches(spec, dt)


def next_run(spec, after: datetime) -> datetime | None:
    start = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for day in range(0, 1500):  # un 29 février peut attendre quatre ans
        d = start.date() + timedelta(days=day)
        if not day_matches(spec, d):
            continue
        for h in sorted(spec[1]):
            for m in sorted(spec[0]):
                dt = datetime(d.year, d.month, d.day, h, m)
                if dt >= start:
                    return dt
    return None


def clean(t) -> tuple[dict | None, str]:
    """Tâche vérifiée (ou message d'erreur)."""
    if not isinstance(t, dict):
        return None, "tâche invalide"
    name, sched, cmd = str(t.get("name", "")).strip(), str(t.get("schedule", "")).strip(), str(t.get("command", "")).strip()
    if not name or len(name) > 60:
        return None, "Donne un nom à la tâche (60 caractères au plus)"
    if parse_cron(sched) is None:
        return None, "Horaire invalide : cinq champs « minute heure jour mois jour-de-semaine » (ex. 30 3 * * *) ou @daily, @hourly, @weekly, @monthly"
    if not cmd or len(cmd) > 2000 or "\x00" in cmd:
        return None, "Commande vide ou trop longue (2000 caractères au plus)"
    tid = t.get("id")
    if tid is not None and not (isinstance(tid, str) and ID_RE.match(tid)):
        return None, "identifiant invalide"
    return {"id": tid or uuid.uuid4().hex[:8], "name": name, "schedule": sched, "command": cmd, "enabled": bool(t.get("enabled", True))}, ""


def _path(*parts: str) -> str:
    return os.path.join(CONF, *parts)


def load() -> list[dict]:
    try:
        data = json.load(open(_path("tasks.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [t for t in data if isinstance(t, dict) and clean(t)[0]] if isinstance(data, list) else []


def store(tasks: list[dict]) -> None:
    os.makedirs(CONF, exist_ok=True)
    tmp = _path(f".tasks.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path("tasks.json"))


def runs(tid: str) -> list[dict]:
    try:
        data = json.load(open(_path("task-runs", f"{tid}.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def record(tid: str, run: dict) -> None:
    os.makedirs(_path("task-runs"), exist_ok=True)
    data = [run, *runs(tid)][:KEEP_RUNS]
    tmp = _path("task-runs", f".{tid}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, _path("task-runs", f"{tid}.json"))


def view(now: datetime | None = None) -> dict:
    now = now or datetime.now()
    out = []
    for t in load():
        nxt = next_run(parse_cron(t["schedule"]), now) if t["enabled"] else None
        last = (runs(t["id"]) or [None])[0]
        out.append({**t, "next": int(nxt.timestamp()) if nxt else None, "running": t["id"] in RUNNING,
                    "last": None if not last else {k: last[k] for k in ("at", "secs", "code", "ok", "manual")}})
    return {"enabled": enabled(), "tasks": out}


def _guard() -> dict | None:
    return None if enabled() else {"error": "Le planificateur est désactivé sur ce serveur : crée le fichier ~/.config/atoll/allow-tasks pour l'activer"}


def save(t) -> dict:
    if (g := _guard()):
        return g
    task, err = clean(t)
    if err:
        return {"error": err}
    tasks = load()
    if t.get("id") and not any(x["id"] == task["id"] for x in tasks):
        return {"error": "tâche inconnue"}
    store([task if x["id"] == task["id"] else x for x in tasks] if any(x["id"] == task["id"] for x in tasks) else [*tasks, task])
    return {"ok": True, "id": task["id"]}


def delete(tid) -> dict:
    if (g := _guard()):
        return g
    if not (isinstance(tid, str) and ID_RE.match(tid)):
        return {"error": "tâche inconnue"}
    store([x for x in load() if x["id"] != tid])
    try:
        os.unlink(_path("task-runs", f"{tid}.json"))
    except OSError:
        pass
    return {"ok": True}


def history(tid) -> dict:
    if not (isinstance(tid, str) and ID_RE.match(tid)):
        return {"error": "tâche inconnue"}
    return {"runs": runs(tid)}


async def execute(task: dict, manual: bool = False) -> dict:
    """Lance la commande et note le résultat dans l'historique."""
    tid, started = task["id"], time.time()
    RUNNING[tid] = started
    env = {**os.environ, "PATH": os.pathsep.join([os.path.expanduser("~/.local/bin"), "/usr/local/bin", os.environ.get("PATH", "")])}
    code, out = 1, ""
    try:
        p = await asyncio.create_subprocess_exec("/bin/sh", "-c", task["command"], cwd=os.path.expanduser("~"), env=env,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        try:
            raw, _ = await asyncio.wait_for(p.communicate(), TIMEOUT)
            code, out = p.returncode, raw.decode("utf-8", "replace")
        except asyncio.TimeoutError:
            os.killpg(p.pid, signal.SIGKILL)  # tout le groupe : la tâche a pu lancer des enfants
            raw = b""
            code, out = 124, f"(arrêtée après {TIMEOUT // 60} minutes)"
    except OSError as e:
        out = str(e)
    finally:
        RUNNING.pop(tid, None)
    run = {"at": int(started), "secs": round(time.time() - started, 1), "code": code, "ok": code == 0, "manual": manual, "out": out[-OUT_MAX:]}
    record(tid, run)
    return run


def run_now(tid) -> dict:
    if (g := _guard()):
        return g
    task = next((x for x in load() if x["id"] == tid), None) if isinstance(tid, str) else None
    if not task:
        return {"error": "tâche inconnue"}
    if tid in RUNNING:
        return {"error": "Cette tâche tourne déjà"}
    asyncio.ensure_future(execute(task, manual=True))
    return {"ok": True}


async def scheduler() -> None:
    """Chaque minute : lance les tâches dont l'horaire correspond (une seule fois par minute et par tâche)."""
    last = None
    while True:
        now = datetime.now().replace(second=0, microsecond=0)
        if now != last and enabled():
            last = now
            for t in load():
                if t["enabled"] and t["id"] not in RUNNING and matches(parse_cron(t["schedule"]), now):
                    asyncio.ensure_future(execute(t))
        await asyncio.sleep(max(1.0, 61 - datetime.now().second))
