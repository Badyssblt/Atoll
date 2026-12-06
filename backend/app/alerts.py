"""Alertes : disque presque plein ou en mauvaise santé (SMART), processeur trop chaud, conteneur tombé, sauvegarde échouée → une notification ntfy.

Une alerte n'est envoyée qu'à son apparition (pas à chaque passage) ; si le problème disparaît puis revient, elle repart.
"""
import time

import httpx

DRIVE_TEMP, DRIVE_WEAR = 65, 90  # °C et % d'usure NVMe ; shortcut: constantes, à passer en réglage si besoin

class Alerts:
    def __init__(self, url: str, disk_percent: float, monitor, collector, backups, send=None, temp_celsius: float = 85.0, events=None, offsite=None, push=None):
        self.url, self.disk_percent, self.temp_celsius = url, disk_percent, temp_celsius
        self.monitor, self.collector, self.backups = monitor, collector, backups
        self.send = send or (self._post if url else self._none)
        self.events = events
        self.push = push  # async (titre, texte) : Web Push vers la PWA
        self.offsite = offsite  # () -> texte du problème de la copie hors site, ou None
        self.active: set[str] = set()
        self.since = time.time()

    async def _none(self, text: str) -> bool:
        return True  # pas d'ntfy : l'historique d'Atoll suffit

    async def _post(self, text: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                return (await c.post(self.url, content=text.encode(), headers={"Title": "Atoll"})).is_success
        except httpx.HTTPError:
            return False

    def problems(self) -> dict[str, str]:
        found = {}
        for d in (self.monitor.snapshot or {}).get("disks", []):
            if not d["error"] and (d["percent"] or 0) >= self.disk_percent:
                found[f"disk:{d['path']}"] = f"Disque {d['label']} plein à {d['percent']} %"
        snap = self.monitor.snapshot or {}
        cpu = (snap.get("cpu") or {}).get("temperature")
        if cpu is not None and cpu >= self.temp_celsius:
            found["temp:cpu"] = f"Processeur à {cpu} °C"
        for u in snap.get("power", []):  # batterie ou onduleur : coupure de courant, charge basse
            name, pct = u["model"] or u["name"], u["percent"]
            left = f", ~{u['minutes']} min restantes" if u.get("minutes") else ""
            if u["on_battery"]:
                found[f"power:{u['name']}"] = f"Coupure de courant : {name} sur batterie ({pct if pct is not None else '?'} %{left})"
            elif u.get("low") or (pct is not None and pct <= 15 and u["state"] == "décharge"):
                found[f"powerlow:{u['name']}"] = f"{name} : batterie faible ({pct} %)"
        for d in snap.get("drives", []):
            name, key = d["model"] or d["device"], d["device"]
            if d["passed"] is False:
                found[f"smart:{key}"] = f"Disque {name} : le contrôle SMART est en échec, sauvegarde-le sans attendre"
            if (d["errors"] or 0) > 0:  # compteur cumulé du disque : alerte une fois à l'apparition, puis après un redémarrage d'Atoll
                found[f"errors:{key}"] = f"Disque {name} : {d['errors']} erreur(s) de média ou secteur(s) défectueux"
            if (d["wear"] or 0) >= DRIVE_WEAR:
                found[f"wear:{key}"] = f"Disque {name} usé à {d['wear']} %"
            if (d["temperature"] or 0) >= DRIVE_TEMP:
                found[f"dtemp:{key}"] = f"Disque {name} à {d['temperature']} °C"
        for s in (self.collector.snapshot or {}).get("services", []):
            if s["status"] in ("stopped", "warning"):  # shortcut: un conteneur arrêté exprès alerte aussi, à ajouter : liste d'exceptions
                found[f"svc:{s['name']}"] = f"Conteneur {s['name']} : {'arrêté' if s['status'] == 'stopped' else 'en erreur'}"
        if self.offsite and (text := self.offsite()):
            found["offsite"] = text
        return found

    async def tick(self) -> None:
        now, started = self.problems(), time.time()
        new = [msg for key, msg in now.items() if key not in self.active]
        new += [f"Sauvegarde « {name} » échouée : {err}" for name, err in self.backups.failed_runs(self.since)]
        if new and not await self.send("\n".join(new)):
            return  # envoi raté : on garde l'état, la prochaine passe réessaie
        for m in new:
            if self.events:
                self.events.add("alerte", m)
        if new and self.push:
            await self.push("Alerte Atoll", "\n".join(new))
        self.active, self.since = set(now), started
