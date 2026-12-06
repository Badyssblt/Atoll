#!/usr/bin/env python3
"""Exposer une app sur Internet pour Atoll, via Tailscale Funnel (tourne en ROOT, lancé par systemd quand /run/atoll/expose apparaît).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne dans la boîte aux lettres /run/atoll/expose. Ce programme ne comprend que :

  scan                relève l'état (ce qui est déjà publié, adresse publique de la machine)
  on PORT CIBLE       publie sur https://<machine>.<tailnet>.ts.net:PORT l'app dont le port web publié est CIBLE
  off PORT            retire la publication de PORT

PORT est 8443 ou 10000 (Funnel n'accepte que 443, 8443 et 10000 ; le 443 reste à Atoll). CIBLE doit être un port publié sur l'IP
Tailscale par un conteneur du Centre d'apps (étiquette homelab-ui.store) : recontrôlé ici avec `docker ps`, jamais pris tel quel.
Il écrit l'état dans /run/atoll/expose.json (lisible par tous). Boîte aux lettres : jamais de lien symbolique suivi.
"""
import json
import os
import re
import subprocess
import sys
import time

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
PUBLIC_PORTS = (8443, 10000)
LABEL = "homelab-ui.store"
PUBLISHED = re.compile(r"(\d+\.\d+\.\d+\.\d+):(\d+)->")


def take(name: str) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, 64).decode("ascii", "ignore").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return text


def put(name: str, data: str) -> None:
    tmp = os.path.join(BOX, f".{name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, os.path.join(BOX, name))


def run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, "LC_ALL": "C"})


def parse_funnel(status: dict) -> list[dict]:
    """Entrées publiées sur Internet d'après `tailscale serve status --json` : [{host, port, target}] (target = port de l'app ou None)."""
    out = []
    web = status.get("Web") or {}
    for key, allowed in (status.get("AllowFunnel") or {}).items():
        host, _, port = key.rpartition(":")
        if not (allowed and port.isdigit()):
            continue
        proxy = next((h.get("Proxy", "") for h in ((web.get(key) or {}).get("Handlers") or {}).values() if h.get("Proxy")), "")
        m = re.search(r":(\d+)/?$", proxy)
        out.append({"host": host, "port": int(port), "target": int(m[1]) if m else None})
    return sorted(out, key=lambda e: e["port"])


def published_ports(docker_ps: str, ip: str) -> set[int]:
    """Ports publiés sur `ip` d'après `docker ps --format {{.Ports}}` (une ligne par conteneur)."""
    return {int(p) for line in docker_ps.splitlines() for i, p in PUBLISHED.findall(line) if i == ip}


def survey() -> dict:
    data = {"host": "", "ip": "", "funnel": [], "ports": list(PUBLIC_PORTS), "tailscale": True}
    try:
        data["ip"] = (run(["tailscale", "ip", "-4"]).stdout.split() or [""])[0]
        data["host"] = (json.loads(run(["tailscale", "status", "--json"]).stdout or "{}").get("Self") or {}).get("DNSName", "").rstrip(".")
        funnel = parse_funnel(json.loads(run(["tailscale", "serve", "status", "--json"]).stdout or "{}"))
        data["funnel"] = [{"port": e["port"], "url": f"https://{e['host']}:{e['port']}", "target": e["target"]} for e in funnel]
    except (OSError, ValueError, subprocess.SubprocessError):
        data["tailscale"] = False
    return data


def act(line: str, data: dict) -> str:
    """Exécute l'ordre ; renvoie un message. Lève ValueError pour un ordre refusé."""
    parts = line.split()
    if parts == ["scan"]:
        return "État relevé."
    if not data["tailscale"] or not data["ip"]:
        raise ValueError("Tailscale ne répond pas sur le serveur.")
    if len(parts) == 2 and parts[0] == "off" and parts[1].isdigit() and int(parts[1]) in PUBLIC_PORTS:
        port = int(parts[1])
        r = run(["tailscale", "funnel", f"--https={port}", "off"])
        if r.returncode:
            raise ValueError((r.stderr or r.stdout or "Échec du retrait.").strip()[:300])
        return f"Le port public {port} n'est plus publié."
    if len(parts) == 3 and parts[0] == "on" and parts[1].isdigit() and parts[2].isdigit() and int(parts[1]) in PUBLIC_PORTS:
        port, target = int(parts[1]), int(parts[2])
        if not 1024 <= target <= 65535:
            raise ValueError("Port de l'app invalide.")
        if any(e["port"] == port for e in data["funnel"]):
            raise ValueError(f"Le port public {port} est déjà utilisé : retire d'abord la publication existante.")
        ps = run(["docker", "ps", "--filter", f"label={LABEL}", "--format", "{{.Ports}}"]).stdout
        if target not in published_ports(ps, data["ip"]):
            raise ValueError("Ce port n'est pas celui d'une app du Centre d'apps.")
        r = run(["tailscale", "funnel", "--bg", f"--https={port}", f"http://{data['ip']}:{target}"], 90)
        if r.returncode:
            raise ValueError(explain((r.stderr or r.stdout or "Funnel a refusé.").strip())[:600])
        return f"Publiée sur https://{data['host']}:{port}"
    raise ValueError("Ordre inconnu.")


def explain(text: str) -> str:
    """Ce que Tailscale répond quand Funnel n'est pas prêt, traduit en « quoi faire » (le message d'origine, avec son lien, est gardé)."""
    low = text.lower()
    if "https" in low and ("cert" in low or "not enabled" in low or "serve" in low):
        todo = "Active les certificats HTTPS dans l'admin Tailscale (DNS › HTTPS Certificates) puis réessaie."
    elif "funnel" in low and any(w in low for w in ("not enabled", "not available", "disabled", "nodeattrs", "acl", "permission")):
        todo = "Autorise Funnel pour ce serveur dans l'admin Tailscale (Access controls : attribut « funnel » du nœud) puis réessaie."
    else:
        return text
    return f"{todo} Tailscale répond : {text}"


def main() -> int:
    line = take("expose")
    if not line:
        return 0
    data = survey()
    try:
        message, ok = act(line, data), True
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        message, ok = str(e) or "Échec.", False
    if line != "scan":
        data = survey()
    put("expose.json", json.dumps({**data, "action": line.split(" ")[0], "ok": ok, "message": message, "at": int(time.time())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
