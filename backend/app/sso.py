"""Connexion unique avec Authentik : Atoll crée tout seul le fournisseur OAuth2 et l'application dans Authentik pour chaque app du
catalogue qui sait parler OpenID Connect (clé « sso » du catalogue), puis donne à l'app son identifiant, son secret et l'adresse de
l'émetteur sous forme de variables d'environnement. Rien à régler à la main.

Atoll a besoin du jeton d'API d'Authentik : c'est AUTHENTIK_BOOTSTRAP_TOKEN, que le catalogue pose à l'installation (ou que tu as
posé toi-même si tu as installé Authentik à la main) ; Atoll le relit dans l'environnement du conteneur Authentik.
"""
import re
import secrets

import httpx

BOOTSTRAP = "AUTHENTIK_BOOTSTRAP_TOKEN"
AUTHORIZE_FLOW = "default-provider-authorization-implicit-consent"
INVALIDATE_FLOW = "default-provider-invalidation-flow"
SCOPES = "goauthentik.io/providers/oauth2/scope-"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
CALLBACK_RE = re.compile(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/-]*$")


class SsoError(Exception):
    pass


def redirect_regex(callback: str, bind_ip: str, domain: str = "", extra: str = "") -> str:
    """Adresses de retour acceptées : l'IP Tailscale du serveur ou un nom de ton domaine, avec ou sans port, et ce chemin seulement."""
    hosts = [re.escape(bind_ip)] + ([r"[a-z0-9-]+\." + re.escape(domain)] if domain else []) + ([re.escape(extra)] if extra else [])
    return rf"^https?://({'|'.join(hosts)})(:[0-9]+)?{re.escape(callback)}$"


def fill_sso(env: dict, values: dict) -> dict:
    """Remplace {sso_issuer}, {sso_client_id} et {sso_client_secret} dans les variables de l'app."""
    return {k: re.sub(r"\{(sso_[a-z_]+)\}", lambda m: values[m.group(1)], v) for k, v in env.items()}


def check_sso(app_id: str, sso: dict) -> None:
    assert isinstance(sso, dict) and CALLBACK_RE.match(sso.get("callback", "")), f"{app_id} : sso.callback"
    assert sso.get("env") and all(re.match(r"^[A-Z_][A-Z0-9_]*$", k) and isinstance(v, str) for k, v in sso["env"].items()), f"{app_id} : sso.env"
    assert all(m in ("sso_issuer", "sso_client_id", "sso_client_secret") for v in sso["env"].values() for m in re.findall(r"\{(sso_[a-z_]+)\}", v)), f"{app_id} : sso variable"


class Authentik:
    """Petit client de l'API d'Authentik (v3) : un fournisseur OAuth2 et une application par app d'Atoll."""

    def __init__(self, base: str, token: str, client: httpx.AsyncClient | None = None):
        self.base = base.rstrip("/")
        self.http = client or httpx.AsyncClient(timeout=15)
        self.h = {"Authorization": f"Bearer {token}"}

    async def _call(self, method: str, path: str, **kw):
        try:
            r = await self.http.request(method, f"{self.base}/api/v3{path}", headers=self.h, **kw)
        except httpx.HTTPError as e:
            raise SsoError(f"Authentik ne répond pas ({type(e).__name__})")
        if r.status_code in (401, 403):
            raise SsoError("Authentik refuse le jeton d'API (AUTHENTIK_BOOTSTRAP_TOKEN)")
        if r.status_code >= 400:
            raise SsoError(f"Authentik a refusé la requête ({r.status_code}) : {r.text[:160]}")
        return r.json() if r.content else {}

    async def _first(self, path: str, what: str) -> dict:
        res = (await self._call("GET", path)).get("results") or []
        if not res:
            raise SsoError(f"Authentik : {what} introuvable (Authentik est-il terminé de démarrer ?)")
        return res[0]

    async def provision(self, app_id: str, name: str, callback: str, bind_ip: str, domain: str, launch_url: str = "", extra_host: str = "") -> dict:
        """Crée (ou met à jour) fournisseur + application, et renvoie {sso_issuer, sso_client_id, sso_client_secret}. Le secret change à
        chaque appel : on recrée toujours le conteneur de l'app juste après."""
        if not SLUG_RE.match(app_id):
            raise SsoError("identifiant d'app invalide")
        authorize = (await self._first(f"/flows/instances/?slug={AUTHORIZE_FLOW}", "flux d'autorisation"))["pk"]
        invalidate = (await self._first(f"/flows/instances/?slug={INVALIDATE_FLOW}", "flux de déconnexion"))["pk"]
        scopes = [m["pk"] for m in (await self._call("GET", f"/propertymappings/provider/scope/?managed__startswith={SCOPES}")).get("results", [])]
        keys = (await self._call("GET", "/crypto/certificatekeypairs/?has_key=true&ordering=name")).get("results") or []
        client_id, client_secret = f"atoll-{app_id}", secrets.token_urlsafe(48)
        body = {"name": f"Atoll : {name}", "authorization_flow": authorize, "invalidation_flow": invalidate, "client_type": "confidential",
                "client_id": client_id, "client_secret": client_secret, "property_mappings": scopes,
                "redirect_uris": [{"matching_mode": "regex", "url": redirect_regex(callback, bind_ip, domain, extra_host)}],
                **({"signing_key": keys[0]["pk"]} if keys else {})}
        found = (await self._call("GET", "/providers/oauth2/", params={"name": body["name"]})).get("results") or []
        found = [p for p in found if p["name"] == body["name"]]
        if found:
            pk = found[0]["pk"]
            await self._call("PATCH", f"/providers/oauth2/{pk}/", json=body)
        else:
            pk = (await self._call("POST", "/providers/oauth2/", json=body))["pk"]
        apps = (await self._call("GET", f"/core/applications/?slug={app_id}")).get("results") or []
        app = {"name": name, "slug": app_id, "provider": pk, **({"meta_launch_url": launch_url} if launch_url else {})}
        if apps:
            await self._call("PATCH", f"/core/applications/{app_id}/", json=app)
        else:
            await self._call("POST", "/core/applications/", json=app)
        return {"sso_issuer": f"{self.base}/application/o/{app_id}/", "sso_client_id": client_id, "sso_client_secret": client_secret}
