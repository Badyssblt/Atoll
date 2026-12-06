#!/usr/bin/env python3
"""Réseau local pour Atoll (tourne en ROOT, lancé par systemd quand /run/atoll/net apparaît ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne dans la boîte aux lettres /run/atoll/net. Ce programme ne comprend que :

  scan                              ports en écoute (ss), appareils du réseau local (ip neigh), état du pare-feu (ufw)
  wake AA:BB:CC:DD:EE:FF            envoie un paquet Wake-on-LAN (diffusion UDP, port 9)
  speedtest                         mesure le débit (speedtest-cli, à installer : apt install speedtest-cli)
  allow|deny PORT/tcp|udp [CIDR]    ajoute une règle ufw (entrante)
  delete N                          retire la règle ufw numéro N
  enable | disable                  allume / éteint ufw ; « enable » autorise d'abord tailscale0 et SSH (22/tcp) pour ne pas couper l'accès

Chaque argument est revérifié ici par expression régulière ; les commandes sont lancées sans shell.
État écrit dans /run/atoll/net.json (lisible par tous). Jamais de lien symbolique suivi.
"""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, wait as wait_all

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
OUI = os.environ.get("ATOLL_OUI", "/usr/share/ieee-data/oui.txt")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
RULE_RE = re.compile(r"^(allow|deny) (\d{1,5})/(tcp|udp)(?: ([0-9a-fA-F:.]{2,45}(?:/\d{1,3})?))?$")
SKIP_DEV = ("docker", "br-", "veth", "lo", "tailscale", "virbr")
TAILNET = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def take(name: str) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, 200).decode("ascii", "ignore").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return text


def put(path: str, data: str) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def run(args: list[str], timeout: float = 20) -> str:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True).stdout


# ---------- ports en écoute ----------

def scope_of(addr: str) -> str:
    """local (cette machine seulement), tailnet (Tailscale seulement) ou all (toutes les interfaces ou le réseau local)."""
    a = addr.strip("[]").split("%", 1)[0]
    if a in ("*", "0.0.0.0", "::"):
        return "all"
    try:
        ip = ipaddress.ip_address(a)
    except ValueError:
        return "all"
    if ip.is_loopback:
        return "local"
    return "tailnet" if any(ip in n for n in TAILNET) else "all"


def parse_ss(text: str) -> list[dict]:
    """Sortie de `ss -H -tulpn` → [{proto, addr, port, process, scope}], sans doublons, triée par port."""
    out = {}
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 5 or cols[0] not in ("tcp", "udp"):
            continue
        local = cols[4]
        addr, _, port = local.rpartition(":")
        if not port.isdigit():
            continue
        m = re.search(r'users:\(\("([^"]{1,40})"', line)
        item = {"proto": cols[0], "addr": addr.strip("[]").split("%", 1)[0], "port": int(port), "process": m.group(1) if m else "",
                "scope": scope_of(addr)}
        out[(item["proto"], item["addr"], item["port"])] = item
    return sorted(out.values(), key=lambda p: (p["port"], p["proto"], p["addr"]))


# ---------- appareils du réseau local ----------

def vendors(macs: set[str]) -> dict[str, str]:
    """Fabricant d'après le début de l'adresse MAC (fichier IEEE du paquet ieee-data, s'il est installé)."""
    want = {m[:8].replace(":", "").upper(): m for m in macs}
    found = {}
    try:
        with open(OUI, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if "(base 16)" in line:
                    pre, _, name = line.partition("(base 16)")
                    if pre.strip() in want:
                        found[want[pre.strip()]] = name.strip()[:40]
    except OSError:
        pass
    return found


def names(ips: list[str], budget: float = 3.0) -> dict[str, str]:
    """Nom DNS inverse de chaque IP, en parallèle, sans dépasser `budget` secondes au total."""
    def one(ip):
        try:
            return socket.gethostbyaddr(ip)[0][:60]
        except OSError:
            return ""
    pool = ThreadPoolExecutor(max_workers=16)
    futs = {pool.submit(one, ip): ip for ip in ips}
    done, _ = wait_all(futs, timeout=budget)
    pool.shutdown(wait=False, cancel_futures=True)
    return {futs[f]: f.result() for f in done if f.result()}


def parse_neigh(items: list) -> list[dict]:
    """Sortie de `ip -j neigh` → appareils avec une adresse MAC, hors interfaces virtuelles (Docker, Tailscale…)."""
    out = {}
    for n in items:
        mac, ip, dev = (n.get("lladdr") or "").lower(), n.get("dst", ""), n.get("dev", "")
        if not MAC_RE.match(mac) or dev.startswith(SKIP_DEV) or "FAILED" in (n.get("state") or []):
            continue
        try:
            if ipaddress.ip_address(ip).is_link_local:
                continue
        except ValueError:
            continue
        cur = out.get(mac)
        if not cur or (":" in cur["ip"] and ":" not in ip):  # l'IPv4 d'abord : plus lisible
            out[mac] = {"mac": mac, "ip": ip, "dev": dev, "reachable": bool({"REACHABLE", "DELAY", "PROBE"} & set(n.get("state") or []))}
    return sorted(out.values(), key=lambda d: tuple(int(x) for x in d["ip"].split("."))[:4] if "." in d["ip"] else (999, d["ip"]))


# ---------- pare-feu ----------

def parse_ufw(text: str) -> dict:
    """Sortie de `ufw status numbered` → {active, rules: [{n, to, action, source}]}."""
    rules = []
    for line in text.splitlines():
        m = re.match(r"^\[\s*(\d+)\]\s+(.+?)\s{2,}(ALLOW|DENY|REJECT|LIMIT)(?: (IN|OUT|FWD))?\s+(.+?)\s*$", line)
        if m:
            rules.append({"n": int(m.group(1)), "to": m.group(2).strip(), "action": m.group(3) + (f" {m.group(4)}" if m.group(4) else ""),
                          "source": m.group(5).strip()})
    return {"active": "Status: active" in text, "rules": rules}


def firewall() -> dict:
    if not shutil.which("ufw"):
        return {"installed": False, "active": False, "rules": []}
    return {"installed": True, **parse_ufw(run(["ufw", "status", "numbered"]))}


def scan() -> dict:
    ports = parse_ss(run(["ss", "-H", "-tulpn"])) if shutil.which("ss") else []
    devices = parse_neigh(json.loads(run(["ip", "-j", "neigh"]) or "[]")) if shutil.which("ip") else []
    found = names([d["ip"] for d in devices])
    vend = vendors({d["mac"] for d in devices})
    for d in devices:
        d["name"], d["vendor"] = found.get(d["ip"], ""), vend.get(d["mac"], "")
    return {"ports": ports, "devices": devices, "firewall": firewall()}


# ---------- actions ----------

def magic(mac: str) -> bytes:
    raw = bytes.fromhex(mac.replace(":", ""))
    return b"\xff" * 6 + raw * 16


def wake(mac: str) -> str:
    if not MAC_RE.match(mac):
        raise ValueError("Adresse MAC invalide.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(magic(mac), ("255.255.255.255", 9))
    return f"Signal de réveil envoyé à {mac}"


def speedtest() -> dict:
    tool = shutil.which("speedtest-cli")
    if not tool:
        raise ValueError("speedtest-cli n'est pas installé : sudo apt install speedtest-cli")
    d = json.loads(run([tool, "--json", "--secure"], timeout=120))
    return {"down": round(d["download"] / 1e6, 1), "up": round(d["upload"] / 1e6, 1), "ping": round(d["ping"], 1),
            "server": f"{d.get('server', {}).get('sponsor', '')} ({d.get('server', {}).get('name', '')})"[:80], "at": int(time.time())}


def ufw(order: str) -> str:
    if not shutil.which("ufw"):
        raise ValueError("ufw n'est pas installé : sudo apt install ufw")
    if order == "enable":
        run(["ufw", "allow", "in", "on", "tailscale0"])  # Atoll reste joignable par Tailscale
        run(["ufw", "allow", "22/tcp"])                   # et SSH par le réseau local
        run(["ufw", "--force", "enable"])
        return "Pare-feu allumé (Tailscale et SSH autorisés)"
    if order == "disable":
        run(["ufw", "disable"])
        return "Pare-feu éteint"
    m = re.match(r"^delete (\d{1,4})$", order)
    if m:
        run(["ufw", "--force", "delete", m.group(1)])
        return f"Règle {m.group(1)} retirée"
    m = RULE_RE.match(order)
    if not m:
        raise ValueError("Ordre inconnu.")
    action, port, proto, src = m.groups()
    if not 1 <= int(port) <= 65535:
        raise ValueError("Port invalide.")
    if src:
        ipaddress.ip_network(src, strict=False)  # ValueError si la source n'est pas une adresse ou un réseau
        run(["ufw", action, "proto", proto, "from", src, "to", "any", "port", port])
    else:
        run(["ufw", action, f"{port}/{proto}"])
    return f"Règle ajoutée : {action} {port}/{proto}" + (f" depuis {src}" if src else "")


def apply(order: str) -> dict:
    """Exécute l'ordre ; renvoie l'état à écrire (sans ok/at). Lève ValueError pour un ordre refusé."""
    word = order.split(" ", 1)[0]
    if word == "scan":
        return {"message": "", **scan()}
    if word == "wake":
        return {"message": wake(order[5:].strip().lower())}
    if word == "speedtest":
        return {"message": "Mesure terminée", "speed": speedtest()}
    if word in ("allow", "deny", "delete", "enable", "disable"):
        msg = ufw(order)
        return {"message": msg, "firewall": firewall()}
    raise ValueError("Ordre inconnu.")


def main() -> int:
    order = take("net")
    if not order:
        return 0
    prev = {}
    try:
        with open(os.path.join(BOX, "net.json"), encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    try:
        st, ok = apply(order), True
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as e:
        msg = (e.stderr.strip() if isinstance(e, subprocess.CalledProcessError) and e.stderr else str(e)) or "Échec."
        st, ok = {"message": msg[:300]}, False
    # on garde le dernier scan et le dernier test de débit : une action ne les efface pas
    keep = {k: v for k, v in prev.items() if k in ("ports", "devices", "firewall", "speed")}
    put(os.path.join(BOX, "net.json"), json.dumps({**keep, **st, "ok": ok, "at": int(time.time())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
