"""Batterie et onduleur : état de charge, coupure de courant, autonomie restante.

Deux sources, lecture seule :
- le noyau (`/sys/class/power_supply`) : portable utilisé en serveur, onduleur USB reconnu par le noyau ;
- NUT (`upsc`), lu par le service `atoll-services` de l'hôte (jamais par Atoll lui-même), pour les onduleurs gérés par NUT.
Une source NUT remplace les onduleurs du noyau (même appareil vu deux fois).
"""
import time
from pathlib import Path

CACHE_SECONDS = 15.0
STATUS = {"charging": "charge", "discharging": "décharge", "full": "chargée", "not charging": "chargée"}


def _read(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _int(v: str | None) -> int | None:
    try:
        return int(float(v)) if v not in (None, "") else None
    except ValueError:
        return None


def read_supplies(sys_root: str | Path) -> list[dict]:
    """Batteries et onduleurs vus par le noyau (les batteries d'accessoires, « scope: Device », sont ignorées)."""
    out = []
    for d in sorted(Path(sys_root, "class/power_supply").glob("*")):
        kind = (_read(d / "type") or "").lower()
        if kind not in ("battery", "ups") or _read(d / "scope") == "Device":
            continue
        percent = _int(_read(d / "capacity"))
        status = (_read(d / "status") or "unknown").lower()
        minutes = None
        if status == "discharging":
            tte = _int(_read(d / "time_to_empty_now"))
            now, rate = _int(_read(d / "energy_now") or _read(d / "charge_now")), _int(_read(d / "power_now") or _read(d / "current_now"))
            minutes = tte // 60 if tte and tte > 0 else round(now * 60 / rate) if now and rate and rate > 0 else None
        limit = _int(_read(d / "charge_control_end_threshold"))
        out.append({"name": d.name, "can_limit": limit is not None, "limit": limit, "kind": "ups" if kind == "ups" else "battery", "model": _read(d / "model_name") or "",
                    "percent": percent, "state": STATUS.get(status, "inconnu"), "on_battery": status == "discharging",
                    "low": False, "minutes": minutes, "load": None, "source": "noyau"})
    return out


def parse_upsc(name: str, text: str) -> dict | None:
    """Sortie de `upsc NOM@localhost` (lignes « variable: valeur »). None si l'onduleur ne répond pas."""
    v = {}
    for line in text.splitlines():
        k, sep, val = line.partition(": ")
        if sep:
            v[k.strip()] = val.strip()
    flags = (v.get("ups.status") or "").split()
    if not flags:
        return None
    runtime = _int(v.get("battery.runtime"))
    return {"name": name, "kind": "ups", "model": v.get("ups.model") or v.get("device.model") or "",
            "percent": _int(v.get("battery.charge")), "on_battery": "OB" in flags, "low": "LB" in flags or "RB" in flags,
            "state": "décharge" if "OB" in flags else "charge" if "CHRG" in flags else "sur secteur",
            "minutes": runtime // 60 if runtime is not None else None, "load": _int(v.get("ups.load")), "source": "NUT"}


class PowerReader:
    """Relevé batterie / onduleur, gardé 15 s (le moniteur échantillonne toutes les 3 s). `nut` : async () -> list[dict] (service de l'hôte)."""

    def __init__(self, sys_root: str, nut=None):
        self.sys_root, self.nut = sys_root, nut
        self._at, self._cache = float("-inf"), []

    async def read(self) -> list[dict]:
        now = time.monotonic()
        if now - self._at < CACHE_SECONDS:
            return self._cache
        self._at = now
        supplies = read_supplies(self.sys_root)
        try:
            nut = await self.nut() if self.nut else []
        except Exception:  # noqa: BLE001 — service de l'hôte absent ou en échec : on garde les sources du noyau
            nut = []
        self._cache = nut + [s for s in supplies if not (nut and s["kind"] == "ups")]
        return self._cache
