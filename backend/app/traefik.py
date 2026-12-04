"""Adresses Traefik : donner un nom (jellyfin.maison.fr) aux services qui publient déjà un port.

Atoll ne touche à aucun conteneur : il écrit un fichier de configuration dynamique (fournisseur « file » de Traefik)
qui renvoie chaque nom vers `STORE_BIND_IP:port`. Ça marche aussi bien pour les apps du centre d'apps que pour des
services installés à la main, tant qu'ils publient un port TCP sur l'IP Tailscale ou sur toutes les interfaces.

Le fichier est du JSON (valide en YAML), produit par `json.dumps` : un nom ou un domaine ne peut jamais y injecter
de configuration, et ils sont de toute façon validés par expression régulière avant d'être enregistrés.
"""
import asyncio
import json
import os
import re
import sqlite3
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .docker_client import DockerClient, DockerUnavailable
from .store import LABEL, slug
from .tailnet import dns_lookup

LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$")
DOMAIN_RE = re.compile(r"^(?=.{4,100}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}:\d{1,5}$")
SKIP = ("docker-socket-proxy", "frame-proxy")  # briques d'Atoll : jamais proposées


class Routes:
    """Domaine et noms choisis, gardés dans la base d'Atoll ; le fichier de Traefik en est la traduction."""

    def __init__(self, db_path: str, out_file: str, bind_ip: str):
        self.out, self.bind_ip = out_file, bind_ip
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS traefik_routes (key TEXT PRIMARY KEY, host TEXT NOT NULL UNIQUE)")
        self._db.execute("CREATE TABLE IF NOT EXISTS traefik_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self._db.commit()

    @property
    def enabled(self) -> bool:
        return bool(self.out and self.bind_ip)

    @property
    def domain(self) -> str:
        row = self._db.execute("SELECT value FROM traefik_meta WHERE key = 'domain'").fetchone()
        return row[0] if row else ""

    def set_domain(self, domain: str) -> None:
        self._db.execute("INSERT INTO traefik_meta (key, value) VALUES ('domain', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (domain,))
        self._db.commit()
        self.render()

    def routes(self) -> dict[str, str]:
        return dict(self._db.execute("SELECT key, host FROM traefik_routes ORDER BY host").fetchall())

    def replace(self, mapping: dict[str, str]) -> None:
        with self._db:
            self._db.execute("DELETE FROM traefik_routes")
            self._db.executemany("INSERT INTO traefik_routes (key, host) VALUES (?, ?)", mapping.items())
        self.render()

    def add(self, key: str, host: str) -> str:
        """Ajoute une adresse ; si le nom est pris, ajoute le port pour le rendre unique. Renvoie le nom retenu."""
        taken = set(self.routes().values())
        port = key.rsplit(":", 1)[1]
        for cand in (host, f"{host[:33]}-{port}"):
            if cand not in taken:
                with self._db:
                    self._db.execute("INSERT OR REPLACE INTO traefik_routes (key, host) VALUES (?, ?)", (key, cand))
                self.render()
                return cand
        raise HTTPException(409, "Ce nom est déjà pris")

    def drop_name(self, name: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM traefik_routes WHERE key LIKE ? ESCAPE '\\'", (name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + ":%",))
        self.render()

    def config(self) -> dict:
        domain = self.domain
        if not domain:
            return {}
        routers, services = {}, {}
        for key, host in self.routes().items():
            port = key.rsplit(":", 1)[1]
            routers[host] = {"rule": f"Host(`{host}.{domain}`)", "service": host, "entryPoints": ["web"]}
            services[host] = {"loadBalancer": {"servers": [{"url": f"http://{self.bind_ip}:{port}"}]}}
        return {"http": {"routers": routers, "services": services}} if routers else {}

    def render(self) -> None:
        if not self.enabled:
            return
        path = Path(self.out)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.config(), indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)  # remplacement atomique : Traefik ne lit jamais un fichier à moitié écrit


async def candidates(docker: DockerClient, bind_ip: str) -> tuple[dict[str, dict], bool]:
    """Ports TCP joignables par Traefik, par « conteneur:port », et présence de Traefik (centre d'apps)."""
    found: dict[str, dict] = {}
    traefik = False
    for c in await docker.list_containers():
        labels = c.get("Labels") or {}
        name = c["Names"][0].lstrip("/")
        if labels.get(LABEL) == "traefik":
            traefik = True
            continue
        if name.startswith(SKIP):
            continue
        for p in c.get("Ports") or []:
            port = p.get("PublicPort")
            if not port or p.get("Type", "tcp") != "tcp" or p.get("IP", "") not in ("", "0.0.0.0", "::", bind_ip):
                continue
            found[f"{name}:{port}"] = {"name": name, "port": port, "store": LABEL in labels}
    return found, traefik


async def traefik_port(docker: DockerClient) -> int | None:
    """Port de l'hôte où Traefik écoute en HTTP (celui de son port 80), s'il est installé."""
    for c in await docker.list_containers():
        if (c.get("Labels") or {}).get(LABEL) == "traefik":
            return next((p["PublicPort"] for p in c.get("Ports") or [] if p.get("PrivatePort") == 80 and p.get("PublicPort")), None)
    return None


async def probe(ip: str, port: int, host: str) -> int | None:
    """Code HTTP que Traefik renvoie pour ce nom (None : il ne répond pas). Seule la cible est fixe : l'IP vient de la configuration."""
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            return (await c.get(f"http://{ip}:{port}/", headers={"Host": host})).status_code
    except httpx.HTTPError:
        return None


PRIVATE_TLDS = {"lan", "home", "internal", "local", "test", "arpa", "localhost"}


def default_host(info: dict, siblings: int) -> str:
    return slug(info["name"]) if siblings == 1 else f"{slug(info['name'])}-{info['port']}"


class DomainBody(BaseModel):
    domain: str = ""


class RouteItem(BaseModel):
    key: str
    host: str


class RoutesBody(BaseModel):
    routes: list[RouteItem] = []


def make_router(routes: Routes, docker: DockerClient, audit, actor_of, read_only: bool) -> APIRouter:
    r = APIRouter(prefix="/api/traefik")

    @r.get("")
    async def view():
        try:
            found, installed = await candidates(docker, routes.bind_ip)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        chosen = routes.routes()
        per_name: dict[str, int] = {}
        for info in found.values():
            per_name[info["name"]] = per_name.get(info["name"], 0) + 1
        services = [{"key": k, **info, "on": k in chosen, "host": chosen.get(k) or default_host(info, per_name[info["name"]])}
                    for k, info in sorted(found.items())]
        return {"enabled": routes.enabled and not read_only, "read_only": read_only, "installed": installed,
                "domain": routes.domain, "services": services}

    @r.get("/check")
    async def check():
        """Vérifie chaque maillon (domaine, Traefik, DNS, adresses) ; le réglage côté Tailscale ne se voit pas d'ici."""
        try:
            found, installed = await candidates(docker, routes.bind_ip)
            port = await traefik_port(docker)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        domain, ip = routes.domain, routes.bind_ip
        steps = []

        def step(id, ok, detail="", warning=""):
            steps.append({"id": id, "ok": ok, "detail": detail, "warning": warning})

        warn = "" if not domain or domain.rsplit(".", 1)[-1] in PRIVATE_TLDS else (
            f"« {domain} » existe peut-être sur Internet : ses vrais sites ne seraient plus joignables depuis tes appareils Tailscale. "
            "Préfère un domaine privé comme maison.lan ou home.arpa.")
        step("domain", bool(domain), "" if domain else "Choisis un domaine dans le champ ci-dessus.", warn)
        addresses = []
        if not domain or not ip:
            return {"domain": domain, "server_ip": ip, "port": port, "steps": steps, "addresses": addresses}
        if not installed or port is None:
            step("traefik", False, "Installe Traefik depuis le centre d'apps." if not installed else "Traefik n'expose pas son port HTTP.")
        else:
            code = await probe(ip, port, f"verif.{domain}")
            step("traefik", code is not None, "" if code is not None else f"Traefik ne répond pas sur {ip}:{port} : est-il démarré ?")
        try:
            answers = await asyncio.to_thread(dns_lookup, f"test.{domain}", ip)
            dns_ok, dns_detail = ip in answers, "" if ip in answers else "Le DNS répond, mais pas avec l'adresse du serveur : réinstalle l'app « DNS du tailnet » (le domaine a changé ?)."
        except (OSError, TimeoutError):
            dns_ok, dns_detail = False, "Le DNS ne répond pas : installe l'app « DNS du tailnet » et vérifie qu'elle est démarrée."
        step("dns", dns_ok, dns_detail)
        for key, host in routes.routes().items():
            if key in found and port is not None:
                code = await probe(ip, port, f"{host}.{domain}")
                addresses.append({"name": found[key]["name"], "host": f"{host}.{domain}", "url": f"http://{host}.{domain}:{port}/",
                                  "status": code, "ok": code is not None and code < 400})
        bad = [a["host"] for a in addresses if not a["ok"]]
        step("routes", not bad if addresses else None,
             ("Aucune adresse choisie : coche des services ci-dessous." if not addresses else f"Ne répond pas : {', '.join(bad)}") if not addresses or bad else "")
        step("tailscale", None, f"À faire une fois sur login.tailscale.com/admin/dns : Add nameserver › Custom › {ip}, cocher « Restrict to domain » "
                                f"et saisir {domain}. Test depuis ton appareil : nslookup test.{domain}")
        return {"domain": domain, "server_ip": ip, "port": port, "steps": steps, "addresses": addresses}

    @r.put("/domain")
    async def domain(body: DomainBody, request: Request):
        who = actor_of(request)
        if read_only or not routes.enabled:
            raise HTTPException(403, "Mode lecture seule" if read_only else "Adresses Traefik désactivées (voir l'installation)")
        value = body.domain.strip().lower()
        if value and not DOMAIN_RE.match(value):
            await audit.record(who, "traefik-domain", value[:60], "refused", "domaine invalide")
            raise HTTPException(400, "Domaine invalide (exemple : maison.fr)")
        routes.set_domain(value)
        await audit.record(who, "traefik-domain", value or "(aucun)", "ok")
        return {"domain": value}

    @r.put("/routes")
    async def put_routes(body: RoutesBody, request: Request):
        who = actor_of(request)
        if read_only or not routes.enabled:
            raise HTTPException(403, "Mode lecture seule" if read_only else "Adresses Traefik désactivées (voir l'installation)")
        if body.routes and not routes.domain:
            raise HTTPException(409, "Choisis d'abord un domaine")
        try:
            found, _ = await candidates(docker, routes.bind_ip)
        except DockerUnavailable:
            raise HTTPException(503, "Docker est injoignable")
        mapping: dict[str, str] = {}
        for item in body.routes:
            host = item.host.strip().lower()
            if not KEY_RE.match(item.key) or item.key not in found:
                raise HTTPException(400, f"Service inconnu ou sans port publié : {item.key[:70]}")
            if not LABEL_RE.match(host):
                raise HTTPException(400, f"Nom invalide « {host[:40]} » : lettres minuscules, chiffres et tirets")
            if host in mapping.values() or item.key in mapping:
                raise HTTPException(400, f"Nom en double : {host}")
            mapping[item.key] = host
        routes.replace(mapping)
        await audit.record(who, "traefik-routes", f"{len(mapping)} adresse(s)", "ok", ", ".join(sorted(mapping.values()))[:200])
        return {"routes": len(mapping)}

    return r
