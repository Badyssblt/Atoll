"""Disques : USB à monter / démonter, état RAID (mdadm) et ZFS, instantanés ZFS.

Atoll n'a aucun droit sur l'hôte : il dépose une ligne (`scan`, `mount sdb1`, `unmount sdb1`, `snapshot tank/data`) dans la
boîte aux lettres /ctl/storage ; le service `atoll-storage` (root, scripts/atoll-storage.py) revérifie chaque argument contre ce que
le système liste, agit, puis écrit l'état dans /ctl/storage.json, que ce module lit. Administrateur seulement, audité.
"""
import asyncio
import json
import os
import re
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .system import hand_over

DEVICE = re.compile(r"^[a-z0-9]{2,32}$")
DATASET = re.compile(r"^[A-Za-z0-9_.:/-]{1,200}$")


def read_state(ctl_dir: str) -> dict | None:
    try:
        data = json.loads((Path(ctl_dir) / "storage.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Order(BaseModel):
    action: str
    target: str = ""


def make_router(ctl_dir: str, guard, audit, read_only: bool = False, wait: float = 5.0, settle: float = 60.0) -> APIRouter:
    """`guard(request)` : administrateur, sinon 403."""
    r = APIRouter(prefix="/api/storage")
    can = lambda: bool(ctl_dir) and os.access(ctl_dir, os.W_OK)  # noqa: E731
    lock = asyncio.Lock()

    async def order(line: str) -> dict:
        """Dépose l'ordre et attend la réponse du service (état réécrit après le dépôt)."""
        if not can():
            raise HTTPException(503, "Indisponible : relance la commande d'installation pour activer le service sur le serveur")
        async with lock:
            start = int(time.time())
            await hand_over(Path(ctl_dir), "storage", line, "atoll-storage", wait)
            end = time.monotonic() + settle
            while time.monotonic() < end:
                st = read_state(ctl_dir)
                if st and st.get("at", 0) >= start:
                    return st
                await asyncio.sleep(0.3)
        raise HTTPException(504, "Le service atoll-storage n'a pas répondu à temps")

    @r.get("")
    async def view(request: Request):
        guard(request)
        return {"available": can(), "read_only": read_only, "state": read_state(ctl_dir) if ctl_dir else None}

    @r.post("/scan")
    async def scan(request: Request):
        guard(request)
        return await order("scan")

    @r.post("")
    async def act(body: Order, request: Request):
        who = guard(request)
        ok = (body.action in ("mount", "unmount") and DEVICE.match(body.target)) or \
             (body.action == "snapshot" and DATASET.match(body.target))
        if not ok:
            raise HTTPException(400, "Ordre invalide")
        if read_only:
            await audit.record(who, f"storage-{body.action}", body.target, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        st = await order(f"{body.action} {body.target}")
        await audit.record(who, f"storage-{body.action}", body.target, "ok" if st.get("ok") else "failed", st.get("message", "")[:200])
        return st

    return r
