#!/usr/bin/env python3
"""Mises à jour du système pour Atoll (tourne en ROOT, lancé par systemd quand /run/atoll/apt apparaît ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose un mot dans la boîte aux lettres /run/atoll/apt. Ce programme ne comprend que deux mots :

  check     apt-get update, puis relève les paquets à mettre à jour
  upgrade   apt-get update, puis apt-get upgrade (jamais dist-upgrade : rien n'est supprimé, les paquets retenus restent retenus)

Il écrit son état dans /run/atoll/apt.json (lisible par tous, lu par Atoll) et le journal complet dans /run/atoll/apt.log.
La boîte aux lettres appartient à l'utilisateur de l'hôte : on n'y suit jamais un lien symbolique (O_NOFOLLOW, création exclusive).
"""
import json
import os
import re
import subprocess
import sys
import time

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # absent sous Windows (tests) ; le service tourne sous Linux
WORDS = ("check", "upgrade")
UPGRADABLE = re.compile(r"^(?P<name>[^/\s]+)/(?P<suites>\S+) (?P<new>\S+) \S+ \[upgradable from: (?P<old>[^\]]+)\]")
APT = ["apt-get", "-o", "DPkg::Lock::Timeout=180", "-o", "Dpkg::Options::=--force-confold", "-o", "Dpkg::Options::=--force-confdef"]
ENV = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C", "NEEDRESTART_MODE": "a"}


def take(name: str) -> str:
    """Lit le mot déposé (16 octets au plus) puis supprime le fichier, sans suivre de lien symbolique."""
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        word = os.read(fd, 16).decode("ascii", "ignore").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return word


def put(name: str, data: str) -> None:
    """Écrit un fichier lisible par tous : création exclusive d'un fichier temporaire puis remplacement."""
    tmp = os.path.join(BOX, f".{name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, os.path.join(BOX, name))


def parse_upgradable(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = UPGRADABLE.match(line)
        if m:
            out.append({"name": m["name"], "old": m["old"], "new": m["new"], "security": "-security" in m["suites"]})
    return out


def reboot_info(run: str = "/run") -> dict:
    pkgs = []
    try:
        pkgs = [p for p in open(os.path.join(run, "reboot-required.pkgs"), encoding="utf-8").read().split() if p]
    except OSError:
        pass
    return {"reboot_required": os.path.exists(os.path.join(run, "reboot-required")), "reboot_pkgs": pkgs}


def sh(cmd: list[str], log, timeout: int) -> int:
    log.write(f"\n$ {' '.join(cmd)}\n")
    log.flush()
    try:
        return subprocess.run(cmd, env=ENV, stdout=log, stderr=subprocess.STDOUT, timeout=timeout).returncode
    except (subprocess.TimeoutExpired, OSError) as e:
        log.write(f"\n{e}\n")
        return 1


def tail(path: str, lines: int = 25) -> list[str]:
    try:
        return open(path, encoding="utf-8", errors="replace").read().splitlines()[-lines:]
    except OSError:
        return []


def survey() -> dict:
    r = subprocess.run(["apt", "list", "--upgradable"], env=ENV, capture_output=True, text=True, timeout=120)
    return {"upgradable": parse_upgradable(r.stdout), **reboot_info()}


def main() -> int:
    action = take("apt")
    if action not in WORDS:
        return 0
    log_path = os.path.join(BOX, "apt.log")  # lu en direct par Atoll pendant l'opération
    try:
        os.unlink(log_path)
    except OSError:
        pass
    started = int(time.time())
    base = {"action": action, "started": started}
    put("apt.json", json.dumps({**base, "state": "running", **reboot_info(), "upgradable": []}))
    ok = True
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as log:
        ok = sh(APT + ["update"], log, 600) == 0
        if ok and action == "upgrade":
            ok = sh(APT + ["-y", "upgrade"], log, 3600) == 0
    try:
        data = survey()
    except (subprocess.SubprocessError, OSError):
        data, ok = {"upgradable": [], **reboot_info()}, False
    put("apt.json", json.dumps({**base, **data, "state": "done" if ok else "failed", "finished": int(time.time()),
                                "log": tail(log_path)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
