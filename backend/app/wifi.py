"""Allumer / éteindre le Wi-Fi du serveur.

Atoll n'a aucun droit sur l'hôte : il dépose `on` ou `off` dans la boîte aux lettres /ctl/wifi ; le service `atoll-wifi`
(root, scripts/atoll-wifi.py) bloque ou débloque la radio (rfkill). Éteindre est refusé sans connexion filaire (Atoll
ne serait plus joignable), ici pour le message et là-bas pour la sécurité. Administrateur seulement, audit.
L'état se lit dans /sys/class/rfkill (type wlan) et /sys/class/net.
"""
import asyncio
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import ask_host


class WifiBody(BaseModel):
    enabled: bool


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return ""


def read_wifi(sys_root: str) -> dict:
    """{present, enabled, hard, wired} : radio Wi-Fi (rfkill), interrupteur physique, connexion filaire établie."""
    root = Path(sys_root)
    radios = [d for d in sorted((root / "class/rfkill").glob("rfkill*")) if _read(d / "type") == "wlan"]
    nets = [d for d in (root / "class/net").glob("*") if (d / "device").exists() and not (d / "wireless").exists()
            and not (d / "phy80211").exists() and _read(d / "operstate") == "up"]
    return {"present": bool(radios), "enabled": bool(radios) and all(_read(d / "soft") != "1" and _read(d / "hard") != "1" for d in radios),
            "hard": any(_read(d / "hard") == "1" for d in radios), "wired": bool(nets)}


def make_router(sys_root: str, ctl_dir: str, guard, audit, read_only: bool = False, wait: float = 5.0, settle: float = 15.0) -> APIRouter:
    r = APIRouter(prefix="/api/wifi")
    lock = asyncio.Lock()
    can = lambda: bool(ctl_dir) and not read_only and os.access(ctl_dir, os.W_OK)  # noqa: E731

    @r.get("")
    def view(request: Request):
        guard(request)
        return {**read_wifi(sys_root), "can_set": can()}

    @r.post("")
    async def set_wifi(body: WifiBody, request: Request):
        who = guard(request)
        if read_only:
            await audit.record(who, "wifi", "wifi", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        now = read_wifi(sys_root)
        if not now["present"]:
            raise HTTPException(404, "Aucune radio Wi-Fi sur ce serveur")
        if not body.enabled and not now["wired"]:
            raise HTTPException(409, "Aucune connexion filaire : Atoll ne serait plus joignable")
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        async with lock:
            st = await ask_host(Path(ctl_dir), "wifi", "on" if body.enabled else "off", "atoll-wifi", wait, settle)
        await audit.record(who, "wifi", "on" if body.enabled else "off", "ok" if st.get("ok") else "failed", str(st.get("message", ""))[:150])
        if not st.get("ok"):
            raise HTTPException(409, str(st.get("message") or "Échec"))
        return {**read_wifi(sys_root), "can_set": True}

    return r

