#!/usr/bin/env python3
"""Copie chiffrée hors site pour Atoll, avec restic (tourne en ROOT, sur l'hôte ; voir install.sh).

Atoll n'a aucun droit sur l'hôte. Les identifiants du dépôt (mot de passe, clés S3 ou SFTP) ne passent jamais par l'interface : ils sont
dans /etc/atoll/offsite.json (root, 0600), écrit par `atoll offsite` sur le serveur. Atoll ne peut que déposer un mot dans /run/atoll/offsite :

  run      lance une copie maintenant (la même que celle du minuteur de nuit)
  status   republie l'état (démarrage du serveur)

Une copie = `restic backup` des dossiers choisis, puis `restic forget --prune` selon la rétention (seulement si la copie a réussi).
Le dossier de dépôt est créé au premier passage (`restic init`). L'état (dernière copie réussie, dernière tentative, erreur) est gardé dans
/var/lib/atoll/offsite-status.json et publié dans /run/atoll/offsite.json (lisible par tous, sans aucun secret).

  atoll-offsite.py setup   assistant interactif (dépôt, mot de passe, dossiers, rétention)
  atoll-offsite.py run     copie maintenant (minuteur systemd)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit, urlunsplit

BOX = os.environ.get("ATOLL_BOX", "/run/atoll")
CONF = os.environ.get("ATOLL_OFFSITE_CONF", "/etc/atoll/offsite.json")
STATE_DIR = os.environ.get("ATOLL_STATE_DIR", "/var/lib/atoll")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
KEEP = {"daily": 7, "weekly": 4, "monthly": 6}
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,60}$")


def take(name: str, limit: int = 32) -> str:
    path = os.path.join(BOX, name)
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW)
    except OSError:
        return ""
    try:
        text = os.read(fd, limit).decode("utf-8", "replace").strip()
    finally:
        os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return text


def write_atomic(path: str, data: str, mode: int) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def hide_credentials(repo: str) -> str:
    """Adresse du dépôt sans mot de passe (« sftp:alice:mdp@hote:/d » → « sftp:alice@hote:/d »), pour l'affichage."""
    return re.sub(r"(?<=[:/])([^:/@\s]+):[^:/@\s]+@", lambda m: m.group(1) + "@", repo)


def load_conf(path: str = "") -> dict | None:
    try:
        return clean_conf(json.load(open(path or CONF, encoding="utf-8")))
    except (OSError, ValueError):
        return None


def clean_conf(c) -> dict | None:
    if not (isinstance(c, dict) and isinstance(c.get("repo"), str) and c["repo"] and isinstance(c.get("password"), str) and c["password"]):
        return None
    paths = [p for p in c.get("paths", []) if isinstance(p, str) and os.path.isabs(p)]
    return {"repo": c["repo"], "password": c["password"], "paths": paths,
            "env": {k: str(v) for k, v in (c.get("env") or {}).items() if ENV_RE.match(k)},
            "keep": {k: int(c.get("keep", {}).get(k, v)) for k, v in KEEP.items()}}


def restic_env(conf: dict) -> dict:
    return {**os.environ, **conf["env"], "RESTIC_REPOSITORY": conf["repo"], "RESTIC_PASSWORD": conf["password"], "LC_ALL": "C"}


def forget_args(keep: dict) -> list[str]:
    return ["forget", "--prune", "--keep-daily", str(keep["daily"]), "--keep-weekly", str(keep["weekly"]), "--keep-monthly", str(keep["monthly"])]


def parse_summary(output: str) -> dict:
    """Dernier message « summary » de `restic backup --json` : {snapshot, files, added, total}."""
    for line in reversed(output.splitlines()):
        try:
            j = json.loads(line)
        except ValueError:
            continue
        if isinstance(j, dict) and j.get("message_type") == "summary":
            return {"snapshot": str(j.get("snapshot_id", ""))[:8], "files": int(j.get("total_files_processed", 0)),
                    "added": int(j.get("data_added", 0)), "total": int(j.get("total_bytes_processed", 0))}
    return {}


def restic(conf: dict, *args: str, timeout: int = 86400) -> subprocess.CompletedProcess:
    return subprocess.run(["restic", *args], capture_output=True, text=True, timeout=timeout, env=restic_env(conf))


def status_path() -> str:
    return os.path.join(STATE_DIR, "offsite-status.json")


def read_status() -> dict:
    try:
        s = json.load(open(status_path(), encoding="utf-8"))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def publish(status: dict) -> None:
    """Garde l'état sur disque et le publie pour Atoll (rien de secret)."""
    os.makedirs(STATE_DIR, exist_ok=True)
    write_atomic(status_path(), json.dumps(status), 0o644)
    if os.path.isdir(BOX):
        write_atomic(os.path.join(BOX, "offsite.json"), json.dumps(status), 0o644)


def ensure_repo(conf: dict) -> None:
    """Crée le dépôt s'il n'existe pas ; lève RuntimeError s'il est injoignable ou refusé."""
    if restic(conf, "cat", "config", timeout=120).returncode:
        r = restic(conf, "init", timeout=300)
        if r.returncode:
            raise RuntimeError("Dépôt injoignable ou refusé : " + hide_credentials((r.stderr or r.stdout).strip()[-300:]))


def backup(conf: dict) -> dict:
    """Une copie complète ; renvoie les champs d'état à ajouter. Lève RuntimeError (message affichable)."""
    if not shutil.which("restic"):
        raise RuntimeError("restic n'est pas installé sur le serveur (apt install restic).")
    if not conf["paths"]:
        raise RuntimeError("Aucun dossier à copier : relance « atoll offsite ».")
    missing = [p for p in conf["paths"] if not os.path.exists(p)]
    if missing:
        raise RuntimeError(f"Dossier introuvable : {missing[0]}")
    ensure_repo(conf)
    r = restic(conf, "backup", "--json", "--tag", "atoll", *conf["paths"])
    out = parse_summary(r.stdout)
    if r.returncode not in (0, 3) or not out:  # 3 = certains fichiers illisibles : la copie existe quand même
        raise RuntimeError("La copie a échoué : " + (r.stderr or r.stdout).strip()[-300:])
    f = restic(conf, *forget_args(conf["keep"]))
    if f.returncode:
        out["warning"] = "Copie faite, mais le nettoyage des anciennes copies a échoué."
    if r.returncode == 3:
        out["warning"] = "Copie faite, certains fichiers étaient illisibles."
    return out


def run_once(conf: dict | None, now: float | None = None) -> dict:
    t0 = now if now is not None else time.time()
    prev = read_status()
    if conf is None:
        st = {**prev, "configured": False}
        publish(st)
        return st
    base = {**prev, "configured": True, "repo": hide_credentials(conf["repo"]), "paths": conf["paths"], "running": True, "started": int(t0)}
    publish(base)
    try:
        out = backup(conf)
        end = int(time.time())
        st = {"configured": True, "repo": base["repo"], "paths": base["paths"], "running": False, "ok": True, "at": end, "last_success": end,
              "duration": end - int(t0), "message": out.get("warning", ""), **{k: out[k] for k in ("snapshot", "files", "added", "total") if k in out}}
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        st = {**prev, "configured": True, "repo": base["repo"], "paths": base["paths"], "running": False, "ok": False, "at": int(time.time()), "message": str(e) or "Échec."}
    publish(st)
    return st


def locked_run(conf: dict | None) -> None:
    import fcntl  # absent sous Windows (tests) ; le service tourne sous Linux
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(os.path.join(STATE_DIR, "offsite.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return  # une copie est déjà en cours
        run_once(conf)


def apply_config(raw: str) -> None:
    """Réglages envoyés par Atoll (JSON) : teste le dépôt, les enregistre (root, 0600), répond dans offsite-config.json, puis lance la première copie."""
    at = int(time.time())

    def answer(ok: bool, message: str = "") -> None:
        write_atomic(os.path.join(BOX, "offsite-config.json"), json.dumps({"at": at, "ok": ok, "message": message}), 0o644)

    try:
        c = json.loads(raw)
        old = load_conf() or {}
        conf = clean_conf({"repo": c.get("repo", ""), "password": c.get("password") or old.get("password", ""),  # champ vide : on garde l'ancien
                           "env": c.get("env") or old.get("env", {}), "paths": c.get("paths", []), "keep": old.get("keep", {})})
        if not (conf and conf["paths"]):
            raise RuntimeError("Dépôt, mot de passe et dossiers (chemins absolus) sont obligatoires.")
        if not shutil.which("restic"):
            raise RuntimeError("restic n'est pas installé sur le serveur (apt install restic).")
        missing = [p for p in conf["paths"] if not os.path.exists(p)]
        if missing:
            raise RuntimeError(f"Dossier introuvable sur le serveur : {missing[0]}")
        ensure_repo(conf)
    except (ValueError, AttributeError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        answer(False, hide_credentials(str(e)) or "Échec.")
        return
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    write_atomic(CONF, json.dumps(conf, indent=2), 0o600)
    answer(True)
    locked_run(conf)


def setup() -> int:
    """Assistant interactif : écrit /etc/atoll/offsite.json (root, 0600)."""
    if os.geteuid() != 0:
        print("À lancer avec sudo : sudo atoll offsite")
        return 1
    if not shutil.which("restic"):
        print("restic n'est pas installé : sudo apt install restic")
        return 1
    old = load_conf() or {"env": {}, "paths": [], "keep": dict(KEEP)}
    ask = lambda q, d="": (input(f"{q}{f' [{d}]' if d else ''} : ").strip() or d)  # noqa: E731
    print("Dépôt restic, par exemple : sftp:user@hote:/chemin, s3:s3.amazonaws.com/seau, b2:seau:dossier, rclone:remote:dossier, /mnt/disque-externe")
    repo = ask("Dépôt", old.get("repo", ""))
    import getpass
    pw = getpass.getpass("Mot de passe du dépôt (chiffre les copies ; sans lui, elles sont perdues) : ") or old.get("password", "")
    env = dict(old["env"])
    print("Variables d'environnement du fournisseur (ex. AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, B2_ACCOUNT_ID). Ligne vide pour finir.")
    while True:
        line = input("NOM=valeur : ").strip()
        if not line:
            break
        k, _, v = line.partition("=")
        if ENV_RE.match(k) and v:
            env[k] = v
        else:
            print("  format : NOM=valeur (NOM en majuscules)")
    paths = [p for p in ask("Dossiers à copier (séparés par des virgules)", ",".join(old.get("paths", []))).split(",") if p.strip()]
    paths = [os.path.abspath(p.strip()) for p in paths]
    conf = {"repo": repo, "password": pw, "env": env, "paths": paths, "keep": old.get("keep", dict(KEEP))}
    if not (repo and pw and paths):
        print("Dépôt, mot de passe et dossiers sont obligatoires.")
        return 1
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    write_atomic(CONF, json.dumps(conf, indent=2), 0o600)
    print(f"Enregistré dans {CONF}. Première copie…")
    st = run_once(load_conf())
    print("OK : " + (st.get("snapshot") or "") if st.get("ok") else "Échec : " + st.get("message", ""))
    return 0 if st.get("ok") else 1


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "setup":
        return setup()
    if arg == "run":
        locked_run(load_conf())
        return 0
    cfg = take("offsite-config", 65536)
    if cfg:
        apply_config(cfg)
        return 0
    order = take("offsite")
    if order == "run":
        locked_run(load_conf())
    elif order == "status" or not arg:  # démarrage du serveur, ou ordre inconnu : on republie seulement
        publish({**read_status(), "configured": load_conf() is not None, "running": False})
    return 0


if __name__ == "__main__":
    sys.exit(main())
