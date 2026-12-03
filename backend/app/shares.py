"""Liens de partage : un lien public (joignable par Tailscale) vers un fichier ou un dossier.

Créer un lien expose du contenu : réservé à l'administrateur (ou à tout le monde seulement si la connexion est désactivée).
Un lien porte un jeton aléatoire, une expiration, un mot de passe facultatif (empreinte scrypt) et une limite de
téléchargements. Le chemin est résolu à chaque accès par la même portée que les Fichiers : secrets et zones protégées
restent invisibles, et un fichier supprimé rend le lien inutilisable. Un dossier est servi en .zip.

Pages publiques : GET /s/<jeton> (page de téléchargement), GET|POST /s/<jeton>/download. Aucune n'accepte autre chose
qu'un jeton ; trop d'essais de mot de passe bloquent le couple (lien, adresse) quelques minutes.
"""
import asyncio
import html
import os
import secrets
import sqlite3
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from .auth import check_password, hash_password
from .files import SAFE_HEADERS, _zip_paths, make_admin_scope

SCHEMA = """CREATE TABLE IF NOT EXISTS shares (
  token TEXT PRIMARY KEY, scope TEXT NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL, is_dir INTEGER NOT NULL,
  created_at REAL NOT NULL, expires_at REAL, pw TEXT, max_dl INTEGER, downloads INTEGER NOT NULL DEFAULT 0, creator TEXT NOT NULL)"""
MAX_FAILS, FAIL_WINDOW = 5, 600
_COMMON = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
DOWNLOAD_HEADERS = {**SAFE_HEADERS, **_COMMON}  # fichiers servis : rien d'actif
PAGE_HEADERS = {**_COMMON, "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}


class Shares:
    def __init__(self, db_path: str):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute(SCHEMA)
        self._db.commit()
        self._fails: dict[str, list[float]] = {}

    def create(self, scope: str, path: str, name: str, is_dir: bool, creator: str, hours: float | None,
               password: str | None, max_dl: int | None) -> dict:
        token = secrets.token_urlsafe(24)
        now = time.time()
        exp = now + hours * 3600 if hours else None
        pw = hash_password(password) if password else None
        self._db.execute("INSERT INTO shares (token, scope, path, name, is_dir, created_at, expires_at, pw, max_dl, creator) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (token, scope, path, name, int(is_dir), now, exp, pw, max_dl, creator))
        self._db.commit()
        return self.get(token)

    def get(self, token: str) -> dict | None:
        r = self._db.execute("SELECT token, scope, path, name, is_dir, created_at, expires_at, pw, max_dl, downloads, creator FROM shares WHERE token = ?", (token,)).fetchone()
        if not r:
            return None
        keys = ("token", "scope", "path", "name", "dir", "created_at", "expires_at", "pw", "max_dl", "downloads", "creator")
        d = dict(zip(keys, r))
        d["dir"] = bool(d["dir"])
        return d

    @staticmethod
    def public(d: dict) -> dict:
        """Représentation pour l'administrateur : jamais l'empreinte du mot de passe."""
        out = {k: v for k, v in d.items() if k != "pw"}
        out["protected"] = bool(d["pw"])
        out["expired"] = bool(d["expires_at"] and d["expires_at"] < time.time())
        out["exhausted"] = bool(d["max_dl"] is not None and d["downloads"] >= d["max_dl"])
        return out

    def items(self, scope: str) -> list[dict]:
        toks = [r[0] for r in self._db.execute("SELECT token FROM shares WHERE scope = ? ORDER BY created_at DESC", (scope,)).fetchall()]
        return [self.public(self.get(t)) for t in toks]

    def revoke(self, token: str, scope: str) -> bool:
        cur = self._db.execute("DELETE FROM shares WHERE token = ? AND scope = ?", (token, scope))
        self._db.commit()
        return cur.rowcount > 0

    def usable(self, d: dict | None) -> bool:
        return bool(d and not (d["expires_at"] and d["expires_at"] < time.time())
                    and not (d["max_dl"] is not None and d["downloads"] >= d["max_dl"]))

    def take(self, token: str) -> bool:
        """Compte un téléchargement (atomique) ; faux si la limite est atteinte."""
        cur = self._db.execute("UPDATE shares SET downloads = downloads + 1 WHERE token = ? AND (max_dl IS NULL OR downloads < max_dl)", (token,))
        self._db.commit()
        return cur.rowcount > 0

    def locked(self, key: str) -> bool:
        now = time.time()
        recent = [t for t in self._fails.get(key, []) if now - t < FAIL_WINDOW]
        self._fails[key] = recent
        return len(recent) >= MAX_FAILS

    def fail(self, key: str) -> None:
        self._fails.setdefault(key, []).append(time.time())

    def purge_expired(self, grace_days: int = 30) -> int:
        cur = self._db.execute("DELETE FROM shares WHERE expires_at IS NOT NULL AND expires_at < ?", (time.time() - grace_days * 86400,))
        self._db.commit()
        return cur.rowcount

    def close(self) -> None:
        self._db.close()


class ShareBody(BaseModel):
    path: str
    hours: float | None = None      # durée de validité ; vide = sans expiration
    password: str | None = None
    max_downloads: int | None = None


PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>{title}</title>
<style>
 body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#e9eaf0;color:#1d1d1f;font:14px/1.45 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}}
 main{{width:min(360px,calc(100vw - 32px));padding:28px 26px;background:#fff;border-radius:16px;box-shadow:0 0 0 .5px rgba(0,0,0,.15),0 18px 50px rgba(0,0,0,.18);text-align:center}}
 .ic{{width:64px;height:64px;margin:0 auto 10px}} h1{{margin:0 0 4px;font-size:17px;overflow-wrap:anywhere}} p{{margin:0 0 16px;color:#6e6e73}}
 input{{width:100%;box-sizing:border-box;height:36px;margin-bottom:10px;padding:0 10px;border:1px solid rgba(0,0,0,.2);border-radius:8px;font:inherit}}
 button,a.btn{{display:inline-block;box-sizing:border-box;width:100%;height:38px;line-height:38px;border:0;border-radius:8px;background:#2f7de1;color:#fff;font:inherit;font-weight:600;text-decoration:none;cursor:pointer}}
 .err{{color:#d1343b;margin-bottom:10px}} small{{display:block;margin-top:14px;color:#a1a1a6}}
</style></head><body><main>{body}<small>Partagé avec Atoll</small></main></body></html>"""
ICON_FILE = '<svg class="ic" viewBox="0 0 48 60" aria-hidden="true"><path d="M6 4a3 3 0 0 1 3-3h20l13 13v42a3 3 0 0 1-3 3H9a3 3 0 0 1-3-3z" fill="#fff" stroke="#c9ccd1" stroke-width="1.5"/><path d="M29 1v10a3 3 0 0 0 3 3h10z" fill="#dfe2e6" stroke="#c9ccd1" stroke-width="1.5"/></svg>'
ICON_DIR = '<svg class="ic" viewBox="0 0 64 52" aria-hidden="true"><path d="M4 8a4 4 0 0 1 4-4h14l6 6h28a4 4 0 0 1 4 4v30a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" fill="#5fb4f2"/><path d="M4 16a4 4 0 0 1 4-4h48a4 4 0 0 1 4 4v28a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" fill="#3a9bea"/></svg>'


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=html.escape(title), body=body), status_code=status, headers=PAGE_HEADERS)


def gone() -> HTMLResponse:
    return page("Lien indisponible", '<h1>Lien indisponible</h1><p>Ce lien n\'existe pas, a expiré ou a atteint sa limite de téléchargements.</p>', 404)


def make_router(shares: Shares, stores: dict, scope, auth, audit, read_only: bool, tmp_dir: str | None = None) -> APIRouter:
    """`stores` : {'host': FileStore, 'share': FileStore} ; `scope(request)` : portée de la session."""
    r = APIRouter()

    admin_scope = make_admin_scope(scope, auth)

    def mine(request: Request):
        """Créer / lister / révoquer : administrateur seulement (ou tout le monde si la connexion est désactivée)."""
        store, who = admin_scope(request)
        return store, who, ("host" if store.host else "share")

    @r.post("/api/shares", status_code=201)
    async def create(body: ShareBody, request: Request):
        store, who, label = mine(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        if body.hours is not None and not (0 < body.hours <= 24 * 365):
            raise HTTPException(400, "Durée invalide")
        if body.max_downloads is not None and not (1 <= body.max_downloads <= 100_000):
            raise HTTPException(400, "Limite de téléchargements invalide")
        if body.password is not None and not (1 <= len(body.password) <= 200):
            raise HTTPException(400, "Mot de passe invalide")
        p = store.resolve(body.path)
        if p == store.root or not os.path.lexists(p) or p.is_symlink():
            raise HTTPException(404, "Élément introuvable")
        rel = store.rel(p)
        d = shares.create(label, rel, p.name, p.is_dir(), who, body.hours, body.password or None, body.max_downloads)
        await audit.record(who, "share", rel, "ok", f"{'protégé' if body.password else 'sans mot de passe'}, {'expire' if body.hours else 'sans expiration'}")
        return shares.public(d)

    @r.get("/api/shares")
    def listing(request: Request):
        _, _, label = mine(request)
        return {"items": shares.items(label)}

    @r.delete("/api/shares/{token}")
    async def revoke(token: str, request: Request):
        _, who, label = mine(request)
        if read_only:
            raise HTTPException(403, "Mode lecture seule")
        d = shares.get(token)
        if not shares.revoke(token, label):
            raise HTTPException(404, "Lien introuvable")
        await audit.record(who, "unshare", d["path"] if d else token[:6], "ok")
        return {"revoked": True}

    # ---- pages publiques ----
    def target(d: dict) -> Path | None:
        store = stores.get(d["scope"])
        if store is None:
            return None
        try:
            p = store.resolve(d["path"])
        except HTTPException:
            return None
        return p if os.path.lexists(p) and not p.is_symlink() and (p.is_dir() if d["dir"] else p.is_file()) else None

    def client(request: Request, token: str) -> str:
        return f"{token[:8]}|{request.headers.get('tailscale-user-login') or (request.client.host if request.client else '?')}"

    def form(d: dict, token: str, error: str = "") -> HTMLResponse:
        err = f'<div class="err" role="alert">{html.escape(error)}</div>' if error else ""
        icon = ICON_DIR if d["dir"] else ICON_FILE
        pw = '<input type="password" name="password" placeholder="Mot de passe" autocomplete="off" autofocus required>' if d["pw"] else ""
        what = "Dossier (téléchargé en .zip)" if d["dir"] else "Fichier"
        action = f"/s/{html.escape(token)}/download"
        body = f'{icon}<h1>{html.escape(d["name"])}</h1><p>{what}</p>{err}<form method="post" action="{action}">{pw}<button>Télécharger</button></form>'
        return page(d["name"], body, 401 if error else 200)

    @r.get("/s/{token}")
    def landing(token: str):
        d = shares.get(token)
        if not shares.usable(d) or target(d) is None:
            return gone()
        return form(d, token)

    async def deliver(token: str, request: Request, password: str | None):
        d = shares.get(token)
        who = f"public:{request.headers.get('tailscale-user-login') or (request.client.host if request.client else '?')}"
        if not shares.usable(d) or (p := target(d)) is None:
            return gone()
        key = client(request, token)
        if d["pw"]:
            if shares.locked(key):
                await audit.record(who, "share-download", d["path"], "refused", "trop d'échecs")
                return page("Trop d'essais", '<h1>Trop d\'essais</h1><p>Réessaie dans quelques minutes.</p>', 429)
            if not password or not check_password(password, d["pw"]):
                shares.fail(key)
                await audit.record(who, "share-download", d["path"], "refused", "mot de passe incorrect")
                return form(d, token, "Mot de passe incorrect.")
        if not shares.take(token):
            return gone()
        await audit.record(who, "share-download", d["path"], "ok")
        if d["dir"]:
            store = stores[d["scope"]]
            fd, tmp = tempfile.mkstemp(suffix=".zip", dir=tmp_dir)
            os.close(fd)
            try:
                await asyncio.to_thread(_zip_paths, store, [p], Path(tmp))
            except BaseException:
                os.unlink(tmp)
                raise
            return FileResponse(tmp, media_type="application/zip", filename=f"{d['name']}.zip", headers=DOWNLOAD_HEADERS,
                                background=BackgroundTask(os.unlink, tmp))
        return FileResponse(p, media_type="application/octet-stream", filename=d["name"], content_disposition_type="attachment", headers=DOWNLOAD_HEADERS)

    @r.get("/s/{token}/download")
    async def download_get(token: str, request: Request):
        d = shares.get(token)
        if d and d["pw"]:
            return form(d, token) if shares.usable(d) else gone()
        return await deliver(token, request, None)

    @r.post("/s/{token}/download")
    async def download_post(token: str, request: Request):
        raw = (await request.body())[:4096].decode("utf-8", "replace")
        pw = (parse_qs(raw).get("password") or [None])[0]
        return await deliver(token, request, pw)

    return r
