"""Centre d'apps : installe des apps choisies à l'avance (catalog.json), jamais une image libre.

Ce que l'utilisateur peut choisir est volontairement étroit : les ports publiés (dans 1024-65535, libres)
et le nom du dossier de données (sous STORE_DATA_ROOT). Tout le reste vient du modèle relu :
image, dossiers montés dans le conteneur, variables d'environnement. Jamais de mode privilégié,
de capacités en plus, de réseau de l'hôte ni de socket Docker.

Pile d'apps (« sidecars » dans le catalogue) : une app peut s'accompagner d'autres conteneurs (base de données,
travailleur). Tous rejoignent un réseau privé `atoll-<id>`, créé à l'installation et supprimé à la désinstallation ;
seul le conteneur principal publie des ports. Les mots de passe sont tirés au hasard à la première installation
(`{secret:NOM}` dans le catalogue) et gardés dans la base d'Atoll pour qu'une réinstallation retrouve les données.
"""
import asyncio
import json
import re
import secrets as _secrets
import sqlite3
import time
from pathlib import Path

from .docker_client import DockerClient, DockerUnavailable
from .sso import BOOTSTRAP, Authentik, SsoError, check_sso, fill_sso

LABEL = "homelab-ui.store"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
SUB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9._-]+)?$")
PORT_MIN, PORT_MAX = 1024, 65535
SECRET_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,40}$")
TOKEN_RE = re.compile(r"\{secret:([A-Z][A-Z0-9_]*)\}")
ROLE = "homelab.role"  # étiquette des conteneurs d'accompagnement d'une pile
ENV_LABEL = "homelab-ui.env"  # variables choisies dans « Modifier » (JSON), gardées sur le conteneur pour survivre aux mises à jour
MAX_ENV, MAX_ENV_VALUE = 40, 2000


def slug(name: str) -> str:
    """Nom utilisable comme début d'adresse (jellyfin → jellyfin) : minuscules, chiffres et tirets."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:38].strip("-") or "app"


def stack_network(app_id: str) -> str:
    return f"atoll-{app_id}"


class Secrets:
    """Mots de passe tirés au hasard pour les piles, gardés dans la base d'Atoll (jamais renvoyés par l'API)."""

    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS store_secrets (app TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (app, name))")
        self._db.commit()

    def ensure(self, app_id: str, names: list[str]) -> dict[str, str]:
        out = {}
        for n in names:
            row = self._db.execute("SELECT value FROM store_secrets WHERE app = ? AND name = ?", (app_id, n)).fetchone()
            if not row:
                row = (_secrets.token_urlsafe(36),)
                self._db.execute("INSERT INTO store_secrets (app, name, value) VALUES (?, ?, ?)", (app_id, n, row[0]))
                self._db.commit()
            out[n] = row[0]
        return out


def fill(text: str, domain: str = "", bind_ip: str = "", secrets: dict | None = None) -> str:
    """Remplace {domain}, {bind_ip} et {secret:NOM} (le domaine est validé par traefik.py ; les secrets viennent d'Atoll)."""
    text = text.replace("{domain}", domain).replace("{bind_ip}", bind_ip)
    return TOKEN_RE.sub(lambda m: (secrets or {})[m.group(1)], text)


def read_env_label(raw: str | None) -> dict[str, str]:
    """Variables choisies par l'utilisateur, relues sur l'étiquette du conteneur (ignorées si l'étiquette est abîmée)."""
    try:
        env = json.loads(raw or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in env.items() if isinstance(k, str) and ENV_RE.match(k) and isinstance(v, str)} if isinstance(env, dict) else {}


def check_env(env: dict) -> dict[str, str]:
    if len(env) > MAX_ENV:
        raise StoreError(400, f"{MAX_ENV} variables au plus")
    for k, v in env.items():
        if not ENV_RE.match(k):
            raise StoreError(400, f"Variable « {k[:30]} » invalide : nom en MAJUSCULES, chiffres et _")
        if not isinstance(v, str) or len(v) > MAX_ENV_VALUE or "\0" in v:
            raise StoreError(400, f"Valeur de {k} invalide ({MAX_ENV_VALUE} caractères au plus)")
    return dict(env)


class StoreError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def check_volumes(app_id: str, volumes: list[dict]) -> None:
    for v in volumes:
        # « sub » : dossier de données sous STORE_DATA_ROOT ; « volume » : volume Docker nommé, toujours en lecture seule
        assert v["container"].startswith("/") and ":" not in v["container"], app_id
        assert SUB_RE.match(v["sub"]) if "sub" in v else (SUB_RE.match(v.get("volume", "")) and v.get("ro") is True), app_id


def check_app(a: dict) -> None:
    """Vérifie un modèle d'app (catalogue ou app personnalisée) ; lève AssertionError s'il est mal formé."""
    assert ID_RE.match(a["id"]), f"identifiant invalide : {a.get('id')}"
    assert IMAGE_RE.match(a["image"]), f"image invalide : {a['image']}"
    assert a["ports"], f"{a['id']} : aucun port"
    for p in a["ports"]:
        # Seul un port « imposé » (fixed) peut être sous 1024 (DNS, par exemple) : l'utilisateur ne le choisit jamais.
        assert 1 <= int(p["container"]) <= 65535 and (PORT_MIN if not p.get("fixed") else 1) <= int(p["default"]) <= PORT_MAX, a["id"]
    check_volumes(a["id"], a.get("volumes", []))
    assert all(SECRET_RE.match(s) for s in a.get("secrets", [])), f"{a['id']} : secrets"
    for sc in a.get("sidecars", []):
        assert SUB_RE.match(sc["name"]) and IMAGE_RE.match(sc["image"]), f"{a['id']} : conteneur d'accompagnement {sc.get('name')}"
        assert all(isinstance(c, str) for c in sc.get("cmd", [])) and isinstance(sc.get("inherit", False), bool), f"{a['id']} : {sc['name']}"
        assert "ports" not in sc, f"{a['id']} : seul le conteneur principal publie des ports"
        check_volumes(a["id"], sc.get("volumes", []))
        for k in sc.get("env", {}):
            assert re.match(r"^[A-Z_][A-Z0-9_]*$", k), f"{a['id']} : variable {k}"
    texts = [*a.get("env", {}).values(), *a.get("cmd", [])]
    for sc in a.get("sidecars", []):
        texts += [*sc.get("env", {}).values(), *sc.get("cmd", [])]
    assert all(n in a.get("secrets", []) for t in texts for n in TOKEN_RE.findall(t)), f"{a['id']} : secret non déclaré"
    for p in a["ports"]:
        assert isinstance(p.get("udp", False), bool) and isinstance(p.get("fixed", False), bool), a["id"]
    assert all(isinstance(c, str) for c in a.get("cmd", [])), f"{a['id']} : cmd"
    assert isinstance(a.get("note", ""), str)
    assert re.match(r"^[0-9]{1,5}(:[0-9]{1,5})?$", str(a.get("user", "0"))), f"{a['id']} : user"
    # Menus de l'app dans la barre de menus : chemins relatifs à l'adresse de l'app (jamais d'adresse complète).
    for m in a.get("menus", []):
        assert isinstance(m["label"], str) and m["items"], f"{a['id']} : menu"
        for it in m["items"]:
            assert isinstance(it["label"], str) and re.match(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/#?-]*$", it["path"]) and not it["path"].startswith("//"), f"{a['id']} : chemin de menu {it.get('path')}"
    assert isinstance(a.get("network", False), bool) and isinstance(a.get("needs_domain", False), bool), f"{a['id']} : network"
    if "sso" in a:
        check_sso(a["id"], a["sso"])
    for k in a.get("env", {}):
        assert re.match(r"^[A-Z_][A-Z0-9_]*$", k), f"{a['id']} : variable {k}"


def load_catalog(path: str | Path) -> dict[str, dict]:
    """Lit et vérifie le catalogue. Un modèle mal formé arrête le démarrage plutôt que d'être deviné."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for a in items:
        assert a["id"] not in out, f"identifiant en double : {a['id']}"
        check_app(a)
        out[a["id"]] = a
    return out


CUSTOM_PREFIX = "perso-"
ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
MAX_CUSTOM = 30


def build_custom(raw: dict) -> dict:
    """Modèle d'app depuis un formulaire : image, ports, dossiers de données, variables. Jamais de commande, de pile, de secret,
    de réseau ni de dossier de l'hôte : seuls des sous-dossiers de STORE_DATA_ROOT peuvent être montés. Lève StoreError (400)."""
    try:
        name = str(raw["name"]).strip()
        assert 1 <= len(name) <= 40, "nom"
        image = str(raw["image"]).strip()
        assert IMAGE_RE.match(image), "image (ex. nginx:1.27 ou ghcr.io/proprio/app:latest)"
        ports = []
        for i, p in enumerate(raw.get("ports") or []):
            c = int(p["container"])
            assert 1 <= c <= 65535, f"port {c}"
            default = int(p.get("default") or (c if c >= PORT_MIN else c + 8000))
            ports.append({"container": c, "default": default, "label": str(p.get("label") or f"Port {c}")[:40],
                          **({"udp": True} if p.get("udp") else {}), **({"web": True} if p.get("web") else {})})
        assert 1 <= len(ports) <= 10, "1 à 10 ports"
        assert len({p["container"] for p in ports}) == len(ports), "port en double"
        if not any(p.get("web") for p in ports):
            ports[0]["web"] = True
        vols = [{"container": str(v["container"]).strip(), "sub": str(v["sub"]).strip(), "label": str(v.get("label") or v["sub"])[:60]}
                for v in raw.get("volumes") or []]
        assert len(vols) <= 10 and len({v["sub"] for v in vols}) == len(vols), "dossiers de données"
        env = {str(k).strip(): str(v)[:500] for k, v in (raw.get("env") or {}).items()}
        assert len(env) <= 30 and all(ENV_RE.match(k) for k in env), "variables d'environnement (MAJUSCULES_ET_CHIFFRES)"
        app = {"id": (CUSTOM_PREFIX + slug(name))[:41].rstrip("-"), "name": name, "category": "Perso", "icon": "box", "tint": "#5d656d",
               "summary": str(raw.get("summary") or "App personnalisée")[:120], "image": image, "ports": ports, "volumes": vols,
               "env": env, "custom": True}
        check_app(app)
    except (KeyError, TypeError, ValueError, AssertionError) as e:
        raise StoreError(400, f"Modèle refusé : {e}") from e
    return app


class CustomApps:
    """Apps ajoutées par l'administrateur (modèles gardés dans la base d'Atoll, revalidés à chaque lecture)."""

    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS custom_apps (id TEXT PRIMARY KEY, model TEXT NOT NULL)")
        self._db.commit()

    def load(self) -> dict[str, dict]:
        out = {}
        for sid, model in self._db.execute("SELECT id, model FROM custom_apps ORDER BY id"):
            try:
                a = json.loads(model)
                check_app(a)
                out[sid] = {**a, "custom": True}
            except (ValueError, KeyError, TypeError, AssertionError):
                continue  # un modèle abîmé est ignoré plutôt que d'empêcher le démarrage
        return out

    def save(self, app: dict) -> None:
        self._db.execute("INSERT OR REPLACE INTO custom_apps (id, model) VALUES (?, ?)", (app["id"], json.dumps(app, ensure_ascii=False)))
        self._db.commit()

    def delete(self, sid: str) -> None:
        self._db.execute("DELETE FROM custom_apps WHERE id = ?", (sid,))
        self._db.commit()


def used_ports(containers: list[dict]) -> set[int]:
    return {p["PublicPort"] for c in containers for p in (c.get("Ports") or []) if p.get("PublicPort")}


def free_port(wanted: int, taken: set[int]) -> int:
    p = wanted
    while p in taken and p < PORT_MAX:
        p += 1
    return p


def protos(app: dict, container_port: int) -> tuple[str, ...]:
    """Protocoles publiés pour un port : tcp, et udp en plus si le modèle le demande (ex. RustDesk, 21116)."""
    p = next(p for p in app["ports"] if int(p["container"]) == int(container_port))
    return ("tcp", "udp") if p.get("udp") else ("tcp",)


def binds(volumes: list[dict], root: str, folder: str) -> list[str]:
    return [f"{v['volume']}:{v['container']}:ro" if "volume" in v else f"{root.rstrip('/')}/{folder}/{v['sub']}:{v['container']}"
            for v in volumes]


def sidecar_body(app: dict, sc: dict, folder: str, data_root: str, secrets: dict) -> dict:
    """Conteneur d'accompagnement d'une pile : même sécurité que le principal, aucun port publié, réseau de la pile."""
    env = {**(app.get("env", {}) if sc.get("inherit") else {}), **sc.get("env", {})}
    vols = [*(app.get("volumes", []) if sc.get("inherit") else []), *sc.get("volumes", [])]
    cmd = [fill(c, secrets=secrets) for c in sc.get("cmd", [])]
    return {
        "Image": sc["image"],
        "Env": [f"{k}={fill(v, secrets=secrets)}" for k, v in env.items()],
        "Labels": {LABEL: app["id"], ROLE: sc["name"], "homelab.group": "Apps", "homelab.description": app["summary"][:120],
                   "homelab.icon": app.get("icon", "box")},
        **({"Cmd": cmd} if cmd else {}),
        "HostConfig": {
            "Binds": binds(vols, data_root, folder),
            "RestartPolicy": {"Name": "unless-stopped"},
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
            "NetworkMode": stack_network(app["id"]),
        },
    }


def container_body(app: dict, ports: dict[int, int], folder: str, data_root: str, bind_ip: str, network: str = "",
                   domain: str = "", secrets: dict | None = None, sso_env: dict | None = None, extra_env: dict | None = None) -> dict:
    root = data_root.rstrip("/")
    # {domain}, {bind_ip} et {secret:NOM} dans « cmd » et « env » : remplacés à l'installation
    cmd = [fill(c, domain, bind_ip, secrets) for c in app.get("cmd", [])]
    body = {
        "Image": app["image"],
        "Env": [f"{k}={v}" for k, v in {**{k: fill(v, domain, bind_ip, secrets) for k, v in app.get("env", {}).items()}, **(sso_env or {}), **(extra_env or {})}.items()],
        "Labels": {LABEL: app["id"], "homelab.group": "Apps", "homelab.description": app["summary"][:120],
                   "homelab.icon": app.get("icon", "box"), **({ENV_LABEL: json.dumps(extra_env)} if extra_env else {})},
        **({"Cmd": cmd} if cmd else {}),
        # « user » : les images qui tournent sans être root (Grafana, n8n…) n'écrivent pas dans un dossier que Docker a créé en root.
        **({"User": str(app["user"])} if app.get("user") is not None else {}),
        "ExposedPorts": {f"{c}/{proto}": {} for c, _ in ports.items() for proto in protos(app, c)},
        "HostConfig": {
            "PortBindings": {f"{c}/{proto}": [{"HostIp": bind_ip, "HostPort": str(h)}] for c, h in ports.items() for proto in protos(app, c)},
            "Binds": binds(app.get("volumes", []), root, folder),
            "RestartPolicy": {"Name": "unless-stopped"},
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
        },
    }
    if app.get("sidecars"):  # pile : réseau privé de l'app
        body["HostConfig"]["NetworkMode"] = stack_network(app["id"])
    # Réseau réservé aux apps qui le demandent (« network »: true) : jamais celui d'Atoll ni du proxy Docker en écriture.
    elif app.get("network") and network:
        body["HostConfig"]["NetworkMode"] = network
    return body


class AppStore:
    def __init__(self, docker: DockerClient, catalog: dict[str, dict], data_root: str, bind_ip: str,
                 frame_offset: int = 0, frames_file: str | None = None, network: str = "", secrets: Secrets | None = None,
                 custom: "CustomApps | None" = None):
        self.custom = custom
        self.docker, self.catalog = docker, {**catalog, **(custom.load() if custom else {})}
        self.secrets = secrets or Secrets(":memory:")
        self.data_root, self.bind_ip, self.network = data_root, bind_ip, network
        # Relais d'encadrement (frame_proxy.py) : il lit frames.json et écoute sur port web + frame_offset.
        self.frame_offset, self.frames_file, self._frames = frame_offset, frames_file, None
        self.jobs: dict[str, dict] = {}  # id → {state, step, error}
        self.sso_notes: dict[str, str] = {}  # id → ce qui s'est passé avec Authentik à la dernière création (pour le journal)
        self.available: set[str] = set()  # apps dont une image plus récente est déjà téléchargée
        self.check: dict = {"state": "idle", "step": None, "at": None, "error": None}
        self._tasks: set[asyncio.Task] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.data_root and self.bind_ip)

    async def installed(self) -> tuple[dict[str, dict], set[int]]:
        containers = await self.docker.list_containers()
        mine, side = {}, {}
        for c in containers:
            labels = c.get("Labels") or {}
            sid = labels.get(LABEL)
            if not sid:
                continue
            entry = {"container": c["Id"][:12], "name": c["Names"][0].lstrip("/"), "state": c.get("State"), "image_id": c.get("ImageID", ""),
                     "ports": sorted({p["PublicPort"] for p in c.get("Ports") or [] if p.get("PublicPort")}),
                     "map": {str(p["PrivatePort"]): p["PublicPort"] for p in c.get("Ports") or [] if p.get("PublicPort") and p.get("PrivatePort")}}
            if not labels.get(ROLE):
                entry["env"] = read_env_label(labels.get(ENV_LABEL))
            if labels.get(ROLE):  # conteneur d'accompagnement : rattaché à l'app principale
                side.setdefault(sid, []).append(entry)
            else:
                mine[sid] = entry
        for sid, entry in mine.items():
            entry["members"] = side.get(sid, [])
        return mine, used_ports(containers)

    async def view(self) -> list[dict]:
        mine, taken = await self.installed()
        out = []
        for a in self.catalog.values():
            inst = mine.get(a["id"])
            ports = [{**p, "suggested": p["default"] if p.get("fixed") else free_port(p["default"], taken)} for p in a["ports"]]
            web = next((p for p in a["ports"] if p.get("web")), None)
            web_port = inst["ports"][a["ports"].index(web)] if inst and web and len(inst["ports"]) > a["ports"].index(web) else None
            frame = web_port + self.frame_offset if web_port and self.frame_offset and web_port + self.frame_offset <= 65535 else None
            out.append({
                "id": a["id"], "name": a["name"], "category": a["category"], "summary": a["summary"],
                "icon": a.get("icon", "box"), "tint": a.get("tint", "#5d656d"), "image": a["image"], "note": a.get("note", ""), "custom": bool(a.get("custom")),
                "ports": ports, "volumes": [v for v in a.get("volumes", []) if "sub" in v],
                # les variables choisies peuvent contenir des mots de passe : GET /api/store est ouvert aux invités, elles passent par /config
                "installed": {k: v for k, v in inst.items() if k != "env"} if inst else None,
                "stack": [sc["name"] for sc in a.get("sidecars", [])], "menus": a.get("menus", []), "sso": bool(a.get("sso")),
                "web_port": web_port, "frame_port": frame,
                "job": self.jobs.get(a["id"]), "update": a["id"] in self.available,
            })
        webs = sorted(o["web_port"] for o in out if o["frame_port"])
        if self.frames_file and webs != self._frames:
            Path(self.frames_file).write_text(json.dumps(webs), encoding="utf-8")
            self._frames = webs
        return out

    async def add_custom(self, raw: dict) -> dict:
        if not (self.custom and self.enabled):
            raise StoreError(403, "Centre d'apps désactivé (STORE_DATA_ROOT et STORE_BIND_IP)")
        app = build_custom(raw)
        if app["id"] in self.catalog and not self.catalog[app["id"]].get("custom"):
            raise StoreError(409, "Ce nom est déjà pris par une app du catalogue")
        mine, _ = await self.installed()
        if app["id"] in mine:
            raise StoreError(409, "Cette app est installée : désinstalle-la avant de modifier son modèle")
        if sum(1 for a in self.catalog.values() if a.get("custom")) >= MAX_CUSTOM and app["id"] not in self.catalog:
            raise StoreError(409, f"{MAX_CUSTOM} apps personnalisées au plus")
        self.custom.save(app)
        self.catalog[app["id"]] = app
        return app

    async def remove_custom(self, sid: str) -> None:
        app = self.catalog.get(sid)
        if not (app and app.get("custom")):
            raise StoreError(404, "App personnalisée inconnue")
        mine, _ = await self.installed()
        if sid in mine:
            raise StoreError(409, "Désinstalle l'app avant de supprimer son modèle")
        self.custom.delete(sid)
        del self.catalog[sid]

    async def authentik(self) -> tuple[str, str] | None:
        """(adresse, jeton d'API) d'Authentik s'il est installé par le centre d'apps et que son jeton est lisible, sinon None."""
        mine, _ = await self.installed()
        inst = mine.get("authentik")
        if not inst or inst["state"] != "running" or "9000" not in inst["map"]:
            return None
        env = (await self.docker.inspect(inst["container"])).get("Config", {}).get("Env") or []
        token = next((e.split("=", 1)[1] for e in env if e.startswith(BOOTSTRAP + "=")), "")
        return (f"http://{self.bind_ip}:{inst['map']['9000']}", token) if token else None

    async def sso_env(self, app: dict, domain: str) -> dict:
        """Variables OpenID Connect de l'app, après avoir créé son fournisseur et son application dans Authentik (au mieux : en cas de
        souci l'app s'installe quand même, sans connexion unique, et la raison est écrite dans le journal)."""
        sid = app["id"]
        self.sso_notes.pop(sid, None)
        if not app.get("sso") or sid == "authentik":
            return {}
        access = await self.authentik()
        if not access:
            self.sso_notes[sid] = "connexion unique non configurée : Authentik absent ou sans jeton d'API"
            return {}
        try:
            vals = await Authentik(*access).provision(sid, app["name"], app["sso"]["callback"], self.bind_ip, domain)
        except SsoError as e:
            self.sso_notes[sid] = f"connexion unique non configurée : {e}"
            return {}
        self.sso_notes[sid] = "connexion unique Authentik configurée"
        return fill_sso(app["sso"]["env"], vals)

    async def check_install(self, sid: str, ports: dict, folder: str) -> tuple[dict, dict[int, int]]:
        app = self.catalog.get(sid)
        if not app:
            raise StoreError(404, "App absente du catalogue")
        if not self.enabled:
            raise StoreError(403, "Centre d'apps désactivé (STORE_DATA_ROOT et STORE_BIND_IP)")
        if app.get("network") and not self.network:
            raise StoreError(409, "Cette app a besoin du réseau des apps : mets Atoll à jour (commande « atoll update ») pour le créer")
        if self.jobs.get(sid, {}).get("state") == "installing":
            raise StoreError(409, "Installation déjà en cours")
        if not FOLDER_RE.match(folder or ""):
            raise StoreError(400, "Nom de dossier invalide : lettres minuscules, chiffres, - et _")
        mine, taken = await self.installed()
        if sid in mine:
            raise StoreError(409, "Déjà installée")
        chosen: dict[int, int] = {}
        for p in app["ports"]:
            raw = p["default"] if p.get("fixed") else ports.get(str(p["container"]), p["default"])
            if p.get("fixed") and raw in taken:
                raise StoreError(409, f"Le port {raw} (imposé par cette app) est déjà utilisé : libère-le d'abord")
            if not isinstance(raw, int) or isinstance(raw, bool) or not (1 if p.get("fixed") else PORT_MIN) <= raw <= PORT_MAX:
                raise StoreError(400, f"Port invalide pour « {p['label']} » : entre {PORT_MIN} et {PORT_MAX}")
            if raw in taken or raw in chosen.values():
                raise StoreError(409, f"Le port {raw} est déjà utilisé")
            chosen[int(p["container"])] = raw
        return app, chosen

    def start_install(self, app: dict, ports: dict[int, int], folder: str, on_done, domain: str = "", sso: bool = True) -> None:
        sid = app["id"]
        self.jobs[sid] = {"state": "installing", "step": "Téléchargement de l'image", "error": None}

        async def run():
            job = self.jobs[sid]
            sidecars = app.get("sidecars", [])
            made: list[str] = []  # conteneurs créés : retirés si l'installation échoue, pour qu'on puisse réessayer
            try:
                await self._pull_all(app, job)
                await self._create_all(app, ports, folder, domain, job, made, sso)
                self.jobs.pop(sid, None)
                await on_done(sid, "ok", f"ports {', '.join(map(str, ports.values()))}, dossier {folder}"
                                         + (f", {1 + len(sidecars)} conteneurs" if sidecars else "")
                                         + (f", {self.sso_notes[sid]}" if sid in self.sso_notes else ""))
            except (DockerUnavailable, KeyError) as e:
                await self._rollback(made, stack_network(sid) if sidecars else "")
                self.jobs[sid] = {"state": "error", "step": None, "error": str(e)[:300] or "Docker a refusé"}
                await on_done(sid, "failed", str(e)[:200])

        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def _create_all(self, app: dict, ports: dict[int, int], folder: str, domain: str, job: dict, made: list[str], sso: bool = True,
                          env: dict | None = None) -> None:
        """Crée et démarre la pile : réseau, conteneurs d'accompagnement, puis le conteneur principal (installation et mise à jour)."""
        sid, sidecars = app["id"], app.get("sidecars", [])
        secrets = self.secrets.ensure(sid, app.get("secrets", []))
        if sidecars:
            job["step"] = "Création du réseau de l'app"
            await self.docker.create_network(stack_network(sid), {LABEL: sid})
        for sc in sidecars:  # d'abord la base de données et les travailleurs, le conteneur principal en dernier
            job["step"] = f"Démarrage : {sc['name']}"
            cid = await self.docker.create(f"{sid}-{sc['name']}", sidecar_body(app, sc, folder, self.data_root, secrets))
            made.append(cid)
            await self.docker.act(cid, "start")
        job["step"] = "Connexion unique avec Authentik"
        sso_env = await self.sso_env(app, domain) if sso else {}
        job["step"] = "Création du conteneur"
        cid = await self.docker.create(sid, container_body(app, ports, folder, self.data_root, self.bind_ip, self.network, domain, secrets, sso_env, env))
        made.append(cid)
        job["step"] = "Démarrage"
        await self.docker.act(cid, "start")

    async def _pull_all(self, app: dict, job: dict) -> None:
        for img in dict.fromkeys([app["image"], *(sc["image"] for sc in app.get("sidecars", []))]):
            async for status in self.docker.pull(img):
                if status:
                    job["step"] = f"Téléchargement : {status}"[:90]

    async def _outdated(self, app: dict, inst: dict) -> bool:
        """Vrai si un conteneur de l'app tourne sur une image plus ancienne que celle qu'on vient de télécharger."""
        want = {app["image"]: inst, **{sc["image"]: m for sc in app.get("sidecars", []) for m in inst.get("members", []) if m["name"] == f"{app['id']}-{sc['name']}"}}
        for image, c in want.items():
            local = await self.docker.image_id(image)
            if local and c.get("image_id") and local != c["image_id"]:
                return True
        return False

    def start_check(self, on_done) -> None:
        """Télécharge les images de chaque app installée (Docker ne retélécharge que ce qui a changé) et note celles qui ont une nouvelle version."""
        if self.check["state"] == "running":
            return
        self.check = {"state": "running", "step": "Préparation", "at": None, "error": None}

        async def run():
            try:
                mine, _ = await self.installed()
                found = set()
                for sid, inst in mine.items():
                    app = self.catalog.get(sid)
                    if not app:
                        continue
                    self.check["step"] = f"Vérification : {app['name']}"
                    await self._pull_all(app, {})
                    if await self._outdated(app, inst):
                        found.add(sid)
                self.available = found
                self.check = {"state": "idle", "step": None, "at": int(time.time()), "error": None}
                await on_done("ok", f"{len(found)} mise(s) à jour disponible(s)")
            except DockerUnavailable as e:
                self.check = {"state": "error", "step": None, "at": None, "error": str(e)[:300] or "Docker a refusé"}
                await on_done("failed", str(e)[:200])

        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    @staticmethod
    def folder_of(inspected: dict, data_root: str, fallback: str) -> str:
        """Dossier de données d'une app installée, relu dans les montages de son conteneur (la mise à jour le garde tel quel)."""
        root = data_root.rstrip("/") + "/"
        for b in inspected.get("HostConfig", {}).get("Binds") or []:
            src = b.split(":", 1)[0]
            if src.startswith(root):
                name = src[len(root):].split("/", 1)[0]
                if FOLDER_RE.match(name):
                    return name
        return fallback

    async def check_update(self, sid: str) -> tuple[dict, dict, dict[int, int], str]:
        app = self.catalog.get(sid)
        if not app:
            raise StoreError(404, "App absente du catalogue")
        if not self.enabled:
            raise StoreError(403, "Centre d'apps désactivé (STORE_DATA_ROOT et STORE_BIND_IP)")
        if self.jobs.get(sid, {}).get("state") in ("installing", "updating"):
            raise StoreError(409, "Une opération est déjà en cours sur cette app")
        mine, _ = await self.installed()
        inst = mine.get(sid)
        if not inst:  # on ne touche qu'aux conteneurs installés par le centre d'apps
            raise StoreError(404, "App non installée")
        ports = {int(c): int(h) for c, h in inst["map"].items()}
        inspected = await self.docker.inspect(inst["container"])
        return app, inst, ports, self.folder_of(inspected, self.data_root, sid)

    async def check_edit(self, sid: str, ports: dict, env: dict) -> tuple[dict, dict, dict[int, int], dict[int, int], str, dict]:
        """Nouveaux ports et variables d'une app installée : mêmes règles qu'à l'installation ; ses propres ports comptent comme libres."""
        app, inst, old_ports, folder = await self.check_update(sid)
        _, taken = await self.installed()
        taken -= set(inst["ports"])
        chosen: dict[int, int] = {}
        for p in app["ports"]:
            c = int(p["container"])
            raw = old_ports.get(c, p["default"]) if p.get("fixed") else ports.get(str(c), old_ports.get(c, p["default"]))
            if not isinstance(raw, int) or isinstance(raw, bool) or not (1 if p.get("fixed") else PORT_MIN) <= raw <= PORT_MAX:
                raise StoreError(400, f"Port invalide pour « {p.get('label') or c} » : entre {PORT_MIN} et {PORT_MAX}")
            if raw in taken or raw in chosen.values():
                raise StoreError(409, f"Le port {raw} est déjà utilisé")
            chosen[c] = raw
        return app, inst, chosen, old_ports, folder, check_env(env)

    def start_update(self, app: dict, inst: dict, ports: dict[int, int], folder: str, on_done, domain: str = "", sso: bool = True,
                     env: dict | None = None, pull: bool = True, old: tuple[dict, dict] | None = None) -> None:
        """Mise à jour : télécharge la nouvelle image, retire les conteneurs (les données restent dans leur dossier), les recrée.
        Sert aussi à « Modifier » (pull=False, nouveaux ports et variables) : si la nouvelle configuration échoue, `old` (ports, variables) est rétablie."""
        sid = app["id"]
        env = inst.get("env", {}) if env is None else env
        self.jobs[sid] = {"state": "updating", "step": "Téléchargement de l'image" if pull else "Application des réglages", "error": None}

        async def run():
            job = self.jobs[sid]
            made: list[str] = []
            try:
                if pull:
                    await self._pull_all(app, job)
                job["step"] = "Arrêt de l'ancienne version"
                for c in [inst, *inst.get("members", [])]:
                    if c["state"] == "running":
                        await self.docker.act(c["container"], "stop")
                    await self.docker.remove(c["container"])
                await self._create_all(app, ports, folder, domain, job, made, sso, env)
                self.jobs.pop(sid, None)
                self.available.discard(sid)
                await on_done(sid, "ok", f"dossier {folder}" + (f", {self.sso_notes[sid]}" if sid in self.sso_notes else ""))
            except (DockerUnavailable, KeyError) as e:
                await self._rollback(made, "")
                why = str(e)[:300] or "Docker a refusé"
                if old:  # « Modifier » : on remet l'app comme avant
                    try:
                        await self._create_all(app, old[0], folder, domain, job, [], sso, old[1])
                        self.jobs[sid] = {"state": "error", "step": None, "error": f"{why} : réglages précédents rétablis."}
                        await on_done(sid, "failed", f"{why[:150]}, réglages précédents rétablis")
                        return
                    except (DockerUnavailable, KeyError):
                        pass
                self.jobs[sid] = {"state": "error", "step": None, "error": why + " : les données sont intactes, réinstalle l'app avec le même dossier."}
                await on_done(sid, "failed", str(e)[:200])

        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def _rollback(self, made: list[str], network: str) -> None:
        """Retire ce qu'une installation ratée a créé (au mieux : une erreur ici ne doit pas masquer la vraie cause)."""
        for cid in reversed(made):
            for step in (lambda: self.docker.act(cid, "stop"), lambda: self.docker.remove(cid)):
                try:
                    await step()
                except Exception:  # noqa: BLE001
                    pass
        if network:
            try:
                await self.docker.remove_network(network)
            except Exception:  # noqa: BLE001
                pass

    async def uninstall(self, sid: str) -> str:
        if sid not in self.catalog:
            raise StoreError(404, "App absente du catalogue")
        mine, _ = await self.installed()
        inst = mine.get(sid)
        if not inst:  # on ne supprime jamais un conteneur qui n'a pas été installé par le centre d'apps
            raise StoreError(404, "App non installée")
        # le conteneur principal d'abord (il cesse de répondre), puis ceux d'accompagnement
        for c in [inst, *inst.get("members", [])]:
            if c["state"] == "running":
                await self.docker.act(c["container"], "stop")
            await self.docker.remove(c["container"])
        if self.catalog[sid].get("sidecars"):
            await self.docker.remove_network(stack_network(sid))
        self.jobs.pop(sid, None)
        return inst["container"]


# ---------- routes ----------

from fastapi import APIRouter, HTTPException, Request  # noqa: E402
from pydantic import BaseModel  # noqa: E402


class InstallBody(BaseModel):
    ports: dict[str, int] = {}
    folder: str = ""
    sso: bool = True  # raccorder l'app à Authentik s'il est installé (aucun réglage à la main)
    traefik: bool = False  # donner aussi une adresse à l'app derrière Traefik (domaine choisi dans Traefik)


class ConfirmBody(BaseModel):
    confirm: bool = False


class PortSpec(BaseModel):
    container: int
    default: int | None = None
    udp: bool = False
    web: bool = False
    label: str = ""


class VolumeSpec(BaseModel):
    container: str
    sub: str
    label: str = ""


class EditBody(BaseModel):
    ports: dict[str, int] = {}
    env: dict[str, str] = {}
    confirm: bool = False


class CustomBody(BaseModel):
    name: str
    image: str
    summary: str = ""
    ports: list[PortSpec] = []
    volumes: list[VolumeSpec] = []
    env: dict[str, str] = {}


def make_router(store: AppStore, audit, actor_of, read_only: bool, refresh, routes=None) -> APIRouter:
    r = APIRouter(prefix="/api/store")

    @r.get("")
    async def catalog():
        try:
            apps = await store.view()
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        return {"enabled": store.enabled and not read_only, "read_only": read_only, "data_root": store.data_root, "apps": apps, "check": store.check}

    @r.post("/custom", status_code=201)
    async def add_custom(body: CustomBody, request: Request):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-custom-add", body.name[:40], "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        try:
            app = await store.add_custom(body.model_dump())
        except StoreError as e:
            await audit.record(who, "app-custom-add", body.name[:40], "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        await audit.record(who, "app-custom-add", app["id"], "ok", app["image"])
        await refresh()
        return {"id": app["id"]}

    @r.delete("/custom/{sid}")
    async def remove_custom(sid: str, request: Request, body: ConfirmBody | None = None):
        who = actor_of(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        if not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            await store.remove_custom(sid)
        except StoreError as e:
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        await audit.record(who, "app-custom-delete", sid, "ok")
        await refresh()
        return {"removed": True}

    @r.post("/{sid}/install", status_code=202)
    async def install(sid: str, body: InstallBody, request: Request):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-install", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        try:
            app, ports = await store.check_install(sid, body.ports, body.folder or sid)
        except StoreError as e:
            await audit.record(who, "app-install", sid, "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")

        if app.get("needs_domain") and not (routes and routes.domain):
            raise HTTPException(409, "Choisis d'abord un domaine dans Traefik (panneau Adresses)")
        if body.traefik:
            web = next((p for p in app["ports"] if p.get("web")), None)
            if not (routes and routes.enabled and routes.domain):
                raise HTTPException(409, "Choisis d'abord un domaine dans Traefik")
            if not web:
                raise HTTPException(400, "Cette app n'a pas d'interface web à mettre derrière Traefik")
            routes.add(f"{sid}:{ports[int(web['container'])]}", slug(sid))

        async def done(app_id, outcome, detail):
            if outcome != "ok" and routes:
                routes.drop_name(app_id)
            await audit.record(who, "app-install", app_id, outcome, detail)
            await refresh()

        store.start_install(app, ports, body.folder or sid, done, routes.domain if routes else "", body.sso)
        return {"started": True}

    @r.post("/check-updates", status_code=202)
    async def check_updates(request: Request):
        who = actor_of(request)
        if read_only or not store.enabled:
            raise HTTPException(403, "Mode lecture seule" if read_only else "Centre d'apps désactivé")

        async def done(outcome, detail):
            await audit.record(who, "app-check-updates", "store", outcome, detail)
            await refresh()

        store.start_check(done)
        return {"started": True}

    @r.post("/{sid}/update", status_code=202)
    async def update(sid: str, request: Request, body: ConfirmBody | None = None):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-update", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            app, inst, ports, folder = await store.check_update(sid)
        except StoreError as e:
            await audit.record(who, "app-update", sid, "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")

        async def done(app_id, outcome, detail):
            await audit.record(who, "app-update", app_id, outcome, detail)
            await refresh()

        store.start_update(app, inst, ports, folder, done, routes.domain if routes else "")
        return {"started": True}

    @r.post("/{sid}/sso", status_code=202)
    async def connect_sso(sid: str, request: Request, body: ConfirmBody | None = None):
        """Raccorde une app déjà installée à Authentik : recréée à l'identique (mêmes ports et données) avec ses variables de connexion unique."""
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-sso", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            app, inst, ports, folder = await store.check_update(sid)
            if not app.get("sso") or sid == "authentik":
                raise StoreError(400, "Cette app ne sait pas se connecter à Authentik")
            if not await store.authentik():
                raise StoreError(409, "Authentik n'est pas installé (ou son jeton d'API est introuvable)")
        except StoreError as e:
            await audit.record(who, "app-sso", sid, "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")

        async def done(app_id, outcome, detail):
            await audit.record(who, "app-sso", app_id, outcome, detail)
            await refresh()

        store.start_update(app, inst, ports, folder, done, routes.domain if routes else "", True)
        return {"started": True}

    @r.get("/{sid}/config")
    async def config(sid: str):
        try:
            mine, _ = await store.installed()
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        if sid not in mine or sid not in store.catalog:
            raise HTTPException(404, "App non installée")
        inst = mine[sid]
        return {"ports": inst["map"], "env": inst["env"], "defaults": store.catalog[sid].get("env", {})}

    @r.put("/{sid}/config", status_code=202)
    async def edit(sid: str, body: EditBody, request: Request):
        """Modifie une app installée (ports, variables) : recréée avec les mêmes données ; ancienne configuration rétablie si ça échoue."""
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-edit", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        try:
            app, inst, ports, old_ports, folder, env = await store.check_edit(sid, body.ports, body.env)
        except StoreError as e:
            await audit.record(who, "app-edit", sid, "refused", e.detail[:200])
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        web = next((int(p["container"]) for p in app["ports"] if p.get("web")), None)

        async def done(app_id, outcome, detail):
            # l'adresse Traefik suit le nouveau port web (la clé d'une route est « conteneur:port »)
            host = routes.routes().get(f"{app_id}:{old_ports.get(web)}") if routes and web else None
            if outcome == "ok" and host and ports[web] != old_ports.get(web):
                routes.drop_name(app_id)
                routes.add(f"{app_id}:{ports[web]}", host)
            changed = [f"{old_ports.get(c)}→{h}" for c, h in ports.items() if old_ports.get(c) != h]
            await audit.record(who, "app-edit", app_id, outcome, "; ".join(filter(None, [
                f"ports {', '.join(changed)}" if changed else "", f"variables {', '.join(sorted(env)) or 'aucune'}", detail]))[:300])
            await refresh()

        store.start_update(app, inst, ports, folder, done, routes.domain if routes else "", True, env, pull=False,
                           old=(old_ports, inst.get("env", {})))
        return {"started": True}

    @r.post("/{sid}/uninstall")
    async def uninstall(sid: str, request: Request, body: ConfirmBody | None = None):
        who = actor_of(request)
        if read_only:
            await audit.record(who, "app-uninstall", sid, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            cid = await store.uninstall(sid)
        except StoreError as e:
            raise HTTPException(e.status, e.detail)
        except DockerUnavailable as e:
            await audit.record(who, "app-uninstall", sid, "failed", str(e)[:200])
            raise HTTPException(502, "Docker a refusé ou n'a pas répondu")
        if routes:
            routes.drop_name(sid)
        await audit.record(who, "app-uninstall", sid, "ok", f"conteneur {cid} supprimé, données conservées")
        await refresh()
        return {"removed": True}

    return r
