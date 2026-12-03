import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.files import FileStore
from app.main import create_app

from .conftest import BASE


@pytest.fixture
def share(tmp_path):
    root = tmp_path / "share"
    (root / "rendus").mkdir(parents=True)
    (root / "rendus/arbre.png").write_bytes(b"\x89PNG fake")
    (root / "notes.txt").write_bytes("bonjour\néèà".encode("utf-8"))
    (root / "Zebre.md").write_text("# z")
    (root / "data.bin").write_bytes(b"\x00\x01\x02binaire")
    (root / "logo.svg").write_text("<svg onload='alert(1)'/>")
    (tmp_path / "secret.txt").write_text("hors racine")
    return root


def app_for(share, **kw):
    s = Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", files_root=str(share), **kw)
    return create_app(s, docker=DockerClient(BASE), poll=False)


@pytest.fixture
def client(share):
    with TestClient(app_for(share)) as c:
        yield c


def test_listing_sorted_dirs_first(client):
    r = client.get("/api/files").json()
    assert r["path"] == "" and r["parent"] is None and r["writable"] is True
    names = [e["name"] for e in r["entries"]]
    assert names == ["rendus", "data.bin", "logo.svg", "notes.txt", "Zebre.md"]
    by = {e["name"]: e for e in r["entries"]}
    assert by["rendus"]["dir"] and by["notes.txt"]["preview"] == "text" and by["data.bin"]["preview"] is None
    assert by["logo.svg"]["preview"] is None  # le SVG n'est jamais prévisualisé


def test_subfolder_and_parent(client):
    r = client.get("/api/files?path=rendus").json()
    assert r["parent"] == "" and r["entries"][0]["preview"] == "image"


@pytest.mark.parametrize("path", ["../secret.txt", "..", "rendus/../../secret.txt", "/etc/passwd", "..%2Fsecret.txt"])
def test_traversal_refused_or_confined(client, path):
    for url in ("/api/files?path=", "/api/files/content?path=", "/api/files/text?path="):
        r = client.get(url + path)
        assert r.status_code in (403, 404), (url, path, r.status_code)
        assert "hors racine" not in r.text


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="pas de liens symboliques")
def test_symlink_escape_refused_and_hidden(share, client):
    try:
        os.symlink(share.parent / "secret.txt", share / "lien.txt")
    except OSError:
        pytest.skip("création de lien impossible (droits)")
    assert client.get("/api/files/text?path=lien.txt").status_code == 403
    assert "lien.txt" not in [e["name"] for e in client.get("/api/files").json()["entries"]]


def test_image_inline_with_safe_headers(client):
    r = client.get("/api/files/content?path=rendus/arbre.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["content-disposition"].startswith("inline")
    assert "sandbox" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"


def test_everything_else_is_an_attachment(client):
    for p in ("logo.svg", "notes.txt", "data.bin"):
        r = client.get(f"/api/files/content?path={p}")
        assert r.headers["content-disposition"].startswith("attachment"), p
        assert r.headers["content-type"] == "application/octet-stream"
    r = client.get("/api/files/content?path=rendus/arbre.png&download=1")
    assert r.headers["content-disposition"].startswith("attachment")


def test_text_preview_and_binary_refused(client):
    t = client.get("/api/files/text?path=notes.txt").json()
    assert t["text"] == "bonjour\néèà" and t["truncated"] is False
    assert client.get("/api/files/text?path=data.bin").status_code == 415
    assert client.get("/api/files/text?path=absent.txt").status_code == 404


def test_text_truncated(share, client):
    (share / "gros.log").write_bytes(b"x" * 300_000)
    t = client.get("/api/files/text?path=gros.log").json()
    assert t["truncated"] is True and len(t["text"]) == 200_000


def audit(c):
    return c.get("/api/audit").json()["entries"]


def test_upload_ok_audited_and_no_overwrite(share, client):
    r = client.put("/api/files/upload?path=rendus&name=photo.png", content=b"12345")
    assert r.json() == {"name": "photo.png", "size": 5}
    r = client.put("/api/files/upload?path=rendus&name=photo.png", content=b"abc")
    assert r.json()["name"] == "photo (1).png"
    assert (share / "rendus/photo.png").read_bytes() == b"12345"  # l'original est intact
    assert audit(client)[0]["action"] == "upload" and audit(client)[0]["outcome"] == "ok"
    assert audit(client)[0]["target"] == "rendus/photo (1).png"
    assert not list((share / "rendus").glob(".upload-*"))  # pas de reste temporaire


@pytest.mark.parametrize("name", ["", "..", ".", "a/b.txt", r"..\x", "x\x00y", "a" * 300])
def test_upload_bad_names(client, name):
    assert client.put("/api/files/upload", params={"path": "", "name": name}, content=b"x").status_code == 400


def test_upload_outside_root_refused(share, client):
    r = client.put("/api/files/upload?path=..&name=pwn.txt", content=b"x")
    assert r.status_code == 403 and not (share.parent / "pwn.txt").exists()


def test_upload_size_limit(share):
    with TestClient(app_for(share, max_upload_mb=1)) as c:
        r = c.put("/api/files/upload?path=&name=gros.bin", content=b"x" * (1024**2 + 1))
        assert r.status_code == 413
        assert not (share / "gros.bin").exists() and not list(share.glob(".upload-*"))
        assert audit(c)[0]["outcome"] == "refused"


@pytest.mark.parametrize("kw", [{"files_writable": False}, {"read_only": True}])
def test_upload_disabled(share, kw):
    with TestClient(app_for(share, **kw)) as c:
        assert c.get("/api/files").json()["writable"] is False
        assert c.put("/api/files/upload?path=&name=a.txt", content=b"x").status_code == 403
        assert not (share / "a.txt").exists()
        assert audit(c)[0]["outcome"] == "refused"


def test_no_delete_or_rename_routes(client):
    for method in ("delete", "post", "patch"):
        assert getattr(client, method)("/api/files?path=notes.txt").status_code in (404, 405)


def test_free_name_variants(tmp_path):
    s = FileStore(str(tmp_path))
    (tmp_path / ".bashrc").write_text("")
    (tmp_path / "noext").write_text("")
    assert s.free_name(tmp_path, ".bashrc") == ".bashrc (1)"
    assert s.free_name(tmp_path, "noext") == "noext (1)"
    assert s.free_name(tmp_path, "neuf.txt") == "neuf.txt"
