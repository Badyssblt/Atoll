"""Processus et journal du système pour Atoll (module de scripts/host-services.py, sous l'utilisateur de l'hôte, jamais root).

  ps                          liste des processus (lecture seule, tous les utilisateurs)
  kill {pid, token, sig}      TERM ou KILL, uniquement sur un processus de CET utilisateur
  journal {…}                 lecture de journalctl avec des filtres validés (aucune commande libre)
  ups                         onduleurs gérés par NUT : `upsc -l` puis `upsc NOM@localhost` (lecture seule ; noms relus de `upsc -l`)
"""
import asyncio
import json
import os
import re

PS_COLS = "pid=,user:20=,pcpu=,pmem=,rss=,etimes=,stat=,args="
SIGNALS = {"TERM": 15, "KILL": 9}
UNIT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@:-]{0,80}$")
SINCE_RE = re.compile(r"^-?\d{1,4}(m|h|d)$")
MAX_PROCS = 400
PROTECTED = {"systemd", "(sd-pam)", "sshd", "tmux:", "dbus-daemon", "dockerd", "containerd", "tailscaled", "atoll-services"}  # jamais proposés à l'arrêt


def name_of(args: str) -> str:
    """Nom court d'un processus : premier mot de sa commande, sans dossier (les threads du noyau sont entre crochets)."""
    first = args.split(None, 1)[0] if args.strip() else ""
    return os.path.basename(first) if first.startswith("/") else first


def parse_ps(text: str, me: str) -> list[dict]:
    """Sortie de `ps -eo pid=,user:20=,pcpu=,pmem=,rss=,etimes=,stat=,args=` : sept colonnes fixes, puis la commande."""
    out = []
    for line in text.splitlines():
        f = line.split(None, 7)
        if len(f) < 7 or not f[0].isdigit():
            continue
        pid, user, cpu, mem, rss, age, stat = f[:7]
        cmd = f[7].strip() if len(f) > 7 else ""
        name = name_of(cmd) or "?"
        out.append({"pid": int(pid), "user": user, "cpu": float(cpu), "mem": float(mem), "rss": int(rss) * 1024, "age": int(age),
                    "state": stat[:1], "name": name, "cmd": cmd[:300],
                    "mine": user == me, "killable": user == me and name not in PROTECTED and not name.startswith("[")})
    return out


def start_token(pid: int, proc: str = "/proc") -> str | None:
    """Instant de démarrage du processus (jiffies, champ 22 de /proc/PID/stat) : écarte un numéro de processus réutilisé entre-temps."""
    try:
        raw = open(f"{proc}/{pid}/stat", encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    rest = raw[raw.rfind(")") + 2:].split()  # après « (nom) » : le nom peut contenir des espaces et des parenthèses
    return rest[19] if len(rest) > 19 else None


UPS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


async def ups() -> dict:
    """Onduleurs NUT du serveur : {"ups": [{"name", "text"}]} ; vide si NUT n'est pas installé ou ne tourne pas."""
    try:
        code, out = await run("upsc", "-l", timeout=5)
    except OSError:
        return {"ups": []}
    names = [n for n in map(str.strip, out.splitlines()) if UPS_RE.match(n)][:3] if code == 0 else []
    found = []
    for n in names:
        code, text = await run("upsc", f"{n}@localhost", timeout=5)
        if code == 0:
            found.append({"name": n, "text": text})
    return {"ups": found}


async def run(*cmd: str, timeout: float = 15) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        p.kill()
        return 1, "délai dépassé"
    return p.returncode, out.decode("utf-8", "replace")


async def list_procs(me: str) -> dict:
    _, out = await run("ps", "-eo", PS_COLS, "--sort=-pcpu", "--no-headers")
    procs = parse_ps(out, me)[:MAX_PROCS]
    for p in procs:
        p["token"] = start_token(p["pid"])
    return {"me": me, "procs": procs}


def kill(pid, token, sig, uid: int, proc: str = "/proc", killer=os.kill, me_pids: tuple[int, ...] = ()) -> dict:
    """Envoie TERM ou KILL à un processus de l'utilisateur, après avoir vérifié qu'il s'agit bien de celui que l'écran montrait."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or sig not in SIGNALS:
        return {"error": "demande invalide"}
    if pid in me_pids:
        return {"error": "Ce processus fait tourner Atoll lui-même : il ne peut pas être arrêté d'ici"}
    try:
        owner = os.stat(f"{proc}/{pid}").st_uid
    except OSError:
        return {"error": "Ce processus n'existe plus"}
    if owner != uid:
        return {"error": "Ce processus appartient à un autre utilisateur : Atoll ne peut arrêter que ceux du tien"}
    if token is None or start_token(pid, proc) != str(token):
        return {"error": "Ce numéro de processus a changé depuis l'affichage : recharge la liste"}
    try:
        comm = open(f"{proc}/{pid}/comm", encoding="utf-8", errors="replace").read().strip()
    except OSError:
        comm = ""
    if (comm.split(None, 1) or [""])[0] in PROTECTED:
        return {"error": f"« {comm} » est protégé"}
    try:
        killer(pid, SIGNALS[sig])
    except OSError as e:
        return {"error": str(e)}
    return {"ok": True}


def journal_args(req: dict) -> list[str] | None:
    """Arguments de journalctl à partir de filtres validés ; None si un filtre est invalide."""
    lines = req.get("lines", 200)
    if not isinstance(lines, int) or isinstance(lines, bool) or not 1 <= lines <= 1000:
        return None
    args = ["journalctl", "--no-pager", "-o", "json", "-n", str(lines)]
    prio = req.get("priority")
    if prio is not None:
        if not isinstance(prio, int) or isinstance(prio, bool) or not 0 <= prio <= 7:
            return None
        args += ["-p", str(prio)]
    unit = req.get("unit")
    if unit:
        if not isinstance(unit, str) or not UNIT_RE.match(unit):
            return None
        args += ["-u", unit]
    since = req.get("since")
    if since:
        if not isinstance(since, str) or not SINCE_RE.match(since):
            return None
        args += ["--since", f"-{since.lstrip('-')}"]
    pattern = req.get("grep")
    if pattern:
        if not isinstance(pattern, str) or len(pattern) > 100 or "\x00" in pattern:
            return None
        args += [f"--grep={pattern}", "--case-sensitive=false"]
    return args


def parse_journal(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        msg = e.get("MESSAGE")
        if isinstance(msg, list):  # message binaire : tableau d'octets
            msg = bytes(msg).decode("utf-8", "replace")
        try:
            ts = int(e.get("__REALTIME_TIMESTAMP", "0")) // 1_000_000
        except ValueError:
            ts = 0
        out.append({"t": ts, "unit": e.get("_SYSTEMD_UNIT") or e.get("SYSLOG_IDENTIFIER") or "", "prio": int(e.get("PRIORITY", 6)) if str(e.get("PRIORITY", "6")).isdigit() else 6,
                    "msg": str(msg or "")[:1000]})
    return out


async def read_journal(req: dict) -> dict:
    args = journal_args(req)
    if args is None:
        return {"error": "filtre invalide"}
    code, out = await run(*args, timeout=30)
    if code != 0 and not out.strip().startswith("{"):
        return {"error": out.strip()[-200:] or "journalctl a échoué (l'utilisateur doit être dans le groupe adm ou systemd-journal)"}
    return {"entries": parse_journal(out)}
