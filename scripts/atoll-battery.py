#!/usr/bin/env python3
"""Seuil de charge de la batterie pour Atoll (tourne en ROOT, lancé par systemd quand /run/atoll/battery apparaît ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne dans la boîte aux lettres /run/atoll/battery. Ce programme ne comprend que :

  limit NOM POURCENT   la batterie NOM (BAT0, BAT1…) cessera de charger à POURCENT (50 à 100 ; 100 = sans limite)

NOM est revérifié contre /sys/class/power_supply (batterie qui expose charge_control_end_threshold), POURCENT est borné ici.
Le choix est gardé dans /var/lib/atoll/battery.json et réappliqué au démarrage (le noyau l'oublie) : sans boîte aux lettres,
le programme ne fait que réappliquer. État écrit dans /run/atoll/battery.json (lisible par tous). Jamais de lien symbolique suivi.
"""
import json
import os
import re
import sys
import time

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
SYS = os.environ.get("ATOLL_SYS", "/sys/class/power_supply")
STATE = os.environ.get("ATOLL_STATE", "/var/lib/atoll/battery.json")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
NAME = re.compile(r"^[A-Za-z0-9_]{1,20}$")
FILE = "charge_control_end_threshold"


def take(name: str) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, 64).decode("ascii", "ignore").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return text


def put(path: str, data: str, mode: int = 0o644) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def apply(name: str, percent: int) -> None:
    """Écrit le seuil dans le noyau. Lève ValueError pour un ordre refusé."""
    if not NAME.match(name) or not 50 <= percent <= 100:
        raise ValueError("Ordre invalide (batterie ou pourcentage).")
    target = os.path.join(SYS, name, FILE)
    if not os.path.isfile(target):
        raise ValueError("Cette batterie ne permet pas de limiter la charge.")
    with open(target, "w", encoding="ascii") as f:
        f.write(str(percent))


def saved() -> dict:
    try:
        data = json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, int)} if isinstance(data, dict) else {}


def main() -> int:
    line = take("battery")
    keep = saved()
    if not line:  # démarrage : on remet les seuils choisis
        for name, pct in keep.items():
            try:
                apply(name, pct)
            except (ValueError, OSError):
                pass
        return 0
    parts = line.split()
    try:
        if len(parts) != 3 or parts[0] != "limit" or not parts[2].isdigit():
            raise ValueError("Ordre inconnu.")
        apply(parts[1], int(parts[2]))
        keep[parts[1]] = int(parts[2])
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        put(STATE, json.dumps(keep), 0o600)
        message, ok = f"{parts[1]} : charge limitée à {parts[2]} %" if int(parts[2]) < 100 else f"{parts[1]} : plus de limite", True
    except (ValueError, OSError) as e:
        message, ok = str(e) or "Échec.", False
    put(os.path.join(BOX, "battery.json"), json.dumps({"ok": ok, "message": message, "at": int(time.time())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
