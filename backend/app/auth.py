"""Connexion et rôles.

Un seul compte administrateur. Deux façons de le définir :
- ADMIN_USER / ADMIN_PASSWORD (variables d'environnement) : le compte suit alors la configuration à chaque démarrage ;
- l'assistant de première connexion : tant qu'aucun administrateur n'existe, un « code d'installation » (SETUP_CODE, ou
  tiré au hasard et écrit dans les journaux) permet de créer le compte depuis l'interface.
Le mot de passe n'est jamais stocké en clair, seulement son empreinte scrypt. Sans administrateur, la connexion est
désactivée et tout le monde est « invité ».

Une session = un jeton aléatoire dans un cookie HttpOnly + SameSite=Strict ; seule son empreinte SHA-256
est gardée en base, avec une date d'expiration. Les échecs de connexion sont limités par adresse.

Double authentification (TOTP, RFC 6238, SHA-1, 6 chiffres, 30 s) : facultative, activée par l'administrateur avec son mot de passe.
Le secret est gardé en clair en base (il faut pouvoir calculer le code) ; chaque code n'est accepté qu'une fois.
"""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

COOKIE = "hl_session"
SESSION_TTL = 12 * 3600
MAX_FAILS, FAIL_WINDOW = 5, 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, pw TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS oidc (key TEXT PRIMARY KEY, value TEXT NOT NULL);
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


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans O/0 ni I/1 : facile à recopier
MIN_PASSWORD = 10
USER_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")


def totp_code(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.new(key, counter.to_bytes(8, "big"), "sha1").digest()
    o = mac[-1] & 15
    return f"{(int.from_bytes(mac[o:o + 4], 'big') & 0x7FFFFFFF) % 10**6:06d}"


def totp_check(secret: str, code: str, now: float | None = None, after: int = -1) -> int | None:
    """Pas de temps du code s'il est valable (±30 s) et plus récent que `after` (anti-rejeu), sinon None."""
    code = re.sub(r"\s", "", code or "")
    if not re.fullmatch(r"\d{6}", code):
        return None
    step = int((now if now is not None else time.time()) // 30)
    for c in (step - 1, step, step + 1):
        if c > after and hmac.compare_digest(totp_code(secret, c), code):
            return c
    return None


def new_setup_code() -> str:
    c = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


class _Rows:
    def __init__(self, rows, rowcount):
        self._rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class LockedDb:
    """Une seule connexion SQLite partagée par la boucle et les threads de FastAPI : sans verrou, deux requêtes en même temps
    donnent « bad parameter or other API misuse » (erreur 500). Les lignes sont lues sous le verrou."""

    def __init__(self, path: str):
        self._c, self._lock = sqlite3.connect(path, check_same_thread=False), threading.RLock()

    def execute(self, sql: str, args=()):
        with self._lock:
            cur = self._c.execute(sql, args)
            return _Rows(cur.fetchall(), cur.rowcount)

    def executescript(self, sql: str) -> None:
        with self._lock:
            self._c.executescript(sql)

    def commit(self) -> None:
        with self._lock:
            self._c.commit()

    def close(self) -> None:
        with self._lock:
            self._c.close()


class Auth:
    def __init__(self, path: str, admin_user: str = "admin", admin_password: str = "", setup_code: str = ""):
        self._db = LockedDb(path)
        self._db.executescript(SCHEMA)
        for col in ("created REAL", "ip TEXT", "ua TEXT"):  # bases créées avant la liste des sessions
            try:
                self._db.execute(f"ALTER TABLE sessions ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        for col in ("totp TEXT", "totp_step INTEGER DEFAULT -1"):
            try:
                self._db.execute(f"ALTER TABLE users ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        self.env_managed = bool(admin_password)  # le compte suit ADMIN_PASSWORD : pas de changement depuis l'interface
        if self.env_managed:
            self._db.execute("INSERT INTO users (username, pw, role) VALUES (?,?,'admin') "
                             "ON CONFLICT(username) DO UPDATE SET pw = excluded.pw, role = 'admin'",
                             (admin_user, hash_password(admin_password)))
            # Un identifiant retiré de la configuration ne peut plus se connecter.
            self._db.execute("DELETE FROM users WHERE username != ?", (admin_user,))
        self._db.execute("DELETE FROM sessions WHERE expires < ? OR (username NOT IN (SELECT username FROM users) AND username NOT LIKE 'sso:%')", (time.time(),))
        self._db.commit()
        self.enabled = self._db.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone() is not None
        # Code d'installation : seulement tant qu'il n'y a aucun administrateur.
        self.setup_code: str | None = None if self.enabled else (setup_code or new_setup_code())
        self.on_enable: list = []  # rappels appelés une fois le premier administrateur créé
        self._fails: dict[str, list[float]] = {}

    @property
    def setup_pending(self) -> bool:
        return not self.enabled and self.setup_code is not None

    def setup(self, code: str, username: str, password: str, key: str) -> str:
        """Crée le premier administrateur et renvoie un jeton de session. Lève ValueError (message affichable)."""
        if not self.setup_pending:
            raise LookupError("Installation déjà terminée")
        if self.locked(key):
            raise PermissionError("Trop d'essais. Réessaie dans quelques minutes.")
        if not hmac.compare_digest(code.strip().upper().encode(), self.setup_code.encode()):
            self._fails.setdefault(key, []).append(time.time())
            raise PermissionError("Code d'installation incorrect.")
        username = username.strip().lower()
        if not USER_RE.match(username):
            raise ValueError("Identifiant : 1 à 32 caractères (minuscules, chiffres, . _ -).")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"Mot de passe trop court ({MIN_PASSWORD} caractères au minimum).")
        self._db.execute("INSERT INTO users (username, pw, role) VALUES (?,?,'admin')", (username, hash_password(password)))
        self._db.commit()
        self.enabled = True
        self.setup_code = None
        self._fails.pop(key, None)
        for cb in self.on_enable:
            cb()
        return self.login(username, password, key)

    def change_password(self, username: str, old: str, new: str) -> None:
        if self.env_managed:
            raise ValueError("Le mot de passe est défini par ADMIN_PASSWORD : modifie-le dans la configuration du serveur.")
        if len(new) < MIN_PASSWORD:
            raise ValueError(f"Mot de passe trop court ({MIN_PASSWORD} caractères au minimum).")
        row = self._db.execute("SELECT pw FROM users WHERE username = ?", (username,)).fetchone()
        if not row or not check_password(old, row[0]):
            raise PermissionError("Mot de passe actuel incorrect.")
        self._db.execute("UPDATE users SET pw = ? WHERE username = ?", (hash_password(new), username))
        self._db.execute("DELETE FROM sessions WHERE username = ?", (username,))  # les autres appareils doivent se reconnecter
        self._db.commit()

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def locked(self, key: str) -> bool:
        now = time.time()
        recent = [t for t in self._fails.get(key, []) if now - t < FAIL_WINDOW]
        self._fails[key] = recent
        return len(recent) >= MAX_FAILS

    def has_totp(self, username: str) -> bool:
        row = self._db.execute("SELECT totp FROM users WHERE username = ?", (username,)).fetchone()
        return bool(row and row[0])

    def login(self, username: str, password: str, key: str, code: str = "", ip: str = "", ua: str = "") -> str | None:
        """Jeton de session ; None si refusé. Lève PermissionError("code_required") quand le mot de passe est bon mais qu'il manque le code 2FA."""
        if not self.enabled or self.locked(key):
            return None
        row = self._db.execute("SELECT pw, role, totp, totp_step FROM users WHERE username = ?", (username,)).fetchone()
        # Même travail de hachage que l'utilisateur existe ou non : pas de différence de durée à exploiter.
        ok = check_password(password, row[0] if row else hash_password("x"))
        if not (row and ok):
            self._fails.setdefault(key, []).append(time.time())
            return None
        if row[2]:
            if not code:
                raise PermissionError("code_required")
            step = totp_check(row[2], code, after=row[3] if row[3] is not None else -1)
            if step is None:
                self._fails.setdefault(key, []).append(time.time())
                return None
            self._db.execute("UPDATE users SET totp_step = ? WHERE username = ?", (step, username))
        self._fails.pop(key, None)
        return self._open(username, row[1], ip, ua)

    def _open(self, username: str, role: str, ip: str = "", ua: str = "") -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        self._db.execute("INSERT INTO sessions (token, username, role, expires, created, ip, ua) VALUES (?,?,?,?,?,?,?)",
                         (self._digest(token), username, role, now + SESSION_TTL, now, ip[:60], ua[:160]))
        self._db.commit()
        return token

    def sessions(self, username: str, current: str | None) -> list[dict]:
        cur = self._digest(current) if current else ""
        rows = self._db.execute("SELECT token, created, expires, ip, ua FROM sessions WHERE username = ? AND expires > ? ORDER BY created DESC",
                                (username, time.time())).fetchall()
        return [{"id": r[0][:12], "created": r[1], "expires": r[2], "ip": r[3] or "", "ua": r[4] or "", "current": r[0] == cur} for r in rows]

    def revoke(self, username: str, sid: str) -> bool:
        if not re.fullmatch(r"[0-9a-f]{12}", sid or ""):
            return False
        n = self._db.execute("DELETE FROM sessions WHERE username = ? AND substr(token, 1, 12) = ?", (username, sid)).rowcount
        self._db.commit()
        return n > 0

    def revoke_others(self, username: str, current: str | None) -> int:
        n = self._db.execute("DELETE FROM sessions WHERE username = ? AND token != ?", (username, self._digest(current or ""))).rowcount
        self._db.commit()
        return n

    def oidc_load(self) -> dict:
        """Réglages de la connexion Authentik (issuer, client_id, client_secret, group, base), {} si non configurée."""
        return dict(self._db.execute("SELECT key, value FROM oidc").fetchall())

    def oidc_save(self, cfg: dict) -> None:
        self._db.execute("DELETE FROM oidc")
        for k, v in cfg.items():
            self._db.execute("INSERT INTO oidc (key, value) VALUES (?,?)", (k, str(v)))
        self._db.commit()

    def oidc_login(self, name: str, ip: str = "", ua: str = "") -> str:
        """Session administrateur pour un compte Authentik. Le préfixe « sso: » (interdit pour un compte local) évite toute confusion avec un compte local."""
        return self._open(f"sso:{name}", "admin", ip, ua)

    def _verify(self, username: str, password: str) -> None:
        row = self._db.execute("SELECT pw FROM users WHERE username = ?", (username,)).fetchone()
        if not row or not check_password(password, row[0]):
            raise PermissionError("Mot de passe incorrect.")

    def totp_enable(self, username: str, password: str, secret: str, code: str) -> None:
        self._verify(username, password)
        if not re.fullmatch(r"[A-Z2-7]{32}", secret or "") or totp_check(secret, code) is None:
            raise ValueError("Code incorrect : vérifie l'heure de ton téléphone et recommence.")
        self._db.execute("UPDATE users SET totp = ?, totp_step = ? WHERE username = ?", (secret, totp_check(secret, code), username))
        self._db.commit()

    def totp_disable(self, username: str, password: str) -> None:
        self._verify(username, password)
        self._db.execute("UPDATE users SET totp = NULL, totp_step = -1 WHERE username = ?", (username,))
        self._db.commit()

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
    code: str = ""


class SetupBody(BaseModel):
    code: str = ""
    username: str = ""
    password: str = ""


class TotpBody(BaseModel):
    password: str = ""
    secret: str = ""
    code: str = ""


class RevokeBody(BaseModel):
    confirm: bool = False


class PasswordBody(BaseModel):
    old: str = ""
    new: str = ""


def client_key(request: Request) -> str:
    return request.headers.get("tailscale-user-login") or (request.client.host if request.client else "?")


def make_router(auth: Auth, audit, actor_of) -> APIRouter:
    r = APIRouter(prefix="/api/auth")

    @r.get("/me")
    def me(request: Request):
        s = auth.who(request.cookies.get(COOKIE))
        return {"enabled": auth.enabled, "setup": auth.setup_pending, "user": s[0] if s else None, "role": s[1] if s else "guest",
                "oidc": bool(auth.enabled and auth.oidc_load())}

    @r.post("/login")
    async def login(body: LoginBody, request: Request, response: Response):
        key = client_key(request)
        if not auth.enabled:
            raise HTTPException(404, "Connexion désactivée : aucun ADMIN_PASSWORD configuré")
        if auth.locked(key):
            await audit.record(key, "login", body.username[:40], "refused", "trop d'échecs")
            raise HTTPException(429, "Trop d'essais. Réessaie dans quelques minutes.")
        try:
            token = auth.login(body.username, body.password, key, body.code, key, request.headers.get("user-agent", ""))
        except PermissionError:  # mot de passe bon, code de double authentification à fournir
            raise HTTPException(401, "code_required")
        if not token:
            await audit.record(key, "login", body.username[:40], "refused", "identifiants incorrects")
            raise HTTPException(401, "Identifiant ou mot de passe incorrect.")
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict", secure=secure, path="/")
        await audit.record(body.username, "login", "session", "ok")
        return {"user": body.username, "role": "admin"}

    @r.post("/setup")
    async def setup(body: SetupBody, request: Request, response: Response):
        key = client_key(request)
        try:
            token = auth.setup(body.code, body.username, body.password, key)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except PermissionError as e:
            await audit.record(key, "setup", "premier administrateur", "refused", str(e))
            raise HTTPException(429 if "Trop" in str(e) else 403, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict", secure=secure, path="/")
        user = body.username.strip().lower()
        await audit.record(user, "setup", "premier administrateur", "ok")
        return {"user": user, "role": "admin"}

    @r.post("/password")
    async def password(body: PasswordBody, request: Request, response: Response):
        s = auth.who(request.cookies.get(COOKIE))
        if not s or s[1] != "admin":
            raise HTTPException(403, "Réservé à l'administrateur")
        try:
            auth.change_password(s[0], body.old, body.new)
        except PermissionError as e:
            await audit.record(s[0], "password", "compte", "refused", str(e))
            raise HTTPException(403, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        token = auth._open(s[0], s[1], client_key(request), request.headers.get("user-agent", ""))  # garde cet appareil connecté
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        if token:
            response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="strict", secure=secure, path="/")
        await audit.record(s[0], "password", "compte", "ok")
        return {"ok": True}

    def admin_only(request: Request) -> tuple[str, str]:
        s = auth.who(request.cookies.get(COOKIE))
        if not s or s[1] != "admin":
            raise HTTPException(403, "Réservé à l'administrateur")
        return s[0], request.cookies.get(COOKIE)

    @r.get("/sessions")
    def sessions(request: Request):
        user, token = admin_only(request)
        return {"sessions": auth.sessions(user, token), "totp": auth.has_totp(user)}

    @r.delete("/sessions/{sid}")
    async def revoke(sid: str, request: Request):
        user, _ = admin_only(request)
        if not auth.revoke(user, sid):
            raise HTTPException(404, "Session introuvable")
        await audit.record(user, "session-revoke", sid, "ok")
        return {"ok": True}

    @r.post("/sessions/revoke-others")
    async def revoke_others(request: Request):
        user, token = admin_only(request)
        n = auth.revoke_others(user, token)
        await audit.record(user, "session-revoke", "les autres appareils", "ok", f"{n} session(s)")
        return {"revoked": n}

    @r.post("/2fa/start")
    def totp_start(request: Request):
        user, _ = admin_only(request)
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        return {"secret": secret, "uri": f"otpauth://totp/Atoll:{user}?secret={secret}&issuer=Atoll"}

    @r.post("/2fa/enable")
    async def totp_on(body: TotpBody, request: Request):
        user, _ = admin_only(request)
        try:
            auth.totp_enable(user, body.password, body.secret, body.code)
        except PermissionError as e:
            await audit.record(user, "2fa-enable", "compte", "refused", str(e))
            raise HTTPException(403, str(e)) from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        await audit.record(user, "2fa-enable", "compte", "ok")
        return {"ok": True}

    @r.post("/2fa/disable")
    async def totp_off(body: TotpBody, request: Request):
        user, _ = admin_only(request)
        try:
            auth.totp_disable(user, body.password)
        except PermissionError as e:
            await audit.record(user, "2fa-disable", "compte", "refused", str(e))
            raise HTTPException(403, str(e)) from e
        await audit.record(user, "2fa-disable", "compte", "ok")
        return {"ok": True}

    @r.post("/logout")
    async def logout(request: Request, response: Response):
        s = auth.who(request.cookies.get(COOKIE))
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        if s:
            await audit.record(s[0], "logout", "session", "ok")
        return {"ok": True}

    return r
