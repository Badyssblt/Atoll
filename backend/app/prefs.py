"""Réglages modifiables depuis l'interface (écran Réglages et assistant de première connexion).

Seuls quelques réglages « sûrs » le sont : ce qui touche aux droits du conteneur (montages, socket Docker, ports) reste
dans la configuration de l'hôte (fichier .env, commande `atoll`), pour qu'Atoll ne puisse pas élargir ses propres droits.
Une valeur enregistrée ici l'emporte sur la variable d'environnement ; sans valeur, l'environnement s'applique.
"""
import os
import sqlite3
import time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .files import make_admin_scope

SCHEMA = "CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
KEYS = ("trash_days", "timezone", "host_write")


def set_timezone(name: str) -> None:
    """Fuseau du processus (horaires des sauvegardes). Sans effet sur Windows (pas de tzset) hors variable TZ."""
    os.environ["TZ"] = name
    if hasattr(time, "tzset"):
        time.tzset()


def clean(key: str, value):
    """Valeur validée et normalisée, ou HTTPException 400."""
    if key == "trash_days":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
            raise HTTPException(400, "Corbeille : de 1 à 365 jours")
        return value
    if key == "timezone":
        try:
            ZoneInfo(str(value))
        except Exception as e:  # noqa: BLE001 — ZoneInfoNotFoundError, ValueError, OSError selon la plate-forme
            raise HTTPException(400, "Fuseau horaire inconnu") from e
        return str(value)
    if key == "host_write":
        if not isinstance(value, bool):
            raise HTTPException(400, "Valeur booléenne attendue")
        return value
    raise HTTPException(400, f"Réglage inconnu : {key}")


class Prefs:
    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()

    def stored(self) -> dict:
        out = {}
        for k, v in self._db.execute("SELECT key, value FROM prefs").fetchall():
            if k not in KEYS:
                continue
            out[k] = (v == "1") if k == "host_write" else int(v) if k == "trash_days" else v
        return out

    def set(self, key: str, value) -> None:
        self._db.execute("INSERT INTO prefs (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         (key, "1" if value is True else "0" if value is False else str(value)))
        self._db.commit()

    def close(self) -> None:
        self._db.close()


class SettingsBody(BaseModel):
    values: dict


def make_router(prefs: Prefs, current, apply, info, scope, auth, audit, read_only: bool) -> APIRouter:
    """`current()` : valeurs effectives ; `apply(key, value)` : les met en œuvre ; `info(admin)` : état en lecture seule."""
    r = APIRouter(prefix="/api/settings")
    admin_scope = make_admin_scope(scope, auth)

    @r.get("")
    def read(request: Request):
        _, who = admin_scope(request)
        return {"values": current(), "info": info(auth.enabled)}

    @r.put("")
    async def write(body: SettingsBody, request: Request):
        _, who = admin_scope(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        new = {k: clean(k, v) for k, v in body.values.items()}
        for k, v in new.items():
            prefs.set(k, v)
            apply(k, v)
        await audit.record(who, "settings", ", ".join(new) or "-", "ok", ", ".join(f"{k}={v}" for k, v in new.items()))
        return {"values": current()}

    return r
