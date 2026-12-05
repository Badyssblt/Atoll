#!/usr/bin/env python3
"""Disques pour Atoll (tourne en ROOT, lancé par systemd quand /run/atoll/storage apparaît ; voir install.sh).

Atoll n'a aucun droit sur l'hôte : il dépose une ligne dans la boîte aux lettres /run/atoll/storage. Ce programme ne comprend que :

  scan                relève l'état (disques amovibles, RAID mdadm, pools ZFS et leurs instantanés)
  mount NOM           monte une partition d'un disque USB / amovible dans /media/atoll/<nom> (nosuid, nodev, noexec)
  unmount NOM         démonte une partition montée par ce programme (sous /media/atoll seulement)
  snapshot JEU        crée l'instantané ZFS JEU@atoll-AAAAMMJJ-HHMMSS (jamais de suppression)

Chaque argument est revérifié contre ce que le système liste (lsblk, zfs list) : rien de ce qu'Atoll envoie n'est passé tel quel
à une commande. Il écrit l'état dans /run/atoll/storage.json (lisible par tous). Boîte aux lettres : jamais de lien symbolique suivi.
"""
import json
import os
import re
import subprocess
import sys
import time

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
MEDIA = os.environ.get("ATOLL_MEDIA", "/media/atoll")
OWNER = os.environ.get("ATOLL_UID", "")  # utilisateur de l'hôte : propriétaire des fichiers des disques FAT / exFAT / NTFS
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
NAME = re.compile(r"^[a-z0-9]{2,32}$")
DATASET = re.compile(r"^[A-Za-z0-9_.:/-]{1,200}$")
FOREIGN = ("vfat", "exfat", "ntfs", "ntfs3")  # sans propriétaires Linux : on les donne à l'utilisateur de l'hôte
MOUNTABLE = FOREIGN + ("ext4", "ext3", "ext2", "xfs", "btrfs")
MD_HEAD = re.compile(r"^(md\S+) : (\S+) (?:\((\S+)\) )?(raid\d+|linear|raid10)? ?(.*)$")
MD_STATUS = re.compile(r"\[(\d+)/(\d+)\] \[([U_]+)\]")
FLAGS = {"F": "en panne", "S": "de secours"}
MD_PROGRESS = re.compile(r"(recovery|resync|reshape|check) =\s*([\d.]+)%")


def take(name: str) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, 256).decode("ascii", "ignore").strip()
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


def removable(lsblk: dict) -> list[dict]:
    """Partitions (ou disques sans table) des disques USB / amovibles, depuis `lsblk -J -b`."""
    out = []

    def visit(node: dict, usb: bool, model: str) -> None:
        if node.get("fstype") and node.get("type") in ("part", "disk"):
            mp = node.get("mountpoint") or next((m for m in node.get("mountpoints") or [] if m), None)
            out.append({"name": node["name"], "size": int(node.get("size") or 0), "fstype": node["fstype"],
                        "label": node.get("label") or "", "model": model, "mountpoint": mp,
                        "mountable": node["fstype"] in MOUNTABLE, "ours": bool(mp and mp.startswith(MEDIA + "/"))})
        for c in node.get("children") or []:
            visit(c, usb, model)

    for disk in lsblk.get("blockdevices") or []:
        if disk.get("tran") == "usb" or disk.get("rm") in (True, "1", 1) or disk.get("hotplug") in (True, "1", 1):
            visit(disk, True, (disk.get("model") or "").strip())
    return out


def parse_mdstat(text: str) -> list[dict]:
    arrays, cur = [], None
    for line in text.splitlines():
        m = MD_HEAD.match(line)
        if m:
            devices = [d + (f" ({FLAGS.get(flag, flag)})" if flag else "") for d, flag in re.findall(r"(\w+)\[\d+\](?:\((\w)\))?", m[5])]
            cur = {"name": m[1], "state": m[2], "level": m[4] or "", "devices": devices, "status": "", "degraded": False, "progress": None}
            arrays.append(cur)
        elif cur:
            if s := MD_STATUS.search(line):
                cur["status"], cur["degraded"] = s[3], "_" in s[3]
            if p := MD_PROGRESS.search(line):
                cur["progress"] = {"kind": p[1], "percent": float(p[2])}
    return arrays


def parse_zpools(text: str) -> list[dict]:
    pools = []
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) == 5:
            pools.append({"name": f[0], "size": int(f[1]), "alloc": int(f[2]), "free": int(f[3]), "health": f[4], "snapshots": []})
    return pools


def parse_snapshots(text: str, pools: list[dict], keep: int = 50) -> None:
    by = {p["name"]: p for p in pools}
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) == 3 and (p := by.get(f[0].split("/")[0].split("@")[0])):
            p["snapshots"].append({"name": f[0], "used": int(f[1]), "created": int(f[2])})
    for p in pools:
        p["snapshots"] = sorted(p["snapshots"], key=lambda s: -s["created"])[:keep]


def survey() -> dict:
    data = {"devices": [], "raid": [], "zfs": [], "datasets": []}
    try:
        r = run(["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,TRAN,RM,HOTPLUG,FSTYPE,LABEL,MOUNTPOINT,MODEL"])
        data["devices"] = removable(json.loads(r.stdout or "{}"))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        data["raid"] = parse_mdstat(open("/proc/mdstat", encoding="utf-8").read())
    except OSError:
        pass
    try:
        data["zfs"] = parse_zpools(run(["zpool", "list", "-H", "-p", "-o", "name,size,alloc,free,health"]).stdout)
        if data["zfs"]:
            parse_snapshots(run(["zfs", "list", "-H", "-p", "-t", "snapshot", "-o", "name,used,creation"], 120).stdout, data["zfs"])
            data["datasets"] = datasets()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return data


def datasets() -> list[str]:
    return [d for d in run(["zfs", "list", "-H", "-o", "name", "-t", "filesystem,volume"]).stdout.split() if d]


def act(line: str, data: dict) -> str:
    """Exécute l'ordre ; renvoie un message. Lève ValueError pour un ordre refusé."""
    word, _, arg = line.partition(" ")
    if word == "scan":
        return "État relevé."
    if word in ("mount", "unmount"):
        dev = next((d for d in data["devices"] if NAME.match(arg) and d["name"] == arg), None)
        if not dev:
            raise ValueError("Disque amovible inconnu.")
        if word == "mount":
            if dev["mountpoint"]:
                raise ValueError(f"Déjà monté sur {dev['mountpoint']}.")
            if not dev["mountable"]:
                raise ValueError(f"Système de fichiers non pris en charge : {dev['fstype']}.")
            label = re.sub(r"[^A-Za-z0-9_-]", "", dev["label"])[:32] or dev["name"]
            target = os.path.join(MEDIA, label if not os.path.exists(os.path.join(MEDIA, label)) else dev["name"])
            os.makedirs(target, mode=0o755, exist_ok=True)
            opts = "nosuid,nodev,noexec" + (f",uid={OWNER},gid={OWNER}" if dev["fstype"] in FOREIGN and OWNER.isdigit() else "")
            r = run(["mount", "-o", opts, f"/dev/{dev['name']}", target], 120)
            if r.returncode:
                os.rmdir(target)
                raise ValueError((r.stderr or "Échec du montage.").strip()[:300])
            return f"{dev['name']} monté sur {target}."
        if not dev["ours"]:
            raise ValueError("Seuls les disques montés par Atoll (sous /media/atoll) se démontent ici.")
        r = run(["umount", f"/dev/{dev['name']}"], 120)
        if r.returncode:
            raise ValueError((r.stderr or "Échec du démontage (fichiers ouverts ?).").strip()[:300])
        try:
            os.rmdir(dev["mountpoint"])
        except OSError:
            pass
        return f"{dev['name']} démonté : tu peux le débrancher."
    if word == "snapshot":
        if not DATASET.match(arg) or arg not in data["datasets"]:
            raise ValueError("Jeu de données ZFS inconnu.")
        snap = f"{arg}@atoll-{time.strftime('%Y%m%d-%H%M%S')}"
        r = run(["zfs", "snapshot", snap], 120)
        if r.returncode:
            raise ValueError((r.stderr or "Échec de l'instantané.").strip()[:300])
        return f"Instantané {snap} créé."
    raise ValueError("Ordre inconnu.")


def main() -> int:
    line = take("storage")
    if not line:
        return 0
    data = survey()
    try:
        message, ok = act(line, data), True
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        message, ok = str(e) or "Échec.", False
    if line != "scan":
        data = survey()
    put("storage.json", json.dumps({**data, "action": line.split(" ")[0], "ok": ok, "message": message, "at": int(time.time())}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
