import importlib.util
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.perf import KEEP_DAYS, TempLog, make_router, read_state

spec = importlib.util.spec_from_file_location("atoll_perf", Path(__file__).parents[2] / "scripts" / "atoll-perf.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def intel(root: Path, no_turbo=0, pct=100):
    d = root / "intel_pstate"
    d.mkdir(parents=True)
    (d / "no_turbo").write_text(str(no_turbo))
    (d / "max_perf_pct").write_text(str(pct))


def test_state_maps_the_cpu_settings_to_a_mode(tmp_path):
    intel(tmp_path, 0, 100)
    assert read_state(str(tmp_path)) == {"driver": "intel_pstate", "mode": "full", "no_turbo": False, "max_pct": 100}
    (tmp_path / "intel_pstate/no_turbo").write_text("1")
    assert read_state(str(tmp_path))["mode"] == "balanced"
    (tmp_path / "intel_pstate/max_perf_pct").write_text("70")
    assert read_state(str(tmp_path))["mode"] == "quiet"
    (tmp_path / "intel_pstate/max_perf_pct").write_text("55")
    assert read_state(str(tmp_path))["mode"] == "custom"  # réglé à la main : on ne devine pas


def test_state_without_any_interface_and_with_cpufreq_only(tmp_path):
    assert read_state(str(tmp_path / "absent"))["driver"] is None
    f = tmp_path / "cpu0/cpufreq"
    f.mkdir(parents=True)
    (f / "cpuinfo_max_freq").write_text("4000000")
    (f / "scaling_max_freq").write_text("2800000")
    (tmp_path / "cpufreq").mkdir()
    (tmp_path / "cpufreq/boost").write_text("0")
    assert read_state(str(tmp_path)) == {"driver": "cpufreq", "mode": "quiet", "no_turbo": True, "max_pct": 70}


@pytest.mark.parametrize("mode,no_turbo,pct", [("quiet", "1", "70"), ("balanced", "1", "100"), ("full", "0", "100")])
def test_service_writes_the_three_modes_and_remembers_the_choice(tmp_path, monkeypatch, mode, no_turbo, pct):
    cpu, box = tmp_path / "cpu", tmp_path / "box"
    intel(cpu)
    box.mkdir()
    monkeypatch.setattr(script, "SYS", cpu)
    monkeypatch.setattr(script, "BOX", str(box))
    monkeypatch.setattr(script, "STATE", tmp_path / "state/perf-mode")
    (box / "perf").write_text(mode)
    assert script.main(["atoll-perf"]) == 0
    assert (cpu / "intel_pstate/no_turbo").read_text() == no_turbo and (cpu / "intel_pstate/max_perf_pct").read_text() == pct
    assert script.STATE.read_text() == mode and not (box / "perf").exists()


def test_service_ignores_unknown_words_and_restores_at_boot(tmp_path, monkeypatch):
    cpu, box = tmp_path / "cpu", tmp_path / "box"
    intel(cpu)
    box.mkdir()
    monkeypatch.setattr(script, "SYS", cpu)
    monkeypatch.setattr(script, "BOX", str(box))
    monkeypatch.setattr(script, "STATE", tmp_path / "perf-mode")
    (box / "perf").write_text("echo hi; reboot")
    script.main(["atoll-perf"])
    assert (cpu / "intel_pstate/no_turbo").read_text() == "0" and not script.STATE.exists()  # mot inconnu : rien n'est touché
    script.STATE.write_text("quiet")
    script.main(["atoll-perf", "boot"])
    assert (cpu / "intel_pstate/no_turbo").read_text() == "1" and (cpu / "intel_pstate/max_perf_pct").read_text() == "70"
    script.STATE.write_text("n'importe quoi")
    (cpu / "intel_pstate/no_turbo").write_text("0")
    script.main(["atoll-perf", "boot"])
    assert (cpu / "intel_pstate/no_turbo").read_text() == "0"  # choix mémorisé illisible : rien n'est appliqué


def test_temperature_log_groups_prunes_and_skips_missing_values(tmp_path):
    log = TempLog(str(tmp_path / "db"))
    now = 1_000_000
    for i in range(120):  # deux heures, un relevé par minute
        log.add(now - i * 60, 50 + (i % 7), 10.0)
    log.add(now, None, 5.0)  # sans température : ignoré
    assert len(log.series(1, now=now)) <= 240 and len(log.series(1, now=now)) >= 59
    two_h = log.series(24, now=now)
    assert max(p["temp"] for p in two_h) == 56 and two_h == sorted(two_h, key=lambda p: p["t"])
    log.add(now + KEEP_DAYS * 86400 + 60, 40.0, 1.0)  # un relevé bien plus tard : les vieux sont purgés
    assert log.series(168, now=now + KEEP_DAYS * 86400 + 60) == [{"t": now + KEEP_DAYS * 86400 + 60, "temp": 40.0, "cpu": 1.0}]


class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *entry):
        self.entries.append(entry)


def client(tmp_path, admin=True, read_only=False, ctl=True, driver=True):
    cpu = tmp_path / "cpu"
    if driver:
        intel(cpu, 1, 100)
    box = tmp_path / "box"
    box.mkdir()
    audit = FakeAudit()

    def guard(request):
        if not admin:
            raise HTTPException(403, "Réservé à l'administrateur")
        return "badyss"

    app = FastAPI()
    app.include_router(make_router(TempLog(str(tmp_path / "db")), str(cpu), str(box) if ctl else "", guard, audit, read_only, wait=0.5))
    return TestClient(app), audit, box


def fake_service(box):
    seen = []

    def run():
        end = time.time() + 2
        while time.time() < end:
            if (box / "perf").exists():
                seen.append((box / "perf").read_text())
                (box / "perf").unlink()
                return
            time.sleep(0.02)

    t = threading.Thread(target=run)
    t.start()
    return seen, t


def test_api_reads_state_and_hands_a_mode_to_the_host_service(tmp_path):
    c, audit, box = client(tmp_path)
    v = c.get("/api/perf?hours=6").json()
    assert v["mode"] == "balanced" and v["can_set"] is True and v["hours"] == 6 and v["series"] == []
    assert c.get("/api/perf?hours=5").status_code == 400
    seen, t = fake_service(box)
    assert c.post("/api/perf/mode", json={"mode": "quiet"}).status_code == 200
    t.join()
    assert seen == ["quiet"] and audit.entries == [("badyss", "perf-mode", "quiet", "ok", "Silencieux")]
    assert c.post("/api/perf/mode", json={"mode": "turbo-max"}).status_code == 400


@pytest.mark.parametrize("kw,status", [({"admin": False}, 403), ({"read_only": True}, 403), ({"ctl": False}, 503), ({"driver": False}, 409)])
def test_mode_refusals_leave_no_trace(tmp_path, kw, status):
    c, audit, box = client(tmp_path, **kw)
    assert c.post("/api/perf/mode", json={"mode": "quiet"}).status_code == status
    assert not (box / "perf").exists()
    assert c.get("/api/perf").status_code == 200  # la lecture reste permise à tous
    if "admin" not in kw:
        assert c.get("/api/perf").json()["can_set"] is False
