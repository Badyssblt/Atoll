#!/usr/bin/env python3
"""Performance du processeur pour Atoll (tourne en ROOT, lancé par systemd ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose un mot dans /run/atoll/perf. Ce programme ne comprend que trois mots :

  quiet      silencieux : turbo coupé, fréquence plafonnée à 70 %  (le serveur chauffe et fait le moins de bruit)
  balanced   équilibré  : turbo coupé, fréquence maximale normale
  full       performance : turbo permis (réglage d'origine)

Il écrit dans /sys (intel_pstate, ou cpufreq pour les autres processeurs) et garde le dernier choix dans /var/lib/atoll/perf-mode, pour le
rétablir au démarrage (`atoll-perf.py boot`). Atoll relit l'état directement dans /sys.
"""
import os
import sys
from pathlib import Path

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
SYS = Path(os.environ.get("ATOLL_SYS", "/sys/devices/system/cpu"))
STATE = Path(os.environ.get("ATOLL_PERF_STATE", "/var/lib/atoll/perf-mode"))
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # absent sous Windows (tests) ; le service tourne sous Linux
MODES = {"quiet": (True, 70), "balanced": (True, 100), "full": (False, 100)}  # (turbo coupé, % de la fréquence maximale)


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


def write(path: Path, value) -> bool:
    try:
        path.write_text(str(value))
        return True
    except OSError:
        return False


def apply(mode: str) -> bool:
    """Applique un mode ; renvoie False si aucun réglage n'a pu être écrit (processeur sans ces interfaces)."""
    no_turbo, pct = MODES[mode]
    done = False
    ps = SYS / "intel_pstate"
    if (ps / "no_turbo").exists():
        done = write(ps / "no_turbo", int(no_turbo)) or done
        done = write(ps / "max_perf_pct", pct) or done
    else:
        boost = SYS / "cpufreq" / "boost"  # AMD et autres : « boost » est l'inverse de no_turbo
        if boost.exists():
            done = write(boost, int(not no_turbo)) or done
        for cpu in sorted(SYS.glob("cpu[0-9]*/cpufreq")):
            try:
                top = int((cpu / "cpuinfo_max_freq").read_text())
            except (OSError, ValueError):
                continue
            done = write(cpu / "scaling_max_freq", top * pct // 100) or done
    return done


def remember(mode: str) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(mode)


def main(argv: list[str]) -> int:
    if len(argv) > 1 and argv[1] == "boot":  # rétablit le dernier choix après un redémarrage
        try:
            mode = STATE.read_text().strip()
        except OSError:
            return 0
        if mode in MODES:
            apply(mode)
        return 0
    mode = take("perf")
    if mode in MODES and apply(mode):
        remember(mode)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
