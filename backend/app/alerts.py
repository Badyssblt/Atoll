"""Alertes : disque presque plein, conteneur tombé, sauvegarde échouée → une notification ntfy.

Une alerte n'est envoyée qu'à son apparition (pas à chaque passage) ; si le problème disparaît puis revient, elle repart.
"""
import time

import httpx


class Alerts:
    def __init__(self, url: str, disk_percent: float, monitor, collector, backups, send=None):
        self.url, self.disk_percent = url, disk_percent
        self.monitor, self.collector, self.backups = monitor, collector, backups
        self.send = send or self._post
        self.active: set[str] = set()
        self.since = time.time()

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
        for s in (self.collector.snapshot or {}).get("services", []):
            if s["status"] in ("stopped", "warning"):  # shortcut: un conteneur arrêté exprès alerte aussi, à ajouter : liste d'exceptions
                found[f"svc:{s['name']}"] = f"Conteneur {s['name']} : {'arrêté' if s['status'] == 'stopped' else 'en erreur'}"
        return found

    async def tick(self) -> None:
        now, started = self.problems(), time.time()
        new = [msg for key, msg in now.items() if key not in self.active]
        new += [f"Sauvegarde « {name} » échouée : {err}" for name, err in self.backups.failed_runs(self.since)]
        if new and not await self.send("\n".join(new)):
            return  # envoi raté : on garde l'état, la prochaine passe réessaie
        self.active, self.since = set(now), started
