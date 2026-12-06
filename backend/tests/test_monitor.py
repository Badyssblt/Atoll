import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.monitor import (
    SystemMonitor, cpu_percent, parse_cpu_times, parse_meminfo, parse_nvidia,
    pick_cpu_temp, read_disks, read_drives, read_temperatures,
)

from .conftest import BASE

STAT1 = "cpu  1000 0 500 8000 500 0 0 0 0 0\ncpu0 1 2 3 4\n"
STAT2 = "cpu  1300 0 700 8400 600 0 0 0 0 0\n"
MEMINFO = """MemTotal:       16000000 kB
MemFree:         1000000 kB
MemAvailable:    6000000 kB
SwapTotal:       2000000 kB
SwapFree:        1500000 kB
"""
NVIDIA = "NVIDIA GeForce RTX 3060, 11, 1200, 12288, 54, 35.20, 170.00, [N/A]\n"


def test_cpu_percent_from_two_samples():
    a, b = parse_cpu_times(STAT1), parse_cpu_times(STAT2)
    # total +1000, inactif +500 (idle 400 + iowait 100) → 500/1000 = 50 %
    assert cpu_percent(a, b) == 50.0
    assert cpu_percent(a, a) is None


def test_meminfo():
    m = parse_meminfo(MEMINFO)
    assert m["total"] == 16_000_000 * 1024
    assert m["used"] == 10_000_000 * 1024 and m["percent"] == 62.5
    assert m["swap_used"] == 500_000 * 1024


def test_nvidia_parsing_with_unsupported_value():
    g = parse_nvidia(NVIDIA)[0]
    assert g["name"] == "NVIDIA GeForce RTX 3060" and g["utilization"] == 11.0
    assert g["memory_used"] == 1200 * 1024**2 and g["fan"] is None
    assert parse_nvidia("") == [] and parse_nvidia("ligne incomplète, 1") == []


def make_hwmon(root, idx, chip, sensors):
    d = root / "class/hwmon" / f"hwmon{idx}"
    d.mkdir(parents=True)
    (d / "name").write_text(chip)
    for n, (label, milli) in enumerate(sensors, 1):
        (d / f"temp{n}_input").write_text(str(milli))
        if label:
            (d / f"temp{n}_label").write_text(label)


def test_temperatures_hwmon_and_cpu_pick(tmp_path):
    make_hwmon(tmp_path, 0, "nvme", [("Composite", 41850)])
    make_hwmon(tmp_path, 1, "coretemp", [("Package id 0", 62000), ("Core 0", 60000)])
    temps = read_temperatures(tmp_path)
    assert {"chip": "nvme", "hw": "hwmon0", "label": "Composite", "value": 41.9} in temps
    assert pick_cpu_temp(temps) == 62.0


def test_temperatures_fall_back_to_thermal_zones(tmp_path):
    z = tmp_path / "class/thermal/thermal_zone0"
    z.mkdir(parents=True)
    (z / "temp").write_text("48000")
    (z / "type").write_text("cpu_thermal")
    temps = read_temperatures(tmp_path)
    assert temps == [{"chip": "thermal", "label": "cpu_thermal", "value": 48.0}]
    assert pick_cpu_temp(temps) == 48.0


def test_no_sensors_gives_empty(tmp_path):
    assert read_temperatures(tmp_path) == [] and pick_cpu_temp([]) is None


def test_disks_ok_and_missing(tmp_path):
    d = read_disks([(str(tmp_path), "Test"), (str(tmp_path / "absent"), "Absent")])
    assert d[0]["label"] == "Test" and d[0]["total"] > 0 and 0 <= d[0]["percent"] <= 100
    assert d[1] == {"label": "Absent", "path": str(tmp_path / "absent"), "error": True}


def test_disk_paths_setting():
    s = Settings(disk_paths="/=Système, /mnt/jeu=Jeu ,/srv")
    assert s.disks == [("/", "Système"), ("/mnt/jeu", "Jeu"), ("/srv", "/srv")]


@pytest.fixture
def fake_host(tmp_path):
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc/stat").write_text(STAT1)
    (tmp_path / "proc/meminfo").write_text(MEMINFO)
    (tmp_path / "proc/loadavg").write_text("0.52 0.40 0.30 1/200 999\n")
    (tmp_path / "proc/uptime").write_text("1036800.55 5000.0\n")
    make_hwmon(tmp_path / "sys", 0, "coretemp", [("Package id 0", 62000)])
    return tmp_path


def monitor_for(host, nvidia=NVIDIA):
    async def runner(cmd):
        assert cmd[0] == "nvidia-smi"  # seule commande lancée
        return nvidia

    return SystemMonitor(str(host / "proc"), str(host / "sys"), [(str(host), "Test")], runner=runner)


async def test_sample_collects_everything(fake_host):
    m = monitor_for(fake_host)
    m.prime()
    (fake_host / "proc/stat").write_text(STAT2)
    s = await m.sample()
    assert s["cpu"]["percent"] == 50.0 and s["cpu"]["temperature"] == 62.0
    assert s["cpu"]["load"] == [0.52, 0.40, 0.30]
    assert s["memory"]["percent"] == 62.5
    assert s["gpus"][0]["temperature"] == 54.0
    assert s["uptime"] == 1036800
    assert s["disks"][0]["label"] == "Test"
    assert s["history"][-1]["cpu"] == 50.0 and s["history"][-1]["gpu"] == 11.0 and s["history"][-1]["temp"] == 62.0


async def test_machine_without_gpu_or_sensors(tmp_path):
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc/meminfo").write_text(MEMINFO)

    async def no_gpu(cmd):
        return None

    m = SystemMonitor(str(tmp_path / "proc"), str(tmp_path / "sys"), [], runner=no_gpu)
    s = await m.sample()
    assert s["gpus"] == [] and s["temperatures"] == [] and s["cpu"]["percent"] is None
    assert s["history"][-1]["temp"] is None


async def test_history_is_bounded(fake_host):
    m = monitor_for(fake_host)
    for _ in range(120):
        await m.sample()
    assert len(m.history) == 90


async def test_stream_first_message_is_latest_snapshot(fake_host):
    m = monitor_for(fake_host)
    await m.sample()
    first = await m.stream().__anext__()
    assert json.loads(first[6:])["memory"]["total"] == 16_000_000 * 1024


def test_system_endpoint(fake_host):
    app = create_app(Settings(docker_url=BASE, static_dir="/x", db_path=":memory:"),
                     docker=DockerClient(BASE), poll=False, monitor=monitor_for(fake_host))
    with TestClient(app) as c:
        r = c.get("/api/system")
        assert r.status_code == 200
        assert r.json()["gpus"][0]["name"].startswith("NVIDIA")


NVME = {"device": {"name": "/dev/nvme0"}, "model_name": "INTEL SSD", "smart_status": {"passed": True},
        "temperature": {"current": 38}, "nvme_smart_health_information_log": {"percentage_used": 4, "media_errors": 0}}
SATA = {"device": {"name": "/dev/sda"}, "smart_status": {"passed": False}, "temperature": {"current": 45},
        "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 8}}, {"id": 197, "raw": {"value": 2}}]}}


def test_read_drives_nvme_sata_stale_and_broken(tmp_path):
    (tmp_path / "nvme0.json").write_text(json.dumps(NVME))
    (tmp_path / "sda.json").write_text(json.dumps(SATA))
    (tmp_path / "bad.json").write_text("{pas du json")
    old = tmp_path / "old.json"
    old.write_text(json.dumps(NVME))
    os.utime(old, (time.time() - 7200,) * 2)
    by = {d["device"]: d for d in read_drives(str(tmp_path))}
    assert set(by) == {"/dev/nvme0", "/dev/sda"}  # périmé et illisible ignorés
    assert by["/dev/nvme0"] == {"device": "/dev/nvme0", "model": "INTEL SSD", "passed": True, "temperature": 38, "wear": 4, "errors": 0}
    assert by["/dev/sda"]["passed"] is False and by["/dev/sda"]["errors"] == 10 and by["/dev/sda"]["wear"] is None


def test_read_drives_without_directory():
    assert read_drives("") == [] and read_drives("/n/existe/pas") == []


def test_fans_and_network_interfaces(tmp_path):
    from app.monitor import read_fans, read_net
    h = tmp_path / "class/hwmon/hwmon3"
    h.mkdir(parents=True)
    (h / "name").write_text("dell_smm")
    (h / "fan1_input").write_text("2400")
    (h / "fan1_label").write_text("Processor Fan")
    (h / "fan2_input").write_text("0")
    assert read_fans(tmp_path) == [{"chip": "dell_smm", "label": "Processor Fan", "rpm": 2400}, {"chip": "dell_smm", "label": "fan2", "rpm": 0}]
    for name, extra in (("lo", None), ("docker0", None), ("veth12", None), ("wlp2s0", "wireless"), ("enp3s0", None), ("tailscale0", None)):
        n = tmp_path / "class/net" / name
        (n / "statistics").mkdir(parents=True)
        (n / "statistics/rx_bytes").write_text("1000")
        (n / "statistics/tx_bytes").write_text("500")
        (n / "operstate").write_text("up")
        if extra:
            (n / extra).mkdir()
    (tmp_path / "class/net/enp3s0/speed").write_text("1000")
    nics = read_net(tmp_path)
    assert [(n["name"], n["kind"], n["speed"]) for n in nics] == [("enp3s0", "ethernet", 1000), ("tailscale0", "vpn", None), ("wlp2s0", "wifi", None)]
    assert read_net(tmp_path / "absent") == [] and read_fans(tmp_path / "absent") == []
