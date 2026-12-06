"""Connexion et portées des fichiers : invité (partage) contre administrateur (disque de l'hôte)."""
import os

import pytest
from fastapi.testclient import TestClient

from app.auth import Auth, check_password, hash_password
from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app

from .conftest import BASE


@pytest.fixture
def host(tmp_path):
    h = tmp_path / "host"
    for d in ("home/badyss/projets", "home/badyss/.ssh", "etc", "proc/1", "dev", "srv/partage/rendus", "var/lib/docker", "mnt/jeu"):
        (h / d).mkdir(parents=True)
    (h / "home/badyss/notes.txt").write_text("bonjour")
    (h / "home/badyss/.env").write_text("TOKEN=secret")
    (h / "home/badyss/.ssh/id_ed25519").write_text("cle privee")
    (h / "home/badyss/projets/a.txt").write_text("a")
    (h / "etc/hostname").write_text("homelab")
    (h / "etc/shadow").write_text("root:$6$x")
    (h / "srv/partage/jeu.txt").write_text("partage")
    (h / "mnt/jeu/film.mkv").write_bytes(b"x")
    return h


def make(host, **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", files_root=str(host / "srv/partage"),
                 admin_password="pw", files_host_root=str(host), files_host_write=True, files_share_path="/srv/partage", **kw)
    return TestClient(create_app(s, docker=DockerClient(BASE), poll=False))


@pytest.fixture
def guest(host):
    with make(host) as c:
        yield c


@pytest.fixture
def admin(host):
    with make(host) as c:
        assert c.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200
        yield c


def names(c, path=""):
    return [e["name"] for e in c.get("/api/files", params={"path": path}).json()["entries"]]


# ---------- connexion ----------

def test_password_hash_roundtrip():
    h = hash_password("motdepasse")
    assert h.startswith("scrypt$") and "motdepasse" not in h
    assert check_password("motdepasse", h) and not check_password("autre", h) and not check_password("x", "n'importe quoi")


def test_me_guest_by_default(guest):
    assert guest.get("/api/auth/me").json() == {"enabled": True, "setup": False, "user": None, "role": "guest", "oidc": False}


def test_login_disabled_without_password(tmp_path):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", files_root=str(tmp_path))
    with TestClient(create_app(s, docker=DockerClient(BASE), poll=False)) as c:
        assert c.get("/api/auth/me").json()["enabled"] is False
        assert c.post("/api/auth/login", json={"username": "admin", "password": "x"}).status_code == 404


def test_wrong_password_rejected_and_audited(guest):
    r = guest.post("/api/auth/login", json={"username": "admin", "password": "faux"})
    assert r.status_code == 401 and "hl_session" not in r.cookies
    assert guest.get("/api/auth/me").json()["role"] == "guest"
    assert any(e["action"] == "login" and e["outcome"] == "refused" for e in guest.get("/api/audit").json()["entries"])


def test_unknown_user_rejected(guest):
    assert guest.post("/api/auth/login", json={"username": "root", "password": "pw"}).status_code == 401


def test_lockout_after_repeated_failures(guest):
    for _ in range(5):
        assert guest.post("/api/auth/login", json={"username": "admin", "password": "faux"}).status_code == 401
    # même le bon mot de passe est refusé pendant le blocage
    assert guest.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 429


def test_login_sets_strict_httponly_cookie_and_logout_ends_session(guest):
    r = guest.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert guest.get("/api/auth/me").json() == {"enabled": True, "setup": False, "user": "admin", "role": "admin", "oidc": False}
    guest.post("/api/auth/logout")
    assert guest.get("/api/auth/me").json()["role"] == "guest"


def test_forged_or_expired_session_is_guest(guest):
    guest.cookies.set("hl_session", "n-importe-quoi")
    assert guest.get("/api/auth/me").json()["role"] == "guest"


def test_expired_session_is_refused():
    a = Auth(":memory:", "admin", "pw")
    t = a.login("admin", "pw", "k")
    assert a.who(t) == ("admin", "admin")
    a._db.execute("UPDATE sessions SET expires = 0")
    assert a.who(t) is None


# ---------- invité ----------

def test_guest_sees_only_share_read_only(guest):
    r = guest.get("/api/files").json()
    assert r["scope"] == "share" and r["writable"] is False
    assert "jeu.txt" in names(guest) and "home" not in names(guest)
    assert guest.get("/api/files", params={"path": "../../etc"}).status_code == 403
    assert guest.put("/api/files/upload", params={"path": "", "name": "x.txt"}, content=b"x").status_code == 403
    assert guest.post("/api/files/mkdir", json={"path": "", "name": "d"}).status_code == 403
    assert guest.post("/api/files/delete", json={"path": "jeu.txt", "confirm": True}).status_code == 403
    assert guest.post("/api/files/rename", json={"path": "jeu.txt", "name": "z.txt"}).status_code == 403


# ---------- administrateur : lecture ----------

def test_admin_sees_whole_disk_without_system_pseudo_fs(admin):
    r = admin.get("/api/files").json()
    assert r["scope"] == "host" and r["root_name"] == "Disque"
    top = names(admin)
    assert {"home", "etc", "srv", "mnt"} <= set(top) and not {"proc", "dev"} & set(top)
    assert "docker" not in names(admin, "var/lib")
    paths = {p["path"] for p in r["places"]}
    assert {"", "srv/partage", "home/badyss", "mnt"} <= paths


def test_admin_secrets_hidden_and_unreadable(admin):
    home = names(admin, "home/badyss")
    assert "notes.txt" in home and ".ssh" not in home and ".env" not in home
    assert ".ssh" not in names(admin, "home/badyss")
    for p in ("home/badyss/.env", "home/badyss/.ssh/id_ed25519", "etc/shadow", "proc/1"):
        assert admin.get("/api/files/text", params={"path": p}).status_code == 403, p
        assert admin.get("/api/files/content", params={"path": p}).status_code == 403, p
    assert admin.get("/api/files", params={"path": "home/badyss/.ssh"}).status_code == 403
    assert "shadow" not in names(admin, "etc")
    assert admin.get("/api/files/text", params={"path": "etc/hostname"}).json()["text"] == "homelab"


def test_admin_symlink_to_secret_is_not_followed(admin, host):
    try:
        os.symlink(host / "etc/shadow", host / "home/badyss/innocent.txt")
    except OSError:
        pytest.skip("liens symboliques indisponibles (Windows sans privilège)")
    assert "innocent.txt" not in names(admin, "home/badyss")
    assert admin.get("/api/files/text", params={"path": "home/badyss/innocent.txt"}).status_code == 403


def test_admin_cannot_escape_host_root(admin):
    assert admin.get("/api/files", params={"path": "../.."}).status_code == 403
    assert admin.get("/api/files/text", params={"path": "../secret"}).status_code in (403, 404)


def test_extra_deny_paths(host):
    with make(host, files_deny=("/mnt/jeu",)) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert "jeu" not in names(c, "mnt")
        assert c.get("/api/files", params={"path": "mnt/jeu"}).status_code == 403


# ---------- administrateur : écriture ----------

def test_admin_write_in_home_and_protected_zones(admin, host):
    assert admin.get("/api/files", params={"path": "home/badyss"}).json()["writable"] is True
    assert admin.get("/api/files", params={"path": "etc"}).json()["writable"] is False
    r = admin.put("/api/files/upload", params={"path": "home/badyss", "name": "new.txt"}, content=b"salut")
    assert r.status_code == 200 and (host / "home/badyss/new.txt").read_bytes() == b"salut"
    assert admin.put("/api/files/upload", params={"path": "etc", "name": "pwn"}, content=b"x").status_code == 403
    assert not (host / "etc/pwn").exists()
    assert admin.post("/api/files/mkdir", json={"path": "etc", "name": "d"}).status_code == 403
    assert admin.put("/api/files/upload", params={"path": "home/badyss", "name": ".env"}, content=b"x").status_code == 403


def test_host_write_off_by_default(host):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", files_root=str(host / "srv/partage"),
                 admin_password="pw", files_host_root=str(host))
    with TestClient(create_app(s, docker=DockerClient(BASE), poll=False)) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert c.get("/api/files", params={"path": "home/badyss"}).json()["writable"] is False
        assert c.post("/api/files/mkdir", json={"path": "home/badyss", "name": "d"}).status_code == 403


def test_mkdir_rename_delete_flow(admin, host):
    assert admin.post("/api/files/mkdir", json={"path": "home/badyss", "name": "docs"}).status_code == 201
    assert admin.post("/api/files/mkdir", json={"path": "home/badyss", "name": "docs"}).status_code == 409
    assert admin.post("/api/files/mkdir", json={"path": "home/badyss", "name": "../x"}).status_code == 400
    assert admin.post("/api/files/rename", json={"path": "home/badyss/docs", "name": "papiers"}).status_code == 200
    assert (host / "home/badyss/papiers").is_dir()
    assert admin.post("/api/files/rename", json={"path": "home/badyss/papiers", "name": "notes.txt"}).status_code == 409
    assert admin.post("/api/files/rename", json={"path": "home/badyss/notes.txt", "name": ".env"}).status_code == 403
    # suppression : confirmation obligatoire
    assert admin.post("/api/files/delete", json={"path": "home/badyss/notes.txt"}).status_code == 409
    assert (host / "home/badyss/notes.txt").exists()
    assert admin.post("/api/files/delete", json={"path": "home/badyss/notes.txt", "confirm": True}).status_code == 200
    assert not (host / "home/badyss/notes.txt").exists()


def test_delete_directory_needs_recursive(admin, host):
    r = admin.post("/api/files/delete", json={"path": "home/badyss/projets", "confirm": True})
    assert r.status_code == 409 and (host / "home/badyss/projets/a.txt").exists()
    assert admin.post("/api/files/delete", json={"path": "home/badyss/projets", "confirm": True, "recursive": True}).status_code == 200
    assert not (host / "home/badyss/projets").exists()


@pytest.mark.parametrize("path", ["home", "home/badyss", "srv", "srv/partage", "etc/hostname", "", "proc/1"])
def test_delete_and_rename_refused_on_structure(admin, host, path):
    assert admin.post("/api/files/delete", json={"path": path, "confirm": True, "recursive": True}).status_code in (403, 404)
    assert admin.post("/api/files/rename", json={"path": path, "name": "autre"}).status_code in (403, 404)
    assert (host / "home/badyss").exists() and (host / "etc/shadow").exists()


def test_writes_are_audited(admin):
    admin.post("/api/files/mkdir", json={"path": "home/badyss", "name": "docs"})
    admin.post("/api/files/mkdir", json={"path": "etc", "name": "x"})
    entries = admin.get("/api/audit").json()["entries"]
    assert any(e["action"] == "mkdir" and e["outcome"] == "ok" and e["actor"] == "admin" for e in entries)
    assert any(e["action"] == "mkdir" and e["outcome"] == "refused" for e in entries)


def test_logout_removes_admin_scope(admin):
    assert "etc" in names(admin)
    admin.post("/api/auth/logout")
    assert "etc" not in names(admin) and admin.get("/api/files").json()["scope"] == "share"


def test_move_flow(admin, host):
    assert admin.post("/api/files/move", json={"path": "home/badyss/notes.txt", "dest": "home/badyss/projets"}).status_code == 200
    assert (host / "home/badyss/projets/notes.txt").read_text() == "bonjour" and not (host / "home/badyss/notes.txt").exists()
    # un dossier se déplace avec son contenu
    assert admin.post("/api/files/mkdir", json={"path": "home/badyss", "name": "cible"}).status_code == 201
    assert admin.post("/api/files/move", json={"path": "home/badyss/projets", "dest": "home/badyss/cible"}).status_code == 200
    assert (host / "home/badyss/cible/projets/a.txt").exists()


def test_move_refusals(admin, host):
    mv = lambda p, d: admin.post("/api/files/move", json={"path": p, "dest": d})
    assert mv("home/badyss/projets", "home/badyss/projets").status_code == 400     # dans lui-même
    assert mv("home/badyss", "home/badyss/projets").status_code in (400, 403)       # structure / dans son descendant
    assert mv("home/badyss/notes.txt", "home/badyss").status_code == 400            # déjà là
    assert mv("home/badyss/notes.txt", "home/badyss/absent").status_code == 404
    assert mv("home/badyss/notes.txt", "home/badyss/notes.txt").status_code in (400, 404)
    (host / "home/badyss/projets/notes.txt").write_text("autre")
    assert mv("home/badyss/notes.txt", "home/badyss/projets").status_code == 409    # pas d'écrasement
    assert (host / "home/badyss/projets/notes.txt").read_text() == "autre"
    assert mv("home/badyss/notes.txt", "home/badyss/.ssh").status_code == 403       # zone protégée
    assert mv("etc/hostname", "home/badyss").status_code == 403                     # source en zone protégée
    assert mv("home/badyss/notes.txt", "etc").status_code == 403
    assert (host / "home/badyss/notes.txt").exists() and (host / "etc/hostname").exists()


def test_move_guest_refused(guest, host):
    assert guest.post("/api/files/move", json={"path": "jeu.txt", "dest": "rendus"}).status_code == 403
    assert (host / "srv/partage/jeu.txt").exists()


# ---- Archives, copie, nouveau fichier, recherche ----
import io
import zipfile


def zip_names(path):
    with zipfile.ZipFile(path) as z:
        return sorted(z.namelist())


def test_compress_folder_skips_secrets(admin, host):
    (host / "home/badyss/projets/vide").mkdir()
    (host / "home/badyss/projets/.env").write_text("SECRET=1")
    (host / "home/badyss/projets/id_rsa").write_text("cle")
    r = admin.post("/api/files/compress", json={"paths": ["home/badyss/projets"]})
    assert r.status_code == 201 and r.json()["name"] == "projets.zip"
    names = zip_names(host / "home/badyss/projets.zip")
    assert "projets/a.txt" in names and "projets/vide/" in names
    assert not any(".env" in n or "id_rsa" in n for n in names)
    # nom pris : « (1) »
    assert admin.post("/api/files/compress", json={"paths": ["home/badyss/projets"]}).json()["name"] == "projets (1).zip"


def test_compress_selection_and_errors(admin, host):
    r = admin.post("/api/files/compress", json={"paths": ["home/badyss/notes.txt", "home/badyss/projets"], "name": "lot"})
    assert r.status_code == 201 and r.json()["name"] == "lot.zip"
    assert {"notes.txt", "projets/a.txt"} <= set(zip_names(host / "home/badyss/lot.zip"))
    assert admin.post("/api/files/compress", json={"paths": []}).status_code == 400
    assert admin.post("/api/files/compress", json={"paths": ["home/badyss/notes.txt", "etc/hostname"]}).status_code == 400  # dossiers différents
    assert admin.post("/api/files/compress", json={"paths": ["etc/hostname"]}).status_code == 403  # zone protégée en écriture
    assert admin.post("/api/files/compress", json={"paths": ["home/badyss/.ssh"]}).status_code == 403  # secret


def test_compress_skips_symlinks(admin, host):
    try:
        os.symlink(host / "etc/shadow", host / "home/badyss/projets/lien")
    except OSError:
        pytest.skip("liens symboliques indisponibles (Windows)")
    admin.post("/api/files/compress", json={"paths": ["home/badyss/projets"]})
    assert "projets/lien" not in zip_names(host / "home/badyss/projets.zip")


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)


def test_extract_ok_and_zip_slip(admin, host):
    make_zip(host / "home/badyss/pack.zip", {"a/b.txt": "salut", "../evil.txt": "x", "/abs.txt": "x", "c\\d.txt": "x", ".env": "TOKEN=1", "ok.txt": "ok"})
    r = admin.post("/api/files/extract", json={"path": "home/badyss/pack.zip"})
    assert r.status_code == 201 and r.json()["name"] == "pack" and r.json()["skipped"] >= 2
    out = host / "home/badyss/pack"
    assert (out / "a/b.txt").read_text() == "salut" and (out / "ok.txt").exists()
    assert not (host / "home/badyss/evil.txt").exists() and not (host / "abs.txt").exists() and not (out / ".env").exists()
    assert admin.post("/api/files/extract", json={"path": "home/badyss/pack.zip"}).json()["name"] == "pack (1)"


def test_extract_refuses_symlink_members_and_bad_archives(admin, host):
    with zipfile.ZipFile(host / "home/badyss/ln.zip", "w") as z:
        info = zipfile.ZipInfo("lien")
        info.external_attr = (0o120777 << 16)
        z.writestr(info, "/etc/shadow")
    r = admin.post("/api/files/extract", json={"path": "home/badyss/ln.zip"})
    assert r.status_code == 201 and not os.path.lexists(host / "home/badyss/ln/lien")
    (host / "home/badyss/faux.zip").write_text("pas un zip")
    assert admin.post("/api/files/extract", json={"path": "home/badyss/faux.zip"}).status_code == 400
    assert not (host / "home/badyss/faux").exists()
    assert admin.post("/api/files/extract", json={"path": "home/badyss/notes.txt"}).status_code == 400


def test_extract_limit_cleans_up(admin, host, monkeypatch):
    import app.files as f
    monkeypatch.setattr(f, "ZIP_MAX_BYTES", 10)
    make_zip(host / "home/badyss/gros.zip", {"x.txt": "a" * 100})
    assert admin.post("/api/files/extract", json={"path": "home/badyss/gros.zip"}).status_code == 413
    assert not (host / "home/badyss/gros").exists()
    assert admin.post("/api/files/compress", json={"paths": ["home/badyss/notes.txt", "home/badyss/projets"]}).status_code in (201, 413)


def test_copy_file_and_folder(admin, host):
    assert admin.post("/api/files/copy", json={"path": "home/badyss/notes.txt", "dest": "home/badyss"}).json()["name"] == "notes (1).txt"
    assert (host / "home/badyss/notes.txt").exists() and (host / "home/badyss/notes (1).txt").read_text() == "bonjour"
    (host / "home/badyss/projets/.env").write_text("S=1")
    assert admin.post("/api/files/copy", json={"path": "home/badyss/projets", "dest": "home/badyss"}).json()["name"] == "projets (1)"
    assert (host / "home/badyss/projets (1)/a.txt").exists() and not (host / "home/badyss/projets (1)/.env").exists()


def test_copy_refusals(admin, host):
    cp = lambda p, d: admin.post("/api/files/copy", json={"path": p, "dest": d})
    assert cp("home/badyss/projets", "home/badyss/projets").status_code == 400  # dans lui-même
    assert cp("home/badyss/notes.txt", "etc").status_code == 403  # destination protégée
    assert cp("home/badyss/notes.txt", "home/badyss/absent").status_code == 404
    assert cp("etc/shadow", "home/badyss").status_code == 403  # secret : jamais copié


def test_newfile(admin, host):
    assert admin.post("/api/files/newfile", json={"path": "home/badyss", "name": "idee.txt"}).status_code == 201
    assert (host / "home/badyss/idee.txt").read_text() == ""
    assert admin.post("/api/files/newfile", json={"path": "home/badyss", "name": "idee.txt"}).status_code == 409
    assert admin.post("/api/files/newfile", json={"path": "home/badyss", "name": "../x"}).status_code == 400
    assert admin.post("/api/files/newfile", json={"path": "home/badyss", "name": ".env"}).status_code == 403
    assert admin.post("/api/files/newfile", json={"path": "etc", "name": "x"}).status_code == 403


def test_search_recursive_hides_secrets(admin, host):
    (host / "home/badyss/projets/notes-projet.txt").write_text("x")
    (host / "home/badyss/.ssh/notes-secretes").write_text("x")
    r = admin.get("/api/files/search", params={"path": "home/badyss", "q": "NOTES"}).json()
    found = {(x["parent"], x["name"]) for x in r["results"]}
    assert ("home/badyss", "notes.txt") in found and ("home/badyss/projets", "notes-projet.txt") in found
    assert not any(".ssh" in p for p, _ in found) and r["truncated"] is False
    assert admin.get("/api/files/search", params={"path": "home/badyss", "q": ""}).status_code == 400
    assert admin.get("/api/files/search", params={"path": "home/badyss/absent", "q": "a"}).status_code == 404


def test_download_zip_folder(admin, host):
    r = admin.get("/api/files/download-zip", params={"path": "home/badyss/projets"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "projets.zip" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert "projets/a.txt" in z.namelist()


def test_archive_routes_refused_for_guest(guest, host):
    assert guest.post("/api/files/compress", json={"paths": ["jeu.txt"]}).status_code == 403
    assert guest.post("/api/files/copy", json={"path": "jeu.txt", "dest": "rendus"}).status_code == 403
    assert guest.post("/api/files/newfile", json={"path": "", "name": "x.txt"}).status_code == 403
    assert not (host / "srv/partage/jeu.zip").exists()
    r = guest.get("/api/files/search", params={"q": "jeu"})
    assert r.status_code == 200 and any(x["name"] == "jeu.txt" for x in r.json()["results"])


def test_sensitive_routes_need_admin_once_login_exists(guest):
    """Terminal, Claude, Docker, Centre d'apps, Traefik : 403 pour un invité, ouverts à l'administrateur."""
    for method, path in [("get", "/api/terminal/sessions"), ("post", "/api/terminal/sessions"), ("get", "/api/claude/sessions"),
                         ("get", "/api/claude/permissions"), ("get", "/api/agent/status"), ("post", "/api/store/x/install"),
                         ("get", "/api/traefik"), ("post", "/api/services/web/start")]:
        assert getattr(guest, method)(path).status_code == 403, path
    assert guest.get("/api/store").status_code != 403           # liste des apps : lanceur des invités
    assert guest.post("/api/hook/permission", json={}).status_code != 403  # jeton du hook, pas la session
    with pytest.raises(Exception):
        with guest.websocket_connect("/api/terminal/main/ws"):
            pass
    assert guest.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200
    assert guest.get("/api/terminal/sessions").status_code == 200
