"""Faux docker-socket-proxy pour développer sans Docker : python dev/fake_docker.py"""
import random
from fastapi import FastAPI

app = FastAPI()
C = [
    ("a", "forgejo", "running", {"homelab.group": "Jeux et développement", "homelab.description": "Git", "homelab.icon": "git"}, [3000, 2222], "healthy", 0),
    ("b", "minecraft-survie", "running", {"homelab.group": "Jeux et développement", "homelab.description": "3 joueurs connectés", "homelab.icon": "game"}, [25565], None, 2),
    ("c", "minecraft-creatif", "exited", {"homelab.group": "Jeux et développement", "homelab.description": "Arrêté depuis hier", "homelab.icon": "game"}, [], None, 0),
    ("d", "ntfy", "running", {"homelab.group": "Admin", "homelab.description": "Notifications", "homelab.icon": "bell"}, [8080], "unhealthy", 0),
    ("e", "samba", "running", {"homelab.group": "Fichiers", "homelab.description": "Partage « jeu »", "homelab.icon": "folder"}, [445], None, 0),
    ("f", "uptime-kuma", "running", {"homelab.group": "Admin", "homelab.description": "Surveillance", "homelab.icon": "shield"}, [3001], "healthy", 0),
]

@app.get("/containers/json")
def lst():
    return [{"Id": i * 64, "Names": ["/" + n], "State": s, "Image": "img", "Labels": l,
             "Ports": [{"PublicPort": p} for p in ports]} for i, n, s, l, ports, h, r in C]

@app.get("/containers/{cid}/json")
def insp(cid: str):
    h, r = next((h, r) for i, n, s, l, p, h, r in C if i == cid[0])
    st = {"StartedAt": "2026-12-03T06:05:00Z" if r else "2026-11-20T00:00:00Z"}
    if h: st["Health"] = {"Status": h}
    return {"State": st, "RestartCount": r}

@app.get("/containers/{cid}/stats")
def stats(cid: str):
    return {"cpu_stats": {"cpu_usage": {"total_usage": 1000 + random.randint(0, 900)}, "system_cpu_usage": 10000, "online_cpus": 4},
            "precpu_stats": {"cpu_usage": {"total_usage": 1000}, "system_cpu_usage": 0},
            "memory_stats": {"usage": random.randint(18, 3100) * 1024 ** 2, "stats": {"inactive_file": 0}}}
