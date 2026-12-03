"""Corbeille et liens de partage."""
import io
import time
import zipfile

import pytest

from .test_auth_files import admin, guest, host, make  # noqa: F401 — mêmes fixtures que les tests de fichiers


@pytest.fixture
def adm(host, tmp_path):
    with make(host, trash_dir=str(tmp_path / "corbeille")) as c:
        assert c.post("/api/auth/login", json={"username": "admin", "password": "pw"}).status_code == 200
        yield c


@pytest.fixture
def gst(host, tmp_path):
    with make(host, trash_dir=str(tmp_path / "corbeille-invite")) as c:
        yield c


def trash(c, path):
    return c.post("/api/files/trash", json={"path": path})


# ---------------- corbeille ----------------
def test_trash_and_restore_file(adm, host):
    assert trash(adm, "home/badyss/notes.txt").status_code == 200
    assert not (host / "home/badyss/notes.txt").exists()
    items = adm.get("/api/trash").json()["items"]
    assert [i["orig"] for i in items] == ["home/badyss/notes.txt"] and items[0]["size"] == 7
    r = adm.post(f"/api/trash/{items[0]['id']}/restore")
    assert r.status_code == 200 and r.json()["path"] == "home/badyss/notes.txt"
    assert (host / "home/badyss/notes.txt").read_text() == "bonjour"
    assert adm.get("/api/trash").json()["items"] == []


def test_restore_never_overwrites_and_recreates_parent(adm, host):
    trash(adm, "home/badyss/notes.txt")
    (host / "home/badyss/notes.txt").write_text("nouveau")  # le nom a été repris entre-temps
    tid = adm.get("/api/trash").json()["items"][0]["id"]
    assert adm.post(f"/api/trash/{tid}/restore").json()["path"] == "home/badyss/notes (1).txt"
    assert (host / "home/badyss/notes.txt").read_text() == "nouveau"
    # un dossier supprimé avec son contenu revient entier, parent recréé si besoin
    trash(adm, "home/badyss/projets")
    assert not (host / "home/badyss/projets").exists()
    tid = adm.get("/api/trash").json()["items"][0]["id"]
    adm.post(f"/api/trash/{tid}/restore")
    assert (host / "home/badyss/projets/a.txt").read_text() == "a"


def test_trash_refusals(adm, host, gst):
    for p in ("home/badyss", "srv/partage", "etc/hostname", "home/badyss/.env", "home/badyss/.ssh"):
        assert trash(adm, p).status_code in (403, 404), p
    assert (host / "home/badyss/.env").exists() and (host / "etc/hostname").exists()
    assert trash(adm, "home/badyss/absent").status_code == 404
    assert trash(gst, "jeu.txt").status_code == 403 and (host / "srv/partage/jeu.txt").exists()
    assert gst.get("/api/trash").status_code == 403


def test_purge_and_empty_need_confirmation(adm, host):
    trash(adm, "home/badyss/notes.txt")
    trash(adm, "home/badyss/projets")
    items = adm.get("/api/trash").json()["items"]
    assert adm.post(f"/api/trash/{items[0]['id']}/purge", json={}).status_code == 409
    assert adm.post(f"/api/trash/{items[0]['id']}/purge", json={"confirm": True}).status_code == 200
    assert len(adm.get("/api/trash").json()["items"]) == 1
    assert adm.post("/api/trash/empty", json={}).status_code == 409
    assert adm.post("/api/trash/empty", json={"confirm": True}).json()["deleted"] == 1
    assert adm.get("/api/trash").json()["items"] == []
    assert adm.post("/api/trash/inconnu/restore").status_code == 404


def test_purge_old_items(adm, host):
    trash(adm, "home/badyss/notes.txt")
    t = adm.app.state.trash
    assert t.purge_old() == 0
    assert t.purge_old(now=time.time() + 31 * 86400) == 1
    assert adm.get("/api/trash").json()["items"] == []


def test_trash_is_audited(adm):
    trash(adm, "home/badyss/notes.txt")
    tid = adm.get("/api/trash").json()["items"][0]["id"]
    adm.post(f"/api/trash/{tid}/restore")
    actions = [e["action"] for e in adm.get("/api/audit").json()["entries"]]
    assert "trash" in actions and "restore" in actions


# ---------------- liens de partage ----------------
def share(c, path, **kw):
    return c.post("/api/shares", json={"path": path, **kw})


def test_share_file_download_and_limit(adm):
    r = share(adm, "home/badyss/notes.txt", max_downloads=2)
    assert r.status_code == 201
    tok = r.json()["token"]
    assert "pw" not in r.json() and r.json()["protected"] is False
    page = adm.get(f"/s/{tok}")
    assert page.status_code == 200 and "notes.txt" in page.text and "Télécharger" in page.text
    d = adm.get(f"/s/{tok}/download")
    assert d.status_code == 200 and d.content == b"bonjour" and "attachment" in d.headers["content-disposition"]
    assert d.headers["x-robots-tag"].startswith("noindex")
    assert adm.get(f"/s/{tok}/download").status_code == 200
    assert adm.get(f"/s/{tok}/download").status_code == 404  # limite atteinte
    assert adm.get("/api/shares").json()["items"][0]["exhausted"] is True


def test_share_is_public_without_session(host, tmp_path):
    with make(host, trash_dir=str(tmp_path / "t")) as c:
        c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        tok = share(c, "home/badyss/notes.txt").json()["token"]
        c.cookies.clear()  # visiteur sans compte
        assert c.get(f"/s/{tok}/download").content == b"bonjour"
        assert c.get("/api/shares").status_code == 403


def test_share_password_and_lockout(adm):
    tok = share(adm, "home/badyss/notes.txt", password="sesame").json()["token"]
    assert adm.get(f"/s/{tok}/download").status_code == 200 and "Mot de passe" in adm.get(f"/s/{tok}/download").text  # formulaire, pas le fichier
    bad = adm.post(f"/s/{tok}/download", content="password=nope", headers={"content-type": "application/x-www-form-urlencoded"})
    assert bad.status_code == 401 and "incorrect" in bad.text and b"bonjour" not in bad.content
    ok = adm.post(f"/s/{tok}/download", content="password=sesame", headers={"content-type": "application/x-www-form-urlencoded"})
    assert ok.status_code == 200 and ok.content == b"bonjour"
    for _ in range(5):
        adm.post(f"/s/{tok}/download", content="password=x", headers={"content-type": "application/x-www-form-urlencoded"})
    locked = adm.post(f"/s/{tok}/download", content="password=sesame", headers={"content-type": "application/x-www-form-urlencoded"})
    assert locked.status_code == 429  # même le bon mot de passe est refusé pendant le blocage


def test_share_expiry(adm):
    tok = share(adm, "home/badyss/notes.txt", hours=0.0001).json()["token"]
    time.sleep(0.5)
    assert adm.get(f"/s/{tok}").status_code == 404 and adm.get(f"/s/{tok}/download").status_code == 404


def test_share_folder_is_zipped_without_secrets(adm, host):
    (host / "home/badyss/projets/.env").write_text("S=1")
    tok = share(adm, "home/badyss/projets").json()["token"]
    d = adm.get(f"/s/{tok}/download")
    assert d.status_code == 200 and d.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(d.content)) as z:
        assert "projets/a.txt" in z.namelist() and not any(".env" in n for n in z.namelist())


def test_share_refusals(adm, gst, host):
    assert share(adm, "home/badyss/absent").status_code == 404
    assert share(adm, "").status_code == 404                       # jamais la racine
    assert share(adm, "home/badyss/.env").status_code == 403       # secret
    assert share(adm, "etc/shadow").status_code in (403, 404)
    assert share(adm, "home/badyss/notes.txt", hours=-1).status_code == 400
    assert share(adm, "home/badyss/notes.txt", max_downloads=0).status_code == 400
    assert share(gst, "jeu.txt").status_code == 403                # l'invité ne partage rien
    assert gst.get("/api/shares").status_code == 403
    assert adm.get("/s/inconnu").status_code == 404 and adm.get("/s/inconnu/download").status_code == 404


def test_share_revoke_and_deleted_target(adm, host):
    tok = share(adm, "home/badyss/notes.txt").json()["token"]
    assert adm.delete(f"/api/shares/{tok}").status_code == 200
    assert adm.get(f"/s/{tok}").status_code == 404 and adm.delete(f"/api/shares/{tok}").status_code == 404
    tok = share(adm, "home/badyss/notes.txt").json()["token"]
    (host / "home/badyss/notes.txt").unlink()
    assert adm.get(f"/s/{tok}/download").status_code == 404


def test_share_page_escapes_names(adm, host):
    (host / "home/badyss/a&b'c.txt").write_text("x")
    tok = share(adm, "home/badyss/a&b'c.txt").json()["token"]
    page = adm.get(f"/s/{tok}")
    assert "a&amp;b&#x27;c.txt" in page.text and "a&b'c" not in page.text
    assert "form-action 'self'" in page.headers["content-security-policy"] and "<script" not in page.text


def test_share_is_audited(adm):
    tok = share(adm, "home/badyss/notes.txt").json()["token"]
    adm.get(f"/s/{tok}/download")
    adm.delete(f"/api/shares/{tok}")
    actions = [e["action"] for e in adm.get("/api/audit").json()["entries"]]
    assert {"share", "share-download", "unshare"} <= set(actions)
