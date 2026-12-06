import asyncio
from types import SimpleNamespace

from app.alerts import Alerts


def disk(percent, error=False):
    return {"label": "Système", "path": "/", "error": error, "percent": percent}


def svc(name, status="running"):
    return {"name": name, "status": status}


def build(ok=True):
    sent, failed = [], []
    monitor = SimpleNamespace(snapshot={"disks": [disk(50)]})
    collector = SimpleNamespace(snapshot={"services": [svc("jellyfin")]})
    backups = SimpleNamespace(failed_runs=lambda since: list(failed))

    async def send(text):
        sent.append(text)
        return ok

    a = Alerts("http://ntfy/x", 90, monitor, collector, backups, send=send)
    return a, monitor, collector, sent, failed


def tick(a):
    asyncio.run(a.tick())


def test_quiet_when_all_is_fine():
    a, _, _, sent, _ = build()
    tick(a)
    assert sent == []


def test_disk_alert_once_then_again_after_recovery():
    a, monitor, _, sent, _ = build()
    monitor.snapshot = {"disks": [disk(93.5)]}
    tick(a)
    tick(a)
    assert sent == ["Disque Système plein à 93.5 %"]  # pas de répétition
    monitor.snapshot = {"disks": [disk(40)]}
    tick(a)
    monitor.snapshot = {"disks": [disk(95)]}
    tick(a)
    assert len(sent) == 2  # revenu après résolution : renvoyé


def test_unreadable_disk_is_not_an_alert():
    a, monitor, _, sent, _ = build()
    monitor.snapshot = {"disks": [disk(None, error=True)]}
    tick(a)
    assert sent == []


def test_stopped_and_unhealthy_containers():
    a, _, collector, sent, _ = build()
    collector.snapshot = {"services": [svc("jellyfin", "stopped"), svc("forgejo", "warning"), svc("ok")]}
    tick(a)
    assert sent == ["Conteneur jellyfin : arrêté\nConteneur forgejo : en erreur"]


def test_failed_backup_reported_with_error():
    a, _, _, sent, failed = build()
    failed.append(("Mes projets", "source introuvable"))
    tick(a)
    assert sent == ["Sauvegarde « Mes projets » échouée : source introuvable"]


def test_send_failure_is_retried():
    a, monitor, _, sent, _ = build(ok=False)
    monitor.snapshot = {"disks": [disk(99)]}
    tick(a)
    tick(a)
    assert len(sent) == 2  # l'envoi a échoué : l'alerte reste « nouvelle »


def drive(**kw):
    return {"device": "/dev/nvme0", "model": "INTEL SSD", "passed": True, "temperature": 40, "wear": 3, "errors": 0, **kw}


def test_healthy_drive_and_cool_cpu_are_quiet():
    a, monitor, _, sent, _ = build()
    monitor.snapshot = {"disks": [], "cpu": {"temperature": 60}, "drives": [drive()]}
    tick(a)
    assert sent == []


def test_drive_and_cpu_problems():
    a, monitor, _, sent, _ = build()
    monitor.snapshot = {"disks": [], "cpu": {"temperature": 91.5},
                        "drives": [drive(passed=False, errors=2, wear=95, temperature=70)]}
    tick(a)
    assert len(sent) == 1
    for part in ("Processeur à 91.5 °C", "SMART est en échec", "2 erreur(s)", "usé à 95 %", "à 70 °C"):
        assert part in sent[0]
    tick(a)
    assert len(sent) == 1  # pas de répétition tant que ça dure


def test_events_are_recorded_even_without_ntfy():
    from app.events import Events
    a, monitor, collector, sent, failed = build()
    ev = Events(":memory:")
    a.events = ev
    monitor.snapshot = {"disks": [disk(95)]}
    tick(a)
    tick(a)  # même problème : pas de doublon
    assert [e["text"] for e in ev.recent()] == ["Disque Système plein à 95 %"]
    nourl = Alerts("", 90, monitor, collector, SimpleNamespace(failed_runs=lambda s: []), events=ev)
    collector.snapshot = {"services": [svc("x", "stopped")]}
    tick(nourl)
    assert any("Conteneur x" in e["text"] for e in ev.recent())


def test_events_are_pruned():
    from app.events import Events, KEEP_ROWS
    ev = Events(":memory:")
    for i in range(KEEP_ROWS + 20):
        ev.add("alerte", f"n{i}")
    assert len(ev.recent(1000)) == KEEP_ROWS
    ev.add("alerte", "vieux", now=1)
    ev.add("alerte", "récent")  # l'élagage se fait à chaque ajout
    assert all(e["text"] != "vieux" for e in ev.recent(1000))


def test_power_cut_alert_fires_once_and_rearms():
    from app.alerts import Alerts
    sent = []

    async def send(text):
        sent.append(text)
        return True
    ups = {"name": "ups1", "model": "APC Back-UPS", "percent": 80, "on_battery": False, "low": False, "state": "sur secteur", "minutes": None}
    monitor = SimpleNamespace(snapshot={"disks": [], "power": [ups]})
    alerts = Alerts("", 90, monitor, SimpleNamespace(snapshot=None), SimpleNamespace(failed_runs=lambda since: []), send=send)
    asyncio.run(alerts.tick())
    assert sent == []
    monitor.snapshot["power"] = [{**ups, "on_battery": True, "state": "décharge", "minutes": 25, "percent": 79}]
    asyncio.run(alerts.tick())
    asyncio.run(alerts.tick())
    assert sent == ["Coupure de courant : APC Back-UPS sur batterie (79 %, ~25 min restantes)"]
