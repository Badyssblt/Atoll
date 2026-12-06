"""Moniteur serveur : CPU, mémoire, GPU (nvidia-smi), températures, disques.

Tout est en lecture seule. Les chemins /proc et /sys sont configurables pour lire
ceux de l'hôte depuis le conteneur (montés en `:ro`) et pour les tests.
"""
import asyncio
import json
import os
import shlex
import shutil
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

NVIDIA_ARGS = (
    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed",
    "--format=csv,noheader,nounits",
)
NVIDIA_QUERY = ("nvidia-smi", *NVIDIA_ARGS)
# Étiquettes de capteurs, de la plus fiable à la moins fiable, pour la température du processeur.
CPU_TEMP_LABELS = ("package id 0", "tctl", "tdie", "cpu", "core 0")
HISTORY = 90


# ---------- analyseurs purs ----------

def parse_cpu_times(stat: str) -> tuple[int, int]:
    """Retourne (temps total, temps inactif) depuis la ligne `cpu` de /proc/stat."""
    for line in stat.splitlines():
        if line.startswith("cpu "):
            v = [int(x) for x in line.split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)  # idle + iowait
            return sum(v[:8]), idle
    raise ValueError("ligne cpu absente")


def cpu_percent(prev: tuple[int, int], cur: tuple[int, int]) -> float | None:
    total, idle = cur[0] - prev[0], cur[1] - prev[1]
    if total <= 0:
        return None
    return round(max(0.0, min(100.0, (total - idle) / total * 100)), 1)


def parse_meminfo(text: str) -> dict:
    kb = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if rest:
            kb[key] = int(rest.split()[0]) * 1024
    total = kb.get("MemTotal", 0)
    avail = kb.get("MemAvailable", kb.get("MemFree", 0))
    swap_total, swap_free = kb.get("SwapTotal", 0), kb.get("SwapFree", 0)
    return {
        "total": total,
        "used": max(total - avail, 0),
        "percent": round((total - avail) / total * 100, 1) if total else None,
        "swap_total": swap_total,
        "swap_used": max(swap_total - swap_free, 0),
    }


def _num(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:  # « [N/A] », « [Not Supported] »
        return None


def parse_nvidia(csv: str) -> list[dict]:
    gpus = []
    for line in csv.strip().splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 8:
            continue
        used, total = _num(p[2]), _num(p[3])
        gpus.append({
            "name": p[0],
            "utilization": _num(p[1]),
            "memory_used": int(used * 1024**2) if used is not None else None,
            "memory_total": int(total * 1024**2) if total is not None else None,
            "temperature": _num(p[4]),
            "power": _num(p[5]),
            "power_limit": _num(p[6]),
            "fan": _num(p[7]),
        })
    return gpus


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None


def read_temperatures(sys_root: Path) -> list[dict]:
    """Capteurs hwmon, puis zones thermiques en secours. Valeurs en °C."""
    temps = []
    for hw in sorted((sys_root / "class/hwmon").glob("hwmon*")):
        chip = _read(hw / "name") or hw.name
        for f in sorted(hw.glob("temp*_input")):
            raw = _read(f)
            if raw is None or not raw.lstrip("-").isdigit():
                continue
            label = _read(f.with_name(f.name.replace("_input", "_label"))) or chip
            temps.append({"chip": chip, "hw": hw.name, "label": label, "value": round(int(raw) / 1000, 1)})
    if not temps:
        for z in sorted((sys_root / "class/thermal").glob("thermal_zone*")):
            raw = _read(z / "temp")
            if raw and raw.lstrip("-").isdigit():
                temps.append({"chip": "thermal", "label": _read(z / "type") or z.name, "value": round(int(raw) / 1000, 1)})
    return temps


def read_fans(sys_root: Path) -> list[dict]:
    """Ventilateurs hwmon (`fan*_input`, en tours par minute). Un ventilateur arrêté (0 tr/min) est gardé : c'est une information."""
    fans = []
    for hw in sorted((sys_root / "class/hwmon").glob("hwmon*")):
        chip = _read(hw / "name") or hw.name
        for f in sorted(hw.glob("fan*_input")):
            raw = _read(f)
            if raw is not None and raw.isdigit():
                fans.append({"chip": chip, "label": _read(f.with_name(f.name.replace("_input", "_label"))) or f.name.split("_")[0], "rpm": int(raw)})
    return fans


IGNORED_NICS = ("lo", "veth", "docker", "br-", "virbr", "tap", "dummy")


def read_net(sys_root: Path) -> list[dict]:
    """Interfaces réseau physiques et VPN vues par le noyau : état, type, vitesse du lien, octets reçus et envoyés (cumulés)."""
    out = []
    for d in sorted((sys_root / "class/net").glob("*")):
        if d.name.startswith(IGNORED_NICS):
            continue
        rx, tx = _read(d / "statistics/rx_bytes"), _read(d / "statistics/tx_bytes")
        if not (rx and tx and rx.isdigit() and tx.isdigit()):
            continue
        speed = _read(d / "speed")
        kind = "wifi" if (d / "wireless").exists() or (d / "phy80211").exists() else "vpn" if d.name.startswith(("tailscale", "wg", "tun")) else "ethernet"
        out.append({"name": d.name, "kind": kind, "up": _read(d / "operstate") in ("up", "unknown"),
                    "speed": int(speed) if speed and speed.isdigit() else None, "rx": int(rx), "tx": int(tx)})
    return out


def pick_cpu_temp(temps: list[dict]) -> float | None:
    for wanted in CPU_TEMP_LABELS:
        for t in temps:
            if wanted in t["label"].lower() or wanted == t["chip"].lower():
                return t["value"]
    return None


def read_disks(disks: list[tuple[str, str]]) -> list[dict]:
    out = []
    for path, label in disks:
        try:
            total, used, free = shutil.disk_usage(path)
        except OSError:
            out.append({"label": label, "path": path, "error": True})
            continue
        out.append({
            "label": label, "path": path, "error": False,
            "total": total, "free": free, "used": used,
            "percent": round(used / total * 100, 1) if total else None,
        })
    return out


def read_drives(path: str, max_age: float = 3600) -> list[dict]:
    """Santé des disques : fichiers `smartctl --json` déposés par l'hôte (install.sh, atoll-smart). Vide si absent ou périmé."""
    out = []
    for f in sorted(Path(path).glob("*.json")) if path else []:
        try:
            if time.time() - f.stat().st_mtime > max_age:
                continue
            j = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        nvme = j.get("nvme_smart_health_information_log") or {}
        ata = {a["id"]: a["raw"]["value"] for a in (j.get("ata_smart_attributes") or {}).get("table", [])}
        errors = nvme.get("media_errors") if nvme else ata.get(5, 0) + ata.get(197, 0)  # ATA 5 : secteurs réalloués, 197 : en attente
        out.append({
            "device": (j.get("device") or {}).get("name") or f.stem,
            "model": j.get("model_name"),
            "passed": (j.get("smart_status") or {}).get("passed"),
            "temperature": (j.get("temperature") or {}).get("current"),
            "wear": nvme.get("percentage_used"),  # NVMe seulement ; shortcut: SATA SSD (attribut 177/231) pas lu
            "errors": errors,
        })
    return out


async def run_command(cmd: tuple[str, ...], timeout: float = 3.0) -> str | None:
    """Exécute une commande fixe (jamais construite depuis une entrée utilisateur)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    return out.decode("utf-8", "replace") if proc.returncode == 0 else None


# ---------- échantillonneur ----------

class SystemMonitor:
    def __init__(self, proc: str = "/proc", sys: str = "/sys",
                 disks: list[tuple[str, str]] | None = None, runner=run_command, interval: float = 3.0,
                 nvidia_smi: str = "nvidia-smi", smart_dir: str = "", power=None):
        self.nvidia_cmd = (*shlex.split(nvidia_smi), *NVIDIA_ARGS)
        self.proc, self.sys = Path(proc), Path(sys)
        self.disks = disks or [("/", "Système")]
        self.smart_dir = smart_dir
        self.power = power  # PowerReader (batterie / onduleur) ; None : pas de relevé
        self.runner = runner
        self.interval = interval
        self.snapshot: dict | None = None
        self.history: deque = deque(maxlen=HISTORY)
        self._prev: tuple[int, int] | None = None
        self._subs: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self._net: dict[str, tuple[int, int, float]] = {}

    def _read_cpu(self) -> tuple[int, int] | None:
        txt = _read(self.proc / "stat")
        return parse_cpu_times(txt) if txt else None

    def prime(self) -> None:
        self._prev = self._read_cpu()

    def _sample_files(self) -> dict:
        cur = self._read_cpu()
        cpu = cpu_percent(self._prev, cur) if self._prev and cur else None
        self._prev = cur
        load = _read(self.proc / "loadavg")
        up = _read(self.proc / "uptime")
        mem_txt = _read(self.proc / "meminfo")
        temps = read_temperatures(self.sys)
        net = read_net(self.sys)
        now = time.monotonic()
        for n in net:  # débit : écart d'octets depuis le relevé précédent
            old = self._net.get(n["name"])
            n["rx_rate"], n["tx_rate"] = (max(0, (n["rx"] - old[0]) / (now - old[2])), max(0, (n["tx"] - old[1]) / (now - old[2]))) if old and now > old[2] else (None, None)
            self._net[n["name"]] = (n["rx"], n["tx"], now)
        return {
            "cpu": {
                "percent": cpu,
                "cores": os.cpu_count(),
                "load": [float(x) for x in load.split()[:3]] if load else None,
                "temperature": pick_cpu_temp(temps),
            },
            "memory": parse_meminfo(mem_txt) if mem_txt else None,
            "temperatures": temps,
            "fans": read_fans(self.sys),
            "net": net,
            "disks": read_disks(self.disks),
            "drives": read_drives(self.smart_dir),
            "uptime": int(float(up.split()[0])) if up else None,
        }

    async def sample(self) -> dict:
        snap = await asyncio.to_thread(self._sample_files)
        out = await self.runner(self.nvidia_cmd)
        snap["gpus"] = parse_nvidia(out) if out else []
        snap["power"] = await self.power.read() if self.power else []
        now = datetime.now(timezone.utc)
        snap["updated_at"] = now.isoformat(timespec="seconds")
        gpu = snap["gpus"][0] if snap["gpus"] else {}
        hottest = max([t["value"] for t in snap["temperatures"]] + [gpu.get("temperature") or 0], default=0)
        self.history.append({
            "t": int(now.timestamp()),
            "cpu": snap["cpu"]["percent"],
            "mem": (snap["memory"] or {}).get("percent"),
            "gpu": gpu.get("utilization"),
            "temp": snap["cpu"]["temperature"] or (hottest or None),
        })
        snap["history"] = list(self.history)
        self.snapshot = snap
        for q in self._subs:
            if q.full():
                q.get_nowait()
            q.put_nowait(snap)
        return snap

    async def _loop(self):
        self.prime()
        await asyncio.sleep(1)
        while True:
            try:
                await self.sample()
            except Exception:  # un capteur capricieux ne doit pas tuer la boucle
                pass
            await asyncio.sleep(self.interval)

    def start(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._subs.add(q)
        try:
            if self.snapshot:
                yield f"data: {json.dumps(self.snapshot)}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), timeout=15))}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subs.discard(q)
