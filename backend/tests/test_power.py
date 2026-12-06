"""Batterie et onduleur : lecture du noyau, analyse de `upsc`, cache, source NUT prioritaire."""
import asyncio

from app.power import PowerReader, parse_upsc, read_supplies

UPSC = """battery.charge: 87
battery.runtime: 1500
device.model: Back-UPS ES 700
ups.load: 23
ups.status: OB DISCHRG
"""


def supply(root, name, **files):
    d = root / "class/power_supply" / name
    d.mkdir(parents=True)
    for k, v in files.items():
        (d / k).write_text(str(v))


def test_kernel_supplies_skip_accessories_and_mains(tmp_path):
    supply(tmp_path, "BAT0", type="Battery", capacity=64, status="Discharging", energy_now=32_000_000, power_now=16_000_000, model_name="X")
    supply(tmp_path, "AC", type="Mains", online=1)
    supply(tmp_path, "hidpp_battery_0", type="Battery", scope="Device", capacity=10, status="Discharging")
    supply(tmp_path, "ups0", type="UPS", capacity=100, status="Full")
    b, u = read_supplies(tmp_path)
    assert (b["name"], b["percent"], b["on_battery"], b["minutes"], b["kind"]) == ("BAT0", 64, True, 120, "battery")
    assert (u["kind"], u["percent"], u["on_battery"], u["state"]) == ("ups", 100, False, "chargée")
    assert read_supplies(tmp_path / "absent") == []


def test_parse_upsc():
    u = parse_upsc("ups", UPSC)
    assert (u["percent"], u["on_battery"], u["minutes"], u["load"], u["model"], u["low"]) == (87, True, 25, 23, "Back-UPS ES 700", False)
    assert parse_upsc("ups", "ups.status: OL CHRG\nbattery.charge: 100")["state"] == "charge"
    assert parse_upsc("ups", "ups.status: OL LB")["low"] is True
    assert parse_upsc("ups", "Error: Data stale") is None


def test_reader_prefers_nut_over_kernel_ups_and_caches(tmp_path):
    supply(tmp_path, "BAT0", type="Battery", capacity=50, status="Charging")
    supply(tmp_path, "ups0", type="UPS", capacity=99, status="Full")
    calls = []

    async def nut():
        calls.append(1)
        return [parse_upsc("ups", UPSC)]
    r = PowerReader(str(tmp_path), nut)
    got = asyncio.run(r.read())
    assert [(s["name"], s["source"]) for s in got] == [("ups", "NUT"), ("BAT0", "noyau")]
    asyncio.run(r.read())
    assert len(calls) == 1  # relevé gardé 15 s


def test_reader_survives_a_failing_host_service(tmp_path):
    supply(tmp_path, "ups0", type="UPS", capacity=99, status="Full")

    async def boom():
        raise RuntimeError("service absent")
    assert [s["name"] for s in asyncio.run(PowerReader(str(tmp_path), boom).read())] == ["ups0"]
