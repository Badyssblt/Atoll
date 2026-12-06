#!/usr/bin/env python3
"""Services de l'hôte pour Atoll (tourne sous l'utilisateur normal, jamais en root).

Atoll n'a aucun droit sur l'hôte. Ce petit service est la seule porte vers `systemctl --user` : il écoute sur un socket Unix
(`/run/atoll/services.sock`, visible d'Atoll en `/ctl`, accessible à l'utilisateur seulement) et ne comprend que trois ordres JSON :

  {"op":"list"}                                         état des services autorisés
  {"op":"do","name":"unity-editor","action":"start"}    start | stop | restart, pour un service autorisé
  {"op":"ps"} {"op":"kill","pid":N,"token":"…","sig":"TERM"|"KILL"}   processus (arrêt : seulement ceux de cet utilisateur) — hostops.py
  {"op":"journal",…}                                     journalctl avec des filtres validés — hostops.py
  {"op":"ups"}                                           onduleurs NUT (upsc, lecture seule) — hostops.py
  {"op":"tasks"} {"op":"task_save"|"task_delete"|"task_run"|"task_history",…}   planificateur (désactivé sans ~/.config/atoll/allow-tasks) — hosttasks.py
  {"op":"unity_status"} {"op":"unity_build","stop_editor":bool} {"op":"unity_cancel"}   build Unity (réglages ~/.config/atoll/unity) — hostunity.py

La liste blanche est un fichier que SEUL l'utilisateur écrit (`~/.config/atoll/host-services`, une unité par ligne, `#` pour
commenter) : Atoll ne peut ni la lire pour s'en servir ailleurs, ni l'allonger. Relue à chaque ordre, sans redémarrage.
"""
import asyncio
import getpass
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostops  # noqa: E402  processus et journal du système
import hosttasks  # noqa: E402  planificateur de tâches
import hostunity  # noqa: E402  Unity : arrêt après inactivité, build

SOCK = os.environ.get("ATOLL_SERVICES_SOCK", "/run/atoll/services.sock")
ALLOW = os.environ.get("ATOLL_SERVICES_FILE", os.path.join(os.path.expanduser("~"), ".config", "atoll", "host-services"))
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,63}$")
ACTIONS = ("start", "stop", "restart")
PROPS = ("Id", "Description", "LoadState", "ActiveState", "SubState", "UnitFileState", "MemoryCurrent")


def allowed() -> list[str]:
    """Unités autorisées (sans « .service »), dans l'ordre du fichier ; vide si le fichier n'existe pas."""
    try:
        lines = open(ALLOW, encoding="utf-8").read().splitlines()
    except OSError:
        return []
    names = []
    for line in lines:
        n = line.split("#", 1)[0].strip().removesuffix(".service")
        if NAME_RE.match(n) and n not in names:
            names.append(n)
    return names


def parse_show(text: str) -> dict[str, dict]:
    """Sortie de `systemctl show -p … a.service b.service` : un bloc par unité, séparés par une ligne vide."""
    out = {}
    for block in text.split("\n\n"):
        props = dict(l.split("=", 1) for l in block.splitlines() if "=" in l)
        if props.get("Id"):
            out[props["Id"].removesuffix(".service")] = props
    return out


def view(name: str, p: dict | None) -> dict:
    p = p or {}
    mem = p.get("MemoryCurrent", "")
    return {"name": name, "description": p.get("Description") or name,
            "missing": p.get("LoadState") in (None, "not-found"),
            "state": p.get("ActiveState", "unknown"), "sub": p.get("SubState", ""),
            "enabled": p.get("UnitFileState") == "enabled",
            "memory": int(mem) if mem.isdigit() and int(mem) < 2 ** 62 else None}


def env() -> dict:
    # Sous un service système, il faut dire où est le bus de session de l'utilisateur.
    run = f"/run/user/{os.getuid()}"
    return {**os.environ, "XDG_RUNTIME_DIR": run, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus"}


async def systemctl(*args: str) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec("systemctl", "--user", "--no-pager", *args, env=env(),
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 90)
    except asyncio.TimeoutError:
        p.kill()
        return 1, "délai dépassé"
    return p.returncode, out.decode("utf-8", "replace")


async def handle(req: dict) -> dict:
    names = allowed()
    if req.get("op") == "list":
        if not names:
            return {"services": []}
        _, out = await systemctl("show", *(f"-p{p}" for p in PROPS), *(f"{n}.service" for n in names))
        found = parse_show(out)
        return {"services": [view(n, found.get(n)) for n in names]}
    if req.get("op") == "do":
        name, action = req.get("name"), req.get("action")
        if name not in names:
            return {"error": "service inconnu"}
        if action not in ACTIONS:
            return {"error": "action inconnue"}
        if action == "start":
            await systemctl("reset-failed", f"{name}.service")  # un service tombé « failed » repart proprement
        code, out = await systemctl(action, f"{name}.service")
        return {"ok": True} if code == 0 else {"error": out.strip()[-300:] or "échec"}
    op = req.get("op")
    if op == "ps":
        return await hostops.list_procs(getpass.getuser())
    if op == "kill":
        return hostops.kill(req.get("pid"), req.get("token"), req.get("sig"), os.getuid(), me_pids=(os.getpid(), os.getppid()))
    if op == "journal":
        return await hostops.read_journal(req)
    if op == "ups":
        return await hostops.ups()
    if op == "tasks":
        return hosttasks.view()
    if op == "task_save":
        return hosttasks.save(req.get("task"))
    if op == "task_delete":
        return hosttasks.delete(req.get("id"))
    if op == "task_run":
        return hosttasks.run_now(req.get("id"))
    if op == "task_history":
        return hosttasks.history(req.get("id"))
    if op == "unity_status":
        return hostunity.status()
    if op == "unity_build":
        active = await unity_active()
        if active and req.get("stop_editor") is not True:
            return {"error": "editor_running"}
        return await hostunity.start(active, stop_unity)
    if op == "unity_cancel":
        return hostunity.cancel()
    return {"error": "ordre inconnu"}


async def unity_active() -> bool:
    if hostunity.UNITY not in allowed():
        return False
    _, out = await systemctl("is-active", f"{hostunity.UNITY}.service")
    return out.strip() in ("active", "activating")


async def stop_unity() -> bool:
    code, _ = await systemctl("stop", f"{hostunity.UNITY}.service")
    return code == 0


async def client(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        req = json.loads(await asyncio.wait_for(r.readline(), 10))
        reply = await handle(req) if isinstance(req, dict) else {"error": "requête invalide"}
        w.write((json.dumps(reply) + "\n").encode())
        await w.drain()
    except (ValueError, asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        w.close()


async def main() -> None:
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    if os.path.exists(SOCK):
        os.unlink(SOCK)
    old = os.umask(0o077)  # le socket n'est lisible que par l'utilisateur de ce service
    server = await asyncio.start_unix_server(client, path=SOCK)
    os.umask(old)
    asyncio.ensure_future(hosttasks.scheduler())
    asyncio.ensure_future(hostunity.idle_watch(unity_active, stop_unity))
    print(f"host-services : à l'écoute sur {SOCK}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
