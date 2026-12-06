"""Unity pour Atoll (module de scripts/host-services.py, sous l'utilisateur de l'hôte, jamais root).

1. Arrêt après inactivité : si `unity-editor` tourne et que personne ne regarde l'écran (aucune connexion établie sur le port de
   noVNC) pendant `idle_minutes` (20 par défaut, 0 = jamais), l'unité est arrêtée. Jamais pendant un build.
2. Build en un clic : `Unity -batchmode -quit -buildLinux64Player|-buildWindows64Player` sur le projet configuré, journal gardé,
   dossier du build zippé pour le télécharger depuis Fichiers.

Réglages dans ~/.config/atoll/unity (écrit par l'utilisateur seul, Atoll ne peut pas le modifier), une clé=valeur par ligne :
    unity=/home/moi/Unity/Hub/Editor/6000.0.40f1/Editor/Unity
    project=/home/moi/projets/monjeu
    output=/home/moi/builds          (défaut : <project>/Builds)
    target=Linux64                   (Linux64 ou Win64)
    idle_minutes=20
"""
import asyncio
import json
import os
import shutil
import signal
import time

CONF = os.environ.get("ATOLL_CONF_DIR", os.path.join(os.path.expanduser("~"), ".config", "atoll"))
UNITY = "unity-editor"
NOVNC_PORT = 6080
TARGETS = {"Linux64": ("-buildLinux64Player", ".x86_64"), "Win64": ("-buildWindows64Player", ".exe")}
TIMEOUT = 2 * 3600
LOG_TAIL = 6000

BUILD: dict = {}   # build en cours : {"started", "proc", "target"}
IDLE: dict = {"since": None, "stopped_at": None}


def config() -> dict:
    try:
        lines = open(os.path.join(CONF, "unity"), encoding="utf-8").read().splitlines()
    except OSError:
        lines = []
    c = {}
    for line in lines:
        k, sep, v = line.split("#", 1)[0].partition("=")
        if sep:
            c[k.strip()] = v.strip()
    try:
        c["idle_minutes"] = max(0, int(c.get("idle_minutes", 20)))
    except ValueError:
        c["idle_minutes"] = 20
    return c


def count_established(text: str, port: int) -> int:
    """Connexions établies (état 01) dont le port LOCAL est `port`, dans le texte de /proc/net/tcp ou tcp6."""
    n = 0
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) > 3 and f[3] == "01" and f[1].rsplit(":", 1)[-1].upper() == f"{port:04X}":
            n += 1
    return n


def viewers(port: int = NOVNC_PORT) -> int:
    n = 0
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            n += count_established(open(name).read(), port)
        except OSError:
            pass
    return n


def idle_step(now: float, running: bool, watched: bool, building: bool, minutes: int) -> bool:
    """Avance le compteur d'inactivité ; True s'il faut arrêter Unity maintenant."""
    if not running or watched or building or minutes <= 0:
        IDLE["since"] = None
        return False
    if IDLE["since"] is None:
        IDLE["since"] = now
    return now - IDLE["since"] >= minutes * 60


async def idle_watch(is_active, stop) -> None:
    """Chaque minute. `is_active()` -> bool (Unity tourne et est dans la liste blanche) ; `stop()` arrête l'unité."""
    while True:
        await asyncio.sleep(60)
        try:
            if idle_step(time.time(), await is_active(), viewers() > 0, bool(BUILD), config()["idle_minutes"]):
                await stop()
                IDLE["since"], IDLE["stopped_at"] = None, int(time.time())
                print("hostunity : Unity arrêté après inactivité", flush=True)
        except Exception as e:  # la surveillance ne doit jamais tomber
            print(f"hostunity : {e}", flush=True)


def _last_path() -> str:
    return os.path.join(CONF, "unity-build.json")


def last() -> dict | None:
    try:
        return json.load(open(_last_path(), encoding="utf-8"))
    except (OSError, ValueError):
        return None


def status() -> dict:
    c = config()
    ready, why = check(c)
    return {"configured": ready, "problem": why, "target": c.get("target", "Linux64"), "idle_minutes": c["idle_minutes"],
            "idle_since": None if IDLE["since"] is None else int(IDLE["since"]), "auto_stopped_at": IDLE["stopped_at"],
            "running": {"started": int(BUILD["started"]), "target": BUILD["target"]} if BUILD else None, "last": last()}


def check(c: dict) -> tuple[bool, str]:
    if not c.get("unity") or not c.get("project"):
        return False, "Écris unity=… et project=… dans ~/.config/atoll/unity sur le serveur"
    if not os.access(c["unity"], os.X_OK):
        return False, f"Unity introuvable ou non exécutable : {c['unity']}"
    if not os.path.isdir(os.path.join(c["project"], "Assets")):
        return False, f"Ce n'est pas un projet Unity (pas de dossier Assets) : {c['project']}"
    if c.get("target", "Linux64") not in TARGETS:
        return False, "target doit valoir Linux64 ou Win64"
    return True, ""


def command(c: dict, out_dir: str, log: str) -> list[str]:
    flag, ext = TARGETS[c.get("target", "Linux64")]
    name = os.path.basename(os.path.normpath(c["project"]))
    return [c["unity"], "-batchmode", "-quit", "-projectPath", c["project"], flag, os.path.join(out_dir, name + ext), "-logFile", log]


async def _run(c: dict, out_dir: str, started: float) -> None:
    log = os.path.join(out_dir, "build.log")
    code = 1
    try:
        p = await asyncio.create_subprocess_exec(*command(c, out_dir, log), cwd=c["project"], start_new_session=True,
                                                 stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        BUILD["proc"] = p
        try:
            code = await asyncio.wait_for(p.wait(), TIMEOUT)
        except asyncio.TimeoutError:
            os.killpg(p.pid, signal.SIGKILL)
            code = 124
    except OSError as e:
        open(log, "a", encoding="utf-8").write(f"\n{e}\n")
    cancelled = BUILD.get("cancelled", False)
    zip_path = None
    if code == 0:
        zip_path = shutil.make_archive(out_dir, "zip", out_dir)  # <dossier>.zip à côté du dossier, pour le téléchargement
    try:
        tail = open(log, encoding="utf-8", errors="replace").read()[-LOG_TAIL:]
    except OSError:
        tail = ""
    run = {"at": int(started), "secs": round(time.time() - started), "code": code, "ok": code == 0, "cancelled": cancelled,
           "target": BUILD["target"], "dir": out_dir, "zip": zip_path, "log": tail}
    os.makedirs(CONF, exist_ok=True)
    tmp = _last_path() + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(run, f, ensure_ascii=False)
    os.replace(tmp, _last_path())
    BUILD.clear()


async def start(editor_active: bool, stop_editor) -> dict:
    """Lance un build. L'éditeur ouvert verrouille le projet : il est arrêté d'abord (l'interface a demandé confirmation)."""
    if BUILD:
        return {"error": "Un build est déjà en cours"}
    c = config()
    ok, why = check(c)
    if not ok:
        return {"error": why}
    BUILD.update(started=time.time(), target=c.get("target", "Linux64"))  # réservé tout de suite : deux clics = un build
    if editor_active and not await stop_editor():
        BUILD.clear()
        return {"error": "Impossible d'arrêter l'éditeur Unity (le projet est verrouillé tant qu'il est ouvert)"}
    out_dir = os.path.join(c.get("output") or os.path.join(c["project"], "Builds"),
                           f"{BUILD['target']}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(BUILD['started']))}")
    try:
        os.makedirs(out_dir)
    except OSError as e:
        BUILD.clear()
        return {"error": f"Dossier de sortie impossible à créer : {e}"}
    asyncio.ensure_future(_run(c, out_dir, BUILD["started"]))
    return {"ok": True, "dir": out_dir}


def cancel() -> dict:
    p = BUILD.get("proc")
    if not p:
        return {"error": "Aucun build en cours"}
    BUILD["cancelled"] = True
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass
    return {"ok": True}
