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
    dict(type="assistant", uuid="a1", timestamp="2026-12-03T09:00:05Z", message=dict(role="assistant", content=[
        dict(type="text", text="Je commence par lire le gestionnaire d'entrées."),
        dict(type="tool_use", id="t1", name="Read", input=dict(file_path="Assets/Scripts/Input.cs")),
        dict(type="tool_use", id="t2", name="Edit", input=dict(file_path="Assets/Scripts/PauseMenu.cs")),
        dict(type="tool_use", id="t3", name="Bash", input=dict(command="dotnet test"))])),
    dict(type="user", uuid="u2", timestamp="2026-12-03T09:00:20Z", message=dict(role="user", content=[
        dict(type="tool_result", tool_use_id="t3", is_error=True, content="2 tests échoués")])),
]
(proj / f"{SID}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


async def runner(cmd):
    if "list-panes" in cmd:
        return f"%3\tclaude-1\t{CWD}\tclaude\n"
    if "send-keys" in cmd:
        return ""
    return "claude-1\t2\t1\t1765000000\nminecraft\t1\t0\t1764000000\n"


settings = Settings.from_env()
app = create_app(Settings(**{**settings.__dict__, "files_root": str(share), "tmux_socket": "fake",
                             "db_path": os.getenv("DEV_DB") or str(root / "audit.db"),
                             "claude_home": str(root / "claude_home"), "hook_token": "dev",
                             "admin_password": os.getenv("DEV_PASSWORD", "dev"), "setup_code": "ABCD-EFGH-JKLM", "files_host_root": str(host), "files_host_write": True,
                             "files_share_path": "/srv/partage"}),
                 tmux=Tmux("fake", runner=runner, spawn=FakePty))
uvicorn.run(app, port=int(os.getenv("DEV_PORT", "8000")))
