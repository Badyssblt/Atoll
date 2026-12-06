"""Faux hôte Linux pour le moniteur : écrit /proc et /sys factices dans dev/host et les fait vivre.

    python dev/fake_host.py          # laisser tourner
    HOST_PROC=dev/host/proc HOST_SYS=dev/host/sys NVIDIA_SMI="python dev/fake_nvidia.py" ...
"""
import random
import time
from pathlib import Path

root = Path(__file__).parent / "host"
(root / "proc").mkdir(parents=True, exist_ok=True)
hw = root / "sys/class/hwmon"
for i, (chip, sensors) in enumerate([("coretemp", ["Package id 0", "Core 0"]), ("nvme", ["Composite"])]):
    d = hw / f"hwmon{i}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "name").write_text(chip)
    for n, label in enumerate(sensors, 1):
        (d / f"temp{n}_label").write_text(label)

(hw / "hwmon0/fan1_input").write_text("2350")
for nic in ("enp3s0", "wlp2s0"):
    n = root / "sys/class/net" / nic
    (n / "statistics").mkdir(parents=True, exist_ok=True)
    (n / "operstate").write_text("up")
(root / "sys/class/net/enp3s0/speed").write_text("1000")
(root / "sys/class/net/wlp2s0/wireless").mkdir(exist_ok=True)
sent = 0

(root / "proc/meminfo").write_text("MemTotal: 16384000 kB\nMemFree: 1000000 kB\nMemAvailable: 6800000 kB\nSwapTotal: 2097152 kB\nSwapFree: 2000000 kB\n")
(root / "proc/uptime").write_text("1036800.0 0\n")
total = idle = 0
while True:
    busy = random.randint(100, 900)
    total += 1000
    idle += 1000 - busy
    (root / "proc/stat").write_text(f"cpu  {total - idle} 0 0 {idle} 0 0 0 0 0 0\n")
    (root / "proc/loadavg").write_text(f"{busy / 600:.2f} 0.40 0.30 1/200 1\n")
    (hw / "hwmon0/temp1_input").write_text(str(random.randint(55000, 74000)))
    (hw / "hwmon0/temp2_input").write_text(str(random.randint(52000, 70000)))
    (hw / "hwmon1/temp1_input").write_text("41850")
    sent += random.randint(50_000, 4_000_000)
    for nic in ("enp3s0", "wlp2s0"):
        (root / "sys/class/net" / nic / "statistics/rx_bytes").write_text(str(sent))
        (root / "sys/class/net" / nic / "statistics/tx_bytes").write_text(str(sent // 9))
    time.sleep(1)
