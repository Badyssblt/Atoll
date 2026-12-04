"""Centre d'apps : installe des apps choisies à l'avance (catalog.json), jamais une image libre.

Ce que l'utilisateur peut choisir est volontairement étroit : les ports publiés (dans 1024-65535, libres)
et le nom du dossier de données (sous STORE_DATA_ROOT). Tout le reste vient du modèle relu :
image, dossiers montés dans le conteneur, variables d'environnement. Jamais de mode privilégié,
de capacités en plus, de réseau de l'hôte ni de socket Docker.
"""
import asyncio
import json
import re
from pathlib import Path

from .docker_client import DockerClient, DockerUnavailable

LABEL = "homelab-ui.store"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
FOLDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
SUB_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9._-]+)?$")
PORT_MIN, PORT_MAX = 1024, 65535


def slug(name: str) -> str:
    """Nom utilisable comme début d'adresse (jellyfin → jellyfin) : minuscules, chiffres et tirets."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:38].strip("-") or "app"


class StoreError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def load_catalog(path: str | Path) -> dict[str, dict]:
    """Lit et vérifie le catalogue. Un modèle mal formé arrête le démarrage plutôt que d'être deviné."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for a in items:
        assert ID_RE.match(a["id"]) and a["id"] not in out, f"identifiant invalide : {a.get('id')}"
        assert IMAGE_RE.match(a["image"]), f"image invalide : {a['image']}"
        assert a["ports"], f"{a['id']} : aucun port"
        for p in a["ports"]:
            # Seul un port « imposé » (fixed) peut être sous 1024 (DNS, par exemple) : l'utilisateur ne le choisit jamais.
            assert 1 <= int(p["container"]) <= 65535 and (PORT_MIN if not p.get("fixed") else 1) <= int(p["default"]) <= PORT_MAX, a["id"]
        for v in a.get("volumes", []):
            # « sub » : dossier de données sous STORE_DATA_ROOT ; « volume » : volume Docker nommé, toujours en lecture seule
            assert v["container"].startswith("/") and ":" not in v["container"], a["id"]
            assert SUB_RE.match(v["sub"]) if "sub" in v else (SUB_RE.match(v.get("volume", "")) and v.get("ro") is True), a["id"]
        for p in a["ports"]:
            assert isinstance(p.get("udp", False), bool) and isinstance(p.get("fixed", False), bool), a["id"]
        assert all(isinstance(c, str) for c in a.get("cmd", [])), f"{a['id']} : cmd"
        assert isinstance(a.get("note", ""), str)
        assert isinstance(a.get("network", False), bool) and isinstance(a.get("needs_domain", False), bool), f"{a['id']} : network"
        for k in a.get("env", {}):
            assert re.match(r"^[A-Z_][A-Z0-9_]*$", k), f"{a['id']} : variable {k}"
        out[a["id"]] = a
    return out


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


def container_body(app: dict, ports: dict[int, int], folder: str, data_root: str, bind_ip: str, network: str = "",
                   domain: str = "") -> dict:
    root = data_root.rstrip("/")
    # {domain} et {bind_ip} dans « cmd » : remplacés à l'installation (le domaine est validé par traefik.py)
    cmd = [c.replace("{domain}", domain).replace("{bind_ip}", bind_ip) for c in app.get("cmd", [])]
    body = {
        "Image": app["image"],
        "Env": [f"{k}={v}" for k, v in app.get("env", {}).items()],
        "Labels": {LABEL: app["id"], "homelab.group": "Apps", "homelab.description": app["summary"][:120],
                   "homelab.icon": app.get("icon", "box")},
        **({"Cmd": cmd} if cmd else {}),
        "ExposedPorts": {f"{c}/{proto}": {} for c, _ in ports.items() for proto in protos(app, c)},
        "HostConfig": {
            "PortBindings": {f"{c}/{proto}": [{"HostIp": bind_ip, "HostPort": str(h)}] for c, h in ports.items() for proto in protos(app, c)},
            "Binds": [f"{v['volume']}:{v['container']}:ro" if "volume" in v else f"{root}/{folder}/{v['sub']}:{v['container']}"
                      for v in app.get("volumes", [])],
            "RestartPolicy": {"Name": "unless-stopped"},
            "SecurityOpt": ["no-new-privileges:true"],
            "Privileged": False,
        },
    }
    # Réseau réservé aux apps qui le demandent (« network »: true) : jamais celui d'Atoll ni du proxy Docker en écriture.
    if app.get("network") and network:
        body["HostConfig"]["NetworkMode"] = network
    return body


class AppStore:
    def __init__(self, docker: DockerClient, catalog: dict[str, dict], data_root: str, bind_ip: str,
                 frame_offset: int = 0, frames_file: str | None = None, network: str = ""):
        self.docker, self.catalog = docker, catalog
        self.data_root, self.bind_ip, self.network = data_root, bind_ip, network
        # Relais d'encadrement (frame_proxy.py) : il lit frames.json et écoute sur port web + frame_offset.
        self.frame_offset, self.frames_file, self._frames = frame_offset, frames_file, None
        self.jobs: dict[str, dict] = {}  # id → {state, step, error}
        self._tasks: set[asyncio.Task] = set()

    @property
    def enabled(self) -> bool:
        return bool(self.data_root and self.bind_ip)

    async def installed(self) -> tuple[dict[str, dict], set[int]]:
        containers = await self.docker.list_containers()
        mine = {}
        for c in containers:
            sid = (c.get("Labels") or {}).get(LABEL)
            if sid:
                mine[sid] = {"container": c["Id"][:12], "name": c["Names"][0].lstrip("/"), "state": c.get("State"),
                             "ports": sorted({p["PublicPort"] for p in c.get("Ports") or [] if p.get("PublicPort")}),
                             "map": {str(p["PrivatePort"]): p["PublicPort"] for p in c.get("Ports") or [] if p.get("PublicPort") and p.get("PrivatePort")}}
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
                "icon": a.get("icon", "box"), "tint": a.get("tint", "#5d656d"), "image": a["image"], "note": a.get("note", ""),
                "ports": ports, "volumes": a.get("volumes", []), "installed": inst,
                "web_port": web_port, "frame_port": frame,
                "job": self.jobs.get(a["id"]),
            })
        webs = sorted(o["web_port"] for o in out if o["frame_port"])
        if self.frames_file and webs != self._frames:
            Path(self.frames_file).write_text(json.dumps(webs), encoding="utf-8")
            self._frames = webs
        return out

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

    def start_install(self, app: dict, ports: dict[int, int], folder: str, on_done, domain: str = "") -> None:
        sid = app["id"]
        self.jobs[sid] = {"state": "installing", "step": "Téléchargement de l'image", "error": None}

        async def run():
            job = self.jobs[sid]
            try:
                async for status in self.docker.pull(app["image"]):
                    if status:
                        job["step"] = f"Téléchargement : {status}"[:90]
                job["step"] = "Création du conteneur"
                cid = await self.docker.create(sid, container_body(app, ports, folder, self.data_root, self.bind_ip, self.network, domain))
                job["step"] = "Démarrage"
                await self.docker.act(cid, "start")
                self.jobs.pop(sid, None)
                await on_done(sid, "ok", f"ports {', '.join(map(str, ports.values()))}, dossier {folder}")
            except (DockerUnavailable, KeyError) as e:
                self.jobs[sid] = {"state": "error", "step": None, "error": str(e)[:300] or "Docker a refusé"}
                await on_done(sid, "failed", str(e)[:200])

        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def uninstall(self, sid: str) -> str:
        if sid not in self.catalog:
            raise StoreError(404, "App absente du catalogue")
        mine, _ = await self.installed()
        inst = mine.get(sid)
        if not inst:  # on ne supprime jamais un conteneur qui n'a pas été installé par le centre d'apps
            raise StoreError(404, "App non installée")
        if inst["state"] == "running":
            await self.docker.act(inst["container"], "stop")
        await self.docker.remove(inst["container"])
        self.jobs.pop(sid, None)
        return inst["container"]


# ---------- routes ----------

from fastapi import APIRouter, HTTPException, Request  # noqa: E402
from pydantic import BaseModel  # noqa: E402


class InstallBody(BaseModel):
    ports: dict[str, int] = {}
    folder: str = ""
    traefik: bool = False  # donner aussi une adresse à l'app derrière Traefik (domaine choisi dans Traefik)


class ConfirmBody(BaseModel):
    confirm: bool = False


def make_router(store: AppStore, audit, actor_of, read_only: bool, refresh, routes=None) -> APIRouter:
    r = APIRouter(prefix="/api/store")

    @r.get("")
    async def catalog():
        try:
            apps = await store.view()
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        return {"enabled": store.enabled and not read_only, "read_only": read_only, "data_root": store.data_root, "apps": apps}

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

        store.start_install(app, ports, body.folder or sid, done, routes.domain if routes else "")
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
