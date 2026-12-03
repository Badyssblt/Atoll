"""Lance l'app avec un faux tmux (PTY simulé) et un dossier partagé d'exemple, sans Docker ni Linux.

    python dev/fake_docker.py-like : python -m uvicorn dev.fake_docker:app --port 2375
    PYTHONPATH=backend python dev/run_dev.py
"""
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


async def runner(cmd):
    return "claude-1\t2\t1\t1765000000\nminecraft\t1\t0\t1764000000\n"


settings = Settings.from_env()
app = create_app(Settings(**{**settings.__dict__, "files_root": str(share), "tmux_socket": "fake",
                             "db_path": str(root / "audit.db")}),
                 tmux=Tmux("fake", runner=runner, spawn=FakePty))
uvicorn.run(app, port=8000)
