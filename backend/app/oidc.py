"""Se connecter à Atoll avec Authentik (OpenID Connect, flux « code » + PKCE).

Atoll crée lui-même le fournisseur et l'application « Atoll » dans Authentik (`/connect`, même mécanisme que pour les apps du catalogue),
puis garde l'identifiant, le secret et l'émetteur en base. À la connexion, Authentik renvoie le visiteur avec un code ; Atoll l'échange
côté serveur contre les informations du compte (endpoint `userinfo`, appelé directement : pas de jeton à valider à la main).

Droits : seuls les membres du groupe Authentik choisi (par défaut « authentik Admins ») deviennent administrateurs d'Atoll ; tout autre
compte est refusé. Les comptes Authentik ont un nom « sso:<nom> » : un compte local ne peut pas être imité. Il faut qu'un
administrateur local existe déjà (sinon la connexion d'Atoll est désactivée).
"""
import base64
import hashlib
import html
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from .auth import COOKIE, SESSION_TTL, client_key
from .sso import SsoError

CALLBACK = "/api/auth/oidc/callback"
STATE_COOKIE = "hl_oidc"
STATE_TTL = 600
DEFAULT_GROUP = "authentik Admins"


def public_base(request: Request) -> str:
    """Adresse par laquelle le visiteur joint Atoll (derrière `tailscale serve`, l'en-tête X-Forwarded-Host)."""
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class ConnectBody(BaseModel):
    group: str = DEFAULT_GROUP
    confirm: bool = False


def page(title: str, text: str, go: str = "/") -> HTMLResponse:
    """Page minimale (le chemin « / » est rechargé par la page elle-même : un cookie SameSite=Strict n'est pas envoyé après une redirection venue d'Authentik)."""
    ok = go == "/"
    body = (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
            f"<body style='font:16px system-ui;max-width:30em;margin:15vh auto;padding:0 1em'>"
            f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><p><a href='/'>Retour à Atoll</a></p>"
            + ("<script>location.replace('/')</script>" if ok else "") + "</body>")
    return HTMLResponse(body, status_code=200 if ok else 403)


def make_router(auth, audit, provision, guard, read_only: bool = False, http: httpx.AsyncClient | None = None) -> APIRouter:
    """`provision(group_base_host)` : async, crée fournisseur + application dans Authentik, renvoie {sso_issuer, sso_client_id, sso_client_secret} ;
    `guard(request)` : nom de l'administrateur, sinon 403."""
    r = APIRouter(prefix="/api/auth/oidc")
    pending: dict[str, dict] = {}  # état → {verifier, at}
    client = http or httpx.AsyncClient(timeout=15)

    async def discover(issuer: str) -> dict:
        try:
            resp = await client.get(issuer.rstrip("/") + "/.well-known/openid-configuration")
            resp.raise_for_status()
            return resp.json()
        except (httpx.HTTPError, ValueError) as e:
            raise HTTPException(502, f"Authentik ne répond pas ({type(e).__name__})") from e

    @r.get("")
    def status(request: Request):
        guard(request)
        cfg = auth.oidc_load()
        return {"configured": bool(cfg), "group": cfg.get("group", DEFAULT_GROUP), "issuer": cfg.get("issuer", ""), "base": cfg.get("base", ""),
                "default_group": DEFAULT_GROUP}

    @r.post("/connect")
    async def connect(body: ConnectBody, request: Request):
        who = guard(request)
        if read_only:
            await audit.record(who, "oidc-connect", "Authentik", "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if not body.confirm:
            raise HTTPException(409, "confirmation_required")
        group = body.group.strip()
        if not 1 <= len(group) <= 80:
            raise HTTPException(400, "Nom du groupe Authentik invalide")
        base = public_base(request)
        try:
            vals = await provision(base.split("://", 1)[1].split(":")[0])
        except SsoError as e:
            await audit.record(who, "oidc-connect", "Authentik", "failed", str(e)[:200])
            raise HTTPException(502, str(e)) from e
        if not vals:
            raise HTTPException(409, "Authentik n'est pas installé (ou son jeton d'API est introuvable)")
        auth.oidc_save({"issuer": vals["sso_issuer"], "client_id": vals["sso_client_id"], "client_secret": vals["sso_client_secret"], "group": group, "base": base})
        await audit.record(who, "oidc-connect", "Authentik", "ok", f"groupe « {group} »")
        return {"ok": True, "group": group}

    @r.delete("")
    async def disconnect(request: Request):
        who = guard(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        auth.oidc_save({})
        await audit.record(who, "oidc-disconnect", "Authentik", "ok")
        return {"ok": True}

    @r.get("/login")
    async def login(request: Request):
        cfg = auth.oidc_load()
        if not (cfg and auth.enabled):
            raise HTTPException(404, "Connexion Authentik non configurée")
        if public_base(request) != cfg["base"]:  # le cookie d'état doit être posé sur l'adresse où Authentik reviendra
            return RedirectResponse(cfg["base"] + "/api/auth/oidc/login")
        meta = await discover(cfg["issuer"])
        now = time.time()
        for k in [k for k, v in pending.items() if now - v["at"] > STATE_TTL]:
            pending.pop(k, None)
        state = secrets.token_urlsafe(24)
        verifier, challenge = pkce()
        pending[state] = {"verifier": verifier, "at": now}
        url = meta["authorization_endpoint"] + "?" + urlencode({
            "response_type": "code", "client_id": cfg["client_id"], "redirect_uri": cfg["base"] + CALLBACK, "scope": "openid profile email",
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
        resp = RedirectResponse(url)
        resp.set_cookie(STATE_COOKIE, state, max_age=STATE_TTL, httponly=True, samesite="lax", secure=cfg["base"].startswith("https"), path="/api/auth/oidc")
        return resp

    @r.get(CALLBACK.removeprefix("/api/auth/oidc"))
    async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
        cfg, key = auth.oidc_load(), client_key(request)
        if not (cfg and auth.enabled):
            raise HTTPException(404, "Connexion Authentik non configurée")
        entry = pending.pop(state, None)
        if error or not code or not entry or time.time() - entry["at"] > STATE_TTL or request.cookies.get(STATE_COOKIE) != state:
            await audit.record(key, "oidc-login", "Authentik", "refused", error or "état invalide ou expiré")
            return page("Connexion refusée", "La connexion avec Authentik a échoué ou a expiré. Recommence.", "/err")
        if auth.locked(key):
            return page("Trop d'essais", "Réessaie dans quelques minutes.", "/err")
        meta = await discover(cfg["issuer"])
        try:
            tok = await client.post(meta["token_endpoint"], data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": cfg["base"] + CALLBACK, "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"], "code_verifier": entry["verifier"]})
            tok.raise_for_status()
            info = await client.get(meta["userinfo_endpoint"], headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
            info.raise_for_status()
            claims = info.json()
        except (httpx.HTTPError, ValueError, KeyError):
            auth._fails.setdefault(key, []).append(time.time())
            await audit.record(key, "oidc-login", "Authentik", "failed", "échange du code refusé")
            return page("Connexion refusée", "Authentik a refusé l'échange du code.", "/err")
        name = str(claims.get("preferred_username") or claims.get("email") or claims.get("sub") or "")[:60]
        groups = claims.get("groups") or []
        if not name or cfg.get("group", DEFAULT_GROUP) not in (groups if isinstance(groups, list) else []):
            await audit.record(name or key, "oidc-login", "Authentik", "refused", f"pas dans le groupe « {cfg.get('group')} »")
            return page("Accès refusé", f"Ton compte Authentik n'est pas dans le groupe « {cfg.get('group')} », réservé aux administrateurs d'Atoll.", "/err")
        token = auth.oidc_login(name, key, request.headers.get("user-agent", ""))
        await audit.record(f"sso:{name}", "login", "Authentik", "ok")
        resp = page("Connecté", f"Bienvenue {name}. Redirection…")
        resp.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict", secure=cfg["base"].startswith("https"), path="/")
        resp.delete_cookie(STATE_COOKIE, path="/api/auth/oidc")
        return resp

    return r
