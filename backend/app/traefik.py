"""Adresses Traefik : donner un nom (jellyfin.maison.fr) aux services qui publient déjà un port.

Atoll ne touche à aucun conteneur : il écrit un fichier de configuration dynamique (fournisseur « file » de Traefik)
qui renvoie chaque nom vers `STORE_BIND_IP:port`. Ça marche aussi bien pour les apps du centre d'apps que pour des
services installés à la main, tant qu'ils publient un port TCP sur l'IP Tailscale ou sur toutes les interfaces.

Le fichier est du JSON (valide en YAML), produit par `json.dumps` : un nom ou un domaine ne peut jamais y injecter
de configuration, et ils sont de toute façon validés par expression régulière avant d'être enregistrés.
"""
import asyncio
import datetime as dt
import json
import os
import re
import sqlite3
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from .docker_client import DockerClient, DockerUnavailable
from .store import LABEL, slug
from .tailnet import dns_lookup

LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$")
DOMAIN_RE = re.compile(r"^(?=.{4,100}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,60}:\d{1,5}$")
SKIP = ("docker-socket-proxy", "frame-proxy")  # briques d'Atoll : jamais proposées


CERT_DIR = "/etc/traefik/dynamic"  # où Traefik voit les fichiers écrits par Atoll (volume atoll-traefik-dynamic)
CERT_DAYS, RENEW_DAYS = 800, 30    # au-delà de ~825 jours, Apple refuse le certificat


def _pem_key(k) -> str:
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()


def make_ca(domain: str) -> tuple[str, str]:
    """Autorité locale « Atoll » limitée à `domain` et ses sous-domaines (name constraints) : même installée sur un appareil,
    elle ne peut pas servir à usurper un autre site. Renvoie (clé PEM, certificat PEM)."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Atoll local CA ({domain})")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .add_extension(x509.NameConstraints([x509.DNSName(domain)], None), critical=True)
            .sign(key, hashes.SHA256()))
    return _pem_key(key), cert.public_bytes(serialization.Encoding.PEM).decode()


def make_leaf(domain: str, ca_key_pem: str, ca_cert_pem: str) -> tuple[str, str]:
    """Certificat de *.domain et domain signé par l'autorité locale. Renvoie (clé PEM, certificat PEM)."""
    ca_key = serialization.load_pem_private_key(ca_key_pem.encode(), None)
    ca = x509.load_pem_x509_certificate(ca_cert_pem.encode())
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"*.{domain}")])).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=CERT_DAYS))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain), x509.DNSName(f"*.{domain}")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return _pem_key(key), cert.public_bytes(serialization.Encoding.PEM).decode()


def leaf_ok(path: Path, domain: str) -> bool:
    """Le certificat écrit existe, couvre bien ce domaine et ne expire pas dans moins de RENEW_DAYS jours."""
    try:
        cert = x509.load_pem_x509_certificate(path.read_bytes())
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except (OSError, ValueError, x509.ExtensionNotFound):
        return False
    return f"*.{domain}" in names and cert.not_valid_after_utc > dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=RENEW_DAYS)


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

    def _meta(self, key: str) -> str:
        row = self._db.execute("SELECT value FROM traefik_meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def _set_meta(self, key: str, value: str) -> None:
        self._db.execute("INSERT INTO traefik_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
        self._db.commit()

    @property
    def https(self) -> bool:
        return self._meta("https") == "1"

    def set_https(self, on: bool) -> None:
        self._set_meta("https", "1" if on else "0")
        self.render()

    def ca_pem(self) -> str:
        """Certificat (public) de l'autorité locale, à installer sur les appareils ; vide tant qu'elle n'existe pas."""
        return self._meta("ca_cert") if self._meta("ca_domain") == self.domain else ""

    def cert_expires(self) -> str:
        try:
            return x509.load_pem_x509_certificate((Path(self.out).parent / "atoll-cert.pem").read_bytes()).not_valid_after_utc.date().isoformat()
        except (OSError, ValueError):
            return ""

    def ensure_cert(self) -> bool:
        """Écrit le certificat de Traefik si besoin (autorité refaite quand le domaine change : à réinstaller sur les appareils).
        La clé de l'autorité reste dans la base d'Atoll ; Traefik ne voit que le certificat du site."""
        domain = self.domain
        if not (self.enabled and domain):
            return False
        if self._meta("ca_domain") != domain or not self._meta("ca_key"):
            key, cert = make_ca(domain)
            self._set_meta("ca_key", key); self._set_meta("ca_cert", cert); self._set_meta("ca_domain", domain)
            (Path(self.out).parent / "atoll-cert.pem").unlink(missing_ok=True)
        folder = Path(self.out).parent
        if not leaf_ok(folder / "atoll-cert.pem", domain):
            key, cert = make_leaf(domain, self._meta("ca_key"), self._meta("ca_cert"))
            for name, text in (("atoll-key.pem", key), ("atoll-cert.pem", cert)):
                tmp = folder / f".{name}.tmp"
                tmp.write_text(text, encoding="ascii", newline="\n")
                os.chmod(tmp, 0o644)  # shortcut : Traefik doit pouvoir lire la clé du site (jamais celle de l'autorité) ; durcir si Traefik passe non-root
                os.replace(tmp, folder / name)
        return True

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
        tls = self.https and self.ensure_cert()
        for key, host in self.routes().items():
            port = key.rsplit(":", 1)[1]
            routers[host] = {"rule": f"Host(`{host}.{domain}`)", "service": host, "entryPoints": ["web", "websecure"] if tls else ["web"],
                             **({"tls": {}} if tls else {})}
            services[host] = {"loadBalancer": {"servers": [{"url": f"http://{self.bind_ip}:{port}"}]}}
        if not routers:
            return {}
        out = {"http": {"routers": routers, "services": services}}
        if tls:
            out["tls"] = {"certificates": [{"certFile": f"{CERT_DIR}/atoll-cert.pem", "keyFile": f"{CERT_DIR}/atoll-key.pem"}]}
        return out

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


async def traefik_port(docker: DockerClient, private: int = 80) -> int | None:
    """Port de l'hôte où Traefik écoute en HTTP (son port 80) ou en HTTPS (443), s'il est installé."""
    for c in await docker.list_containers():
        if (c.get("Labels") or {}).get(LABEL) == "traefik":
            return next((p["PublicPort"] for p in c.get("Ports") or [] if p.get("PrivatePort") == private and p.get("PublicPort")), None)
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


class HttpsBody(BaseModel):
    on: bool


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
                "domain": routes.domain, "services": services,
                "https": {"on": routes.https, "expires": routes.cert_expires() if routes.https else "", "ca": bool(routes.ca_pem())}}

    @r.get("/check")
    async def check():
        """Vérifie chaque maillon (domaine, Traefik, DNS, adresses) ; le réglage côté Tailscale ne se voit pas d'ici."""
        try:
            found, installed = await candidates(docker, routes.bind_ip)
            port = await traefik_port(docker)
            tls_port = await traefik_port(docker, 443) if routes.https else None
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
                url = f"https://{host}.{domain}:{tls_port}/" if routes.https and tls_port else f"http://{host}.{domain}:{port}/"
                addresses.append({"name": found[key]["name"], "host": f"{host}.{domain}", "url": url,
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

    @r.put("/https")
    async def https(body: HttpsBody, request: Request):
        """HTTPS sur les adresses : Atoll fait une autorité locale limitée au domaine et signe un certificat pour Traefik."""
        who = actor_of(request)
        if read_only or not routes.enabled:
            raise HTTPException(403, "Mode lecture seule" if read_only else "Adresses Traefik désactivées (voir l'installation)")
        if body.on and not routes.domain:
            raise HTTPException(409, "Choisis d'abord un domaine")
        routes.set_https(body.on)
        await audit.record(who, "traefik-https", routes.domain or "(aucun)", "ok", "activé" if body.on else "désactivé")
        return {"on": routes.https, "expires": routes.cert_expires() if routes.https else "", "ca": bool(routes.ca_pem())}

    @r.get("/ca.pem")
    async def ca():
        pem = routes.ca_pem()
        if not pem:
            raise HTTPException(404, "Aucune autorité : active d'abord HTTPS")
        return Response(pem, media_type="application/x-pem-file", headers={"Content-Disposition": 'attachment; filename="atoll-ca.pem"'})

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
