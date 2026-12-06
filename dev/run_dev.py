"""Lance l'app avec un faux tmux (PTY simulé) et un dossier partagé d'exemple, sans Docker ni Linux.

    python dev/fake_docker.py-like : python -m uvicorn dev.fake_docker:app --port 2375
    PYTHONPATH=backend python dev/run_dev.py
"""
import os
import asyncio
import struct
import sys
import zlib
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
from app.config import Settings  # noqa: E402
from app.agent import Runner  # noqa: E402
from app.hostsvc import HostServices  # noqa: E402
from app.main import create_app  # noqa: E402
from app.terminal import Tmux  # noqa: E402

root = Path(__file__).parent
share = root / "share"
(share / "rendus").mkdir(parents=True, exist_ok=True)
(share / "unity").mkdir(exist_ok=True)


def png(w=160, h=100):
    rows = b"".join(b"\x00" + bytes(v for x in range(w) for v in (60 + x, 120, 200 - y)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


(share / "rendus/arbre-v3.png").write_bytes(png())
(share / "notes.md").write_bytes("# Notes\n\nPrévoir le menu pause.\n- tests verts\n".encode())
(share / "journal.log").write_bytes(b"2026-12-03 09:00 demarrage\n" * 400)
(share / "sauvegarde.zip").write_bytes(b"PK" + bytes(2048))

# Faux disque de l'hôte pour la session administrateur (mot de passe de dev : « dev »).
host = root / "host"
for d in ("home/badyss/projets", "home/badyss/.ssh", "etc", "proc", "srv/partage", "mnt/jeu"):
    (host / d).mkdir(parents=True, exist_ok=True)
(host / "home/badyss/notes.txt").write_text("Liste de courses - lait", encoding="utf-8")
(host / "home/badyss/.ssh/id_ed25519").write_text("cle privee", encoding="utf-8")
(host / "home/badyss/.env").write_text("TOKEN=secret", encoding="utf-8")
(host / "etc/hostname").write_text("homelab", encoding="utf-8")
(host / "etc/shadow").write_text("root:x", encoding="utf-8")
(host / "mnt/jeu/film.mkv").write_bytes(bytes(4096))


class FakePty:
    """Un mini-shell : renvoie ce qu'on tape et répond à chaque ligne."""

    def __init__(self, cmd, cols, rows):
        self.cmd, self.line, self.q = cmd, "", asyncio.Queue()
        self.q.put_nowait(f"\x1b[32mclaude@homelab\x1b[0m:~$ \r\n[session {cmd[5]} - fausse]\r\n$ ".encode())

    async def read(self):
        return await self.q.get()

    async def write(self, data: bytes):
        for ch in data.decode(errors="ignore"):
            if ch in "\r\n":
                self.q.put_nowait(f"\r\nvous avez tapé : {self.line}\r\n$ ".encode())
                self.line = ""
            elif ch == "\x7f":
                self.line = self.line[:-1]
                self.q.put_nowait(b"\b \b")
            else:
                self.line += ch
                self.q.put_nowait(ch.encode())

    def resize(self, cols, rows):
        pass

    async def close(self):
        self.q.put_nowait(b"")


import json  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
CWD = "/home/badyss/projets/jeu-unity"
proj = root / "claude_home/projects/-home-badyss-projets-jeu-unity"
proj.mkdir(parents=True, exist_ok=True)
rows = [
    dict(type="user", uuid="u1", timestamp="2026-12-03T09:00:00Z", cwd=CWD, gitBranch="claude/menu-pause", permissionMode="auto",
         message=dict(role="user", content="Ajoute un menu pause et lance les tests")),
    dict(type="assistant", uuid="a1", timestamp="2026-12-03T09:00:05Z", message=dict(
        id="msg_1", role="assistant", model="claude-opus-5-5",
        usage=dict(input_tokens=12, output_tokens=1840, cache_read_input_tokens=61000, cache_creation_input_tokens=4200), content=[
        dict(type="tool_use", id="t0", name="TodoWrite", input=dict(todos=[
            dict(content="Lire le gestionnaire d'entrées", status="completed"), dict(content="Créer PauseMenu.cs", status="in_progress"),
            dict(content="Lancer les tests", status="pending")])),
        dict(type="text", text="Je commence par lire le gestionnaire d'entrées."),
        dict(type="tool_use", id="t1", name="Read", input=dict(file_path="Assets/Scripts/Input.cs")),
        dict(type="tool_use", id="t2", name="Edit", input=dict(file_path="Assets/Scripts/PauseMenu.cs")),
        dict(type="tool_use", id="t3", name="Bash", input=dict(command="dotnet test"))])),
    dict(type="user", uuid="u2", timestamp="2026-12-03T09:00:20Z", message=dict(role="user", content=[
        dict(type="tool_result", tool_use_id="t3", is_error=True, content="2 tests échoués")])),
]
import base64, struct, zlib  # noqa: E402


def demo_png(w=320, h=180):  # dégradé, sans dépendance : un faux rendu que Claude « a regardé »
    raw = b"".join(bytes([0]) + bytes(v for x in range(w) for v in (40 + x * 150 // w, 90 + y * 120 // h, 200)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return bytes([137]) + b"PNG" + bytes([13, 10, 26, 10]) + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


rows.append(dict(type="user", uuid="33333333-3333-3333-3333-333333333333", timestamp="2026-12-03T09:00:30Z", message=dict(role="user", content=[
    dict(type="tool_result", tool_use_id="t1", content=[dict(type="image", source=dict(type="base64", media_type="image/png", data=base64.b64encode(demo_png()).decode()))])])))
(proj / f"{SID}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


async def runner(cmd):
    if "list-panes" in cmd:
        return f"%3\tclaude-1\t{CWD}\tclaude\n"
    if "send-keys" in cmd:
        return ""
    return "claude-1\t2\t1\t1765000000\nminecraft\t1\t0\t1764000000\n"


class FakeAgents(Runner):
    """Faux service atoll-claude : chaque message reçoit une réponse écrite mot à mot, un sous-agent et une demande de permission."""
    def __init__(self):
        super().__init__("fake")
        self.queues: dict[str, asyncio.Queue] = {}

    async def call(self, req, timeout=10):
        if req["op"] == "login":
            return {"url": "https://claude.com/cai/oauth/authorize?code=true&state=dev"}
        if req["op"] == "login_code":  # faux compte connecté : le dossier et le fichier de connexion apparaissent
            d = root / "claude_home/accounts" / req["account"]
            (d / "projects").mkdir(parents=True, exist_ok=True)
            (d / ".credentials.json").write_text("{}")
            return {"ok": True}
        q = self.queues.setdefault(req.get("sid", ""), asyncio.Queue())
        if req["op"] == "send":
            asyncio.ensure_future(self.reply(q, req["text"]))
        if req["op"] == "respond":
            q.put_nowait({"type": "user", "parent_tool_use_id": None, "message": {"content": [{"type": "tool_result", "tool_use_id": "w1", "content": "ok"}]}})
        return {"ok": True, "sessions": [{"sid": k, "cwd": CWD, "alive": True, "running": False} for k in self.queues if len(k) == 36]}

    async def reply(self, q, text):
        ev = lambda e: q.put_nowait({"type": "stream_event", "parent_tool_use_id": None, "event": e})
        ev({"type": "message_start"})
        ev({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
        for w in f"Bien reçu : « {text} ». Je regarde le projet, puis je lance un **sous-agent** pour chercher les tests.".split(" "):
            await asyncio.sleep(.12)
            ev({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": w + " "}})
        await asyncio.sleep(.5)
        q.put_nowait({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "Task", "input": {"description": "Cherche les tests du menu", "subagent_type": "Explore"}}]}})
        for i, g in enumerate(["PauseMenu", "def test_", "InputAction"]):
            await asyncio.sleep(1)
            q.put_nowait({"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "tool_use", "id": f"g{i}", "name": "Grep", "input": {"pattern": g}}]}})
        q.put_nowait({"type": "user", "parent_tool_use_id": None, "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "3 fichiers"}]}})
        q.put_nowait({"type": "control_request", "request_id": "w1", "request": {"subtype": "can_use_tool", "tool_name": "Write",
                      "input": {"file_path": f"{CWD}/Assets/PauseMenu.cs", "content": "public class PauseMenu : MonoBehaviour {}"}}})

    async def attach(self, sid):
        q = self.queues.setdefault(sid, asyncio.Queue())
        while True:
            yield await q.get()


class FakeHost(HostServices):
    """Faux service atoll-services : deux services de l'hôte qui changent d'état."""
    def __init__(self):
        super().__init__("fake")
        self.on = {"unity-editor": False, "novnc": True}

    async def call(self, req, timeout=100):
        if req["op"] == "do":
            await asyncio.sleep(.8)
            self.on[req["name"]] = req["action"] != "stop"
            return {"ok": True}
        if req["op"] == "ps":
            import random
            rows = [("Unity", "badyss", 38.2, 4.1, 3_100_000_000, 5400), ("dockerd", "root", 6.4, 1.2, 380_000_000, 90000), ("node", "badyss", 3.1, 2.2, 410_000_000, 7200),
                    ("jellyfin", "badyss", 2.4, 3.3, 650_000_000, 86000), ("python3", "badyss", 1.2, 0.6, 120_000_000, 3600), ("tailscaled", "root", 0.7, 0.3, 60_000_000, 200000),
                    ("sshd", "root", 0.1, 0.1, 9_000_000, 200000), ("minecraft", "badyss", 9.8, 6.0, 1_900_000_000, 40000), ("openbox", "badyss", 0.0, 0.1, 14_000_000, 5400)]
            return {"me": "badyss", "procs": [{"pid": 1000 + i * 37, "user": u, "cpu": round(c + random.random(), 1), "mem": m, "rss": r, "age": a, "state": "S", "name": n, "cmd": n,
                                              "mine": u == "badyss", "killable": u == "badyss", "token": "1"} for i, (n, u, c, m, r, a) in enumerate(rows)]}
        if req["op"] == "ups":  # créer le fichier dev/ctl/blackout simule une coupure de courant
            cut = (ctl / "blackout").exists()
            text = "\n".join([f"battery.charge: {72 if cut else 100}", f"battery.runtime: {1380 if cut else 3600}", "ups.load: 31",
                              "ups.model: APC Back-UPS ES 700", f"ups.status: {'OB DISCHRG' if cut else 'OL'}"])
            return {"ups": [{"name": "ups", "text": text}]}
        if req["op"] in ("tasks", "journal"):
            return {"enabled": False, "tasks": []} if req["op"] == "tasks" else {"entries": []}
        info = {"unity-editor": ("Unity Editor", False), "novnc": ("noVNC : voir l'écran :1 dans un navigateur", True)}
        return {"services": [{"name": n, "description": d, "missing": False, "state": "active" if self.on[n] else "inactive",
                              "sub": "running" if self.on[n] else "dead", "enabled": e, "memory": 2_900_000_000 if self.on[n] else None}
                             for n, (d, e) in info.items()]}



# Faux service atoll-apt : le vrai script (scripts/atoll-apt.py) avec un faux apt-get, dans un dossier à part.
ctl = Path(os.getenv("DEV_CTL") or root / "ctl")
ctl.mkdir(exist_ok=True)
import importlib.util  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
_spec = importlib.util.spec_from_file_location("atoll_apt", Path(__file__).parents[1] / "scripts" / "atoll-apt.py")
apt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(apt)
apt.BOX = str(ctl)
FAKE = {"left": [{"name": "openssl", "old": "3.0.13-0ubuntu3.4", "new": "3.0.13-0ubuntu3.5", "security": True},
                 {"name": "linux-image-generic", "old": "6.8.0-48", "new": "6.8.0-51", "security": True},
                 {"name": "htop", "old": "3.2.2-2", "new": "3.3.0-4", "security": False}], "reboot": False}


def fake_sh(cmd, log, timeout):
    log.write("$ " + " ".join(cmd[len(apt.APT):]) + "\n")
    for i in range(4):
        log.write(f"Réception de l'archive {i + 1}/4…\n")
        log.flush()
        time.sleep(1)
    if "upgrade" in cmd:
        FAKE["left"], FAKE["reboot"] = [], True
    return 0


apt.sh = fake_sh
apt.survey = lambda: {"upgradable": FAKE["left"], "reboot_required": FAKE["reboot"], "reboot_pkgs": ["linux-image-6.8.0-51"] if FAKE["reboot"] else []}
threading.Thread(target=lambda: [apt.main() if (ctl / "apt").exists() else time.sleep(.3) for _ in iter(int, 1)], daemon=True).start()

# Faux service des disques : une clé USB, un RAID dégradé et un pool ZFS ; monter / éjecter / instantané changent l'état en mémoire.
_spec = importlib.util.spec_from_file_location("atoll_storage", Path(__file__).parents[1] / "scripts" / "atoll-storage.py")
storage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(storage)
storage.BOX = str(ctl)
DISKS = {"mounted": None, "snaps": [{"name": "tank/jeux@atoll-20261201-030000", "used": 52_000_000, "created": 1764558000}]}


def fake_survey():
    mp = DISKS["mounted"]
    return {"devices": [{"name": "sdb1", "size": 64_000_000_000, "fstype": "exfat", "label": "CLE_USB", "model": "SanDisk Ultra",
                         "mountpoint": mp, "mountable": True, "ours": bool(mp)}],
            "raid": storage.parse_mdstat("md0 : active raid1 sdc1[1](F) sda1[0]\n      976 blocks [2/1] [U_]\n      recovery = 37.5% (1/2)\n"),
            "zfs": [{"name": "tank", "size": 4_000_000_000_000, "alloc": 1_300_000_000_000, "free": 2_700_000_000_000, "health": "ONLINE",
                     "snapshots": sorted(DISKS["snaps"], key=lambda s: -s["created"])}],
            "datasets": ["tank", "tank/jeux"]}


def fake_act(line, data):
    word, _, arg = line.partition(" ")
    if word == "mount" and arg == "sdb1":
        DISKS["mounted"] = "/media/atoll/CLE_USB"
        return "sdb1 monté sur /media/atoll/CLE_USB."
    if word == "unmount" and arg == "sdb1" and DISKS["mounted"]:
        DISKS["mounted"] = None
        return "sdb1 démonté : tu peux le débrancher."
    if word == "snapshot" and arg in data["datasets"]:
        DISKS["snaps"].append({"name": f"{arg}@atoll-{time.strftime('%Y%m%d-%H%M%S')}", "used": 0, "created": int(time.time())})
        return "Instantané créé."
    return storage._act(line, data)


storage.survey, storage._act, storage.act = fake_survey, storage.act, fake_act
threading.Thread(target=lambda: [storage.main() if (ctl / "storage").exists() else time.sleep(.3) for _ in iter(int, 1)], daemon=True).start()

# Faux service d'exposition sur Internet : une app déjà publiée sur 10000, on / off changent l'état en mémoire.
_spec = importlib.util.spec_from_file_location("atoll_expose", Path(__file__).parents[1] / "scripts" / "atoll-expose.py")
expose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(expose)
expose.BOX = str(ctl)
PUB = {10000: 3001}


def fake_expose_survey():
    return {"host": "serveur.tail1234.ts.net", "ip": "100.64.0.1", "tailscale": True, "ports": [8443, 10000],
            "funnel": [{"port": p, "url": f"https://serveur.tail1234.ts.net:{p}", "target": t} for p, t in sorted(PUB.items())]}


def fake_expose_act(line, data):
    w = line.split()
    if w[0] == "on":
        PUB[int(w[1])] = int(w[2])
        return f"Publiée sur https://serveur.tail1234.ts.net:{w[1]}"
    if w[0] == "off":
        PUB.pop(int(w[1]), None)
        return f"Le port public {w[1]} n'est plus publié."
    return "État relevé."


expose.survey, expose.act = fake_expose_survey, fake_expose_act
threading.Thread(target=lambda: [expose.main() if (ctl / "expose").exists() else time.sleep(.3) for _ in iter(int, 1)], daemon=True).start()


# Faux service réseau : le vrai script, avec de fausses commandes système (ss, ip neigh, ufw, speedtest) gardées en mémoire.
_spec = importlib.util.spec_from_file_location("atoll_net", Path(__file__).parents[1] / "scripts" / "atoll-net.py")
net = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(net)
net.BOX = str(ctl)
NL = chr(10)
FW = {"active": True, "rules": [("Anywhere on tailscale0", "ALLOW IN", "Anywhere"), ("22/tcp", "ALLOW IN", "Anywhere")]}
SS = NL.join([
    'tcp LISTEN 0 4096 127.0.0.1:2375 0.0.0.0:* users:(("docker-proxy",pid=1,fd=4))',
    'tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=3,fd=3))',
    'tcp LISTEN 0 128 [::]:22 [::]:* users:(("sshd",pid=3,fd=4))',
    'tcp LISTEN 0 4096 100.64.0.1:8080 0.0.0.0:* users:(("docker-proxy",pid=2,fd=4))',
    'tcp LISTEN 0 4096 0.0.0.0:8096 0.0.0.0:* users:(("jellyfin",pid=9,fd=4))'])


def fake_net_run(args, timeout=20):
    if args[:2] == ["ss", "-H"]:
        return SS
    if args[:2] == ["ip", "-j"]:
        return json.dumps([{"dst": "192.168.1.20", "dev": "eth0", "lladdr": "b8:27:eb:00:11:22", "state": ["REACHABLE"]},
                           {"dst": "192.168.1.31", "dev": "eth0", "lladdr": "aa:bb:cc:00:11:33", "state": ["STALE"]}])
    if args[0] == "ufw" and args[1] == "status":
        if not FW["active"]:
            return "Status: inactive" + NL
        rows = "".join(f"[ {i}] {t:<26}{a:<12}{f}" + NL for i, (t, a, f) in enumerate(FW["rules"], 1))
        return "Status: active" + NL + NL + "     To                         Action      From" + NL + "     --                         ------      ----" + NL + rows
    if args[0] == "ufw":
        if args[-1] == "enable":
            FW["active"] = True
        elif args[1] == "disable":
            FW["active"] = False
        elif args[1] == "delete":
            FW["rules"].pop(int(args[-1]) - 1)
        elif args[1] in ("allow", "deny") and "tailscale0" not in args:
            FW["rules"].append((args[-1] if "/" in args[-1] else f"{args[-1]}/{args[3]}", f"{args[1].upper()} IN", args[4] if "from" in args else "Anywhere"))
        return ""
    return "{}"


net.run, net.shutil.which = fake_net_run, lambda n: f"/usr/bin/{n}"
net.names = lambda ips, budget=3.0: {"192.168.1.20": "raspberrypi.lan"}
net.speedtest = lambda: {"down": 481.2, "up": 93.4, "ping": 11.8, "server": "Orange (Paris)", "at": int(time.time())}
net.wake = lambda mac: f"Signal de réveil envoyé à {mac}"
threading.Thread(target=lambda: [net.main() if (ctl / "net").exists() else time.sleep(.3) for _ in iter(int, 1)], daemon=True).start()


settings = Settings.from_env()
app = create_app(Settings(**{**settings.__dict__, "files_root": str(share), "tmux_socket": "fake",
                             "db_path": os.getenv("DEV_DB") or str(root / "audit.db"),
                             "claude_home": str(root / "claude_home"), "hook_token": "dev",
                             "admin_password": os.getenv("DEV_PASSWORD", "dev"), "setup_code": "ABCD-EFGH-JKLM", "files_host_root": str(host), "files_host_write": True,
                             "files_share_path": "/srv/partage", "ctl_dir": str(ctl)}),
                 tmux=Tmux("fake", runner=runner, spawn=FakePty), runner=FakeAgents(), hostsvc=FakeHost())
uvicorn.run(app, port=int(os.getenv("DEV_PORT", "8000")))
