"""Connexion et rôles.

Un seul compte administrateur, défini par ADMIN_USER / ADMIN_PASSWORD (variables d'environnement) :
le mot de passe n'est jamais stocké en clair, seulement son empreinte scrypt. Sans mot de passe configuré,
la connexion est désactivée et tout le monde est « invité ».

Une session = un jeton aléatoire dans un cookie HttpOnly + SameSite=Strict ; seule son empreinte SHA-256
est gardée en base, avec une date d'expiration. Les échecs de connexion sont limités par adresse.
"""
import hashlib
import hmac
import secrets
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

COOKIE = "hl_session"
SESSION_TTL = 12 * 3600
MAX_FAILS, FAIL_WINDOW = 5, 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, pw TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT NOT NULL, role TEXT NOT NULL, expires REAL NOT NULL);
"""


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        again = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(again.hex(), h)
    except ValueError:
        return False


class Auth:
    def __init__(self, path: str, admin_user: str = "admin", admin_password: str = ""):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self.enabled = bool(admin_password)
        if self.enabled:
            self._db.execute("INSERT INTO users (username, pw, role) VALUES (?,?,'admin') "
                             "ON CONFLICT(username) DO UPDATE SET pw = excluded.pw, role = 'admin'",
                             (admin_user, hash_password(admin_password)))
        # Un identifiant retiré de la configuration ne peut plus se connecter.
        self._db.execute("DELETE FROM users WHERE username != ?", (admin_user,))
        self._db.execute("DELETE FROM sessions WHERE expires < ? OR username NOT IN (SELECT username FROM users)", (time.time(),))
        self._db.commit()
        self._fails: dict[str, list[float]] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def locked(self, key: str) -> bool:
        now = time.time()
        recent = [t for t in self._fails.get(key, []) if now - t < FAIL_WINDOW]
        self._fails[key] = recent
        return len(recent) >= MAX_FAILS

    def login(self, username: str, password: str, key: str) -> str | None:
        if not self.enabled or self.locked(key):
            return None
        row = self._db.execute("SELECT pw, role FROM users WHERE username = ?", (username,)).fetchone()
        # Même travail de hachage que l'utilisateur existe ou non : pas de différence de durée à exploiter.
        ok = check_password(password, row[0] if row else hash_password("x"))
        if not (row and ok):
            self._fails.setdefault(key, []).append(time.time())
            return None
        self._fails.pop(key, None)
        token = secrets.token_urlsafe(32)
        self._db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (self._digest(token), username, row[1], time.time() + SESSION_TTL))
        self._db.commit()
        return token

    def who(self, token: str | None) -> tuple[str, str] | None:
        """(utilisateur, rôle) d'une session valide, sinon None."""
        if not token or not self.enabled:
            return None
        row = self._db.execute("SELECT username, role, expires FROM sessions WHERE token = ?", (self._digest(token),)).fetchone()
        if not row or row[2] < time.time():
            return None
        return row[0], row[1]

    def logout(self, token: str | None) -> None:
        if token:
            self._db.execute("DELETE FROM sessions WHERE token = ?", (self._digest(token),))
            self._db.commit()

    def close(self) -> None:
        self._db.close()


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""


def client_key(request: Request) -> str:
    return request.headers.get("tailscale-user-login") or (request.client.host if request.client else "?")


def make_router(auth: Auth, audit, actor_of) -> APIRouter:
    r = APIRouter(prefix="/api/auth")

    @r.get("/me")
    def me(request: Request):
        s = auth.who(request.cookies.get(COOKIE))
        return {"enabled": auth.enabled, "user": s[0] if s else None, "role": s[1] if s else "guest"}

    @r.post("/login")
    async def login(body: LoginBody, request: Request, response: Response):
        key = client_key(request)
        if not auth.enabled:
            raise HTTPException(404, "Connexion désactivée : aucun ADMIN_PASSWORD configuré")
        if auth.locked(key):
            await audit.record(key, "login", body.username[:40], "refused", "trop d'échecs")
            raise HTTPException(429, "Trop d'essais. Réessaie dans quelques minutes.")
        token = auth.login(body.username, body.password, key)
        if not token:
            await audit.record(key, "login", body.username[:40], "refused", "identifiants incorrects")
            raise HTTPException(401, "Identifiant ou mot de passe incorrect.")
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict", secure=secure, path="/")
        await audit.record(body.username, "login", "session", "ok")
        return {"user": body.username, "role": "admin"}

    @r.post("/logout")
    async def logout(request: Request, response: Response):
        s = auth.who(request.cookies.get(COOKIE))
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        if s:
            await audit.record(s[0], "logout", "session", "ok")
        return {"ok": True}

    return r
