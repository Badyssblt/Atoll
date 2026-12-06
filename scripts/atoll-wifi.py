#!/usr/bin/env python3
"""Wi-Fi allumé / éteint pour Atoll (tourne en ROOT, lancé par systemd quand /run/atoll/wifi apparaît ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose un mot dans la boîte aux lettres /run/atoll/wifi. Ce programme ne comprend que :

  on    débloque la radio Wi-Fi (rfkill, type wlan)
  off   la bloque, mais seulement si une connexion filaire est établie : sinon Atoll ne serait plus joignable

Le blocage passe par /sys/class/rfkill/rfkillN/soft ; systemd-rfkill le garde d'un démarrage à l'autre.
État écrit dans /run/atoll/wifi.json (lisible par tous). Jamais de lien symbolique suivi.
"""
import json
import os
import sys
import time

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
SYS = os.environ.get("ATOLL_SYS", "/sys")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def take(name: str) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, 16).decode("ascii", "ignore").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return text


def put(path: str, data: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def read(path: str) -> str:
    try:
        return open(path, encoding="ascii", errors="ignore").read().strip()
    except OSError:
        return ""


def radios() -> list[str]:
    root = os.path.join(SYS, "class/rfkill")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [os.path.join(root, n) for n in names if n.startswith("rfkill") and read(os.path.join(root, n, "type")) == "wlan"]


def wired_up() -> bool:
    """Une carte réseau physique (elle a un « device »), ni Wi-Fi ni virtuelle, avec un lien établi."""
    root = os.path.join(SYS, "class/net")
    try:
        names = os.listdir(root)
    except OSError:
        return False
    return any(os.path.exists(os.path.join(root, n, "device")) and not os.path.exists(os.path.join(root, n, "wireless"))
               and not os.path.exists(os.path.join(root, n, "phy80211")) and read(os.path.join(root, n, "operstate")) == "up" for n in names)


def apply(order: str) -> str:
    """Exécute l'ordre ; renvoie le message affiché. Lève ValueError pour un ordre refusé."""
    if order not in ("on", "off"):
        raise ValueError("Ordre inconnu.")
    found = radios()
    if not found:
        raise ValueError("Aucune radio Wi-Fi sur ce serveur.")
    if order == "off" and not wired_up():
        raise ValueError("Aucune connexion filaire : Atoll ne serait plus joignable.")
    for r in found:
        with open(os.path.join(r, "soft"), "w", encoding="ascii") as f:
            f.write("1" if order == "off" else "0")
    if order == "on" and any(read(os.path.join(r, "hard")) == "1" for r in found):
        raise ValueError("Wi-Fi coupé par l'interrupteur physique de la machine.")
    return "Wi-Fi éteint" if order == "off" else "Wi-Fi allumé"


def main() -> int:
    order = take("wifi")
    if not order:
        return 0
    try:
        message, ok = apply(order), True
    except (ValueError, OSError) as e:
        message, ok = str(e) or "Échec.", False
    put(os.path.join(BOX, "wifi.json"), json.dumps({"ok": ok, "message": message, "at": int(time.time())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
