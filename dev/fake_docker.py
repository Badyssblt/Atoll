"""Faux docker-socket-proxy pour développer sans Docker : python dev/fake_docker.py"""
import asyncio
import json
import random
import struct
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse

app = FastAPI()
C = [
    ("a", "forgejo", "running", {"homelab.group": "Jeux et développement", "homelab.description": "Git", "homelab.icon": "git"}, [3000, 2222], "healthy", 0),
    ("b", "minecraft-survie", "running", {"homelab.group": "Jeux et développement", "homelab.description": "3 joueurs connectés", "homelab.icon": "game"}, [25565], None, 2),
    ("c", "minecraft-creatif", "exited", {"homelab.group": "Jeux et développement", "homelab.description": "Arrêté depuis hier", "homelab.icon": "game"}, [], None, 0),
    ("d", "ntfy", "running", {"homelab.group": "Admin", "homelab.description": "Notifications", "homelab.icon": "bell"}, [8080], "unhealthy", 0),
    ("e", "samba", "running", {"homelab.group": "Fichiers", "homelab.description": "Partage « jeu »", "homelab.icon": "folder"}, [445], None, 0),
    ("f", "uptime-kuma", "running", {"homelab.group": "Admin", "homelab.description": "Surveillance", "homelab.icon": "shield"}, [3001], "healthy", 0),
]

STATE = {c[0]: c[2] for c in C}


def key(cid: str) -> str:
    """Docker accepte le nom ou l'identifiant."""
    return next(c[0] for c in C if cid == c[1] or cid[0] == c[0] and len(cid) >= 12)


@app.post("/images/create")
async def pull(fromImage: str, tag: str = "latest"):
    async def gen():
        for step in ("Pulling from " + fromImage, "Pulling fs layer", "Downloading", "Extracting", "Download complete"):
            yield json.dumps({"status": step}) + "\n"
            await asyncio.sleep(0.7)
    return StreamingResponse(gen(), media_type="application/json")


@app.post("/containers/create")
async def create(name: str, request: Request):
    body = await request.json()
    cid = next(x for x in "ghijklmnopqrstuvwxyz" if x not in STATE)
    ports = [int(v[0]["HostPort"]) for v in body["HostConfig"].get("PortBindings", {}).values()]
    C.append((cid, name, "created", body["Labels"], ports, None, 0))
    STATE[cid] = "created"
    return {"Id": cid * 64}


NETS: set[str] = set()


@app.post("/networks/create")
async def net_create(request: Request):
    body = await request.json()
    if body["Name"] in NETS:
        return Response(status_code=409)
    NETS.add(body["Name"])
    return {"Id": "n" * 64}


@app.delete("/networks/{name}")
def net_delete(name: str):
    NETS.discard(name)
    return Response(status_code=204)


@app.delete("/containers/{cid}")
def delete(cid: str):
    k = key(cid)
    C[:] = [c for c in C if c[0] != k]
    STATE.pop(k, None)
    return Response(status_code=204)


@app.post("/containers/{cid}/{action}")
async def act(cid: str, action: str):
    await asyncio.sleep(0.6)
    STATE[key(cid)] = "exited" if action == "stop" else "running"
    return Response(status_code=204)


@app.get("/containers/{cid}/logs")
async def logs(cid: str):
    async def gen():
        for n in range(1000):
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            err = n % 7 == 3
            data = f"{ts} {'ERREUR connexion perdue' if err else 'requete GET /api ok'} #{n}\n".encode()
            yield struct.pack(">BxxxI", 2 if err else 1, len(data)) + data
            await asyncio.sleep(0.8)
    return StreamingResponse(gen(), media_type="application/vnd.docker.multiplexed-stream")


@app.get("/containers/json")
def lst():
    return [{"Id": i * 64, "Names": ["/" + n], "State": STATE[i], "Image": "img", "Labels": l,
             "Ports": [{"PublicPort": p} for p in ports]} for i, n, s, l, ports, h, r in C]

@app.get("/containers/{cid}/json")
def insp(cid: str):
    k = key(cid)
    h, r = next((h, r) for i, n, s, l, p, h, r in C if i == k)
    st = {"StartedAt": "2026-12-03T06:05:00Z" if r else "2026-11-20T00:00:00Z"}
    if h: st["Health"] = {"Status": h}
    return {"State": st, "RestartCount": r, "Config": {"Tty": False}}

@app.get("/containers/{cid}/stats")
def stats(cid: str):
    return {"cpu_stats": {"cpu_usage": {"total_usage": 1000 + random.randint(0, 900)}, "system_cpu_usage": 10000, "online_cpus": 4},
            "precpu_stats": {"cpu_usage": {"total_usage": 1000}, "system_cpu_usage": 0},
            "memory_stats": {"usage": random.randint(18, 3100) * 1024 ** 2, "stats": {"inactive_file": 0}}}
