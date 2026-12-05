"""Espace disque (WinDirStat) : tailles cumulées, plus gros fichiers, secrets jamais nommés, portées."""
from app.files import FileStore
from app.usage import scan

from .test_auth_files import guest, host  # noqa: F401 — fixtures


def test_scan_sums_folders_and_hides_secrets(tmp_path):
    (tmp_path / "home/u/.ssh").mkdir(parents=True)
    (tmp_path / "home/u/gros.bin").write_bytes(b"x" * 5000)
    (tmp_path / "home/u/petit.txt").write_bytes(b"x" * 10)
    (tmp_path / "home/u/.ssh/id_ed25519").write_bytes(b"k" * 9000)
    (tmp_path / "home/u/.env").write_bytes(b"s" * 8000)
    (tmp_path / "proc/1").mkdir(parents=True)
    (tmp_path / "proc/1/mem").write_bytes(b"p" * 99999)
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/hostname").write_bytes(b"h" * 20)
    r = scan(FileStore(str(tmp_path), host=True), "")
    sizes = {c["name"]: c["size"] for c in r["children"]}
    assert "proc" not in sizes                           # zone invisible
    assert sizes["home"] == 5000 + 10 + 8000              # .env compté, .ssh (dossier secret) non parcouru
    assert [c["name"] for c in r["children"]] == ["home", "etc"]  # du plus gros au plus petit
    names = [f["name"] for f in r["largest"]]
    assert names[0] == "gros.bin" and ".env" not in names and "id_ed25519" not in names
    assert r["files"] == 4 and not r["partial"] and r["parent"] is None
    sub = scan(FileStore(str(tmp_path), host=True), "home/u")
    assert sub["parent"] == "home" and sub["largest"][0]["path"] == "home/u/gros.bin"


def test_scan_stops_at_limit(tmp_path):
    for i in range(20):
        (tmp_path / f"f{i}").write_bytes(b"x")
    assert scan(FileStore(str(tmp_path)), "", limit=5)["partial"]


def test_api_uses_files_scope(guest):  # noqa: F811
    r = guest.get("/api/usage")
    assert r.status_code == 200 and r.json()["scope"] == "share"
    assert guest.get("/api/usage", params={"path": "../.."}).status_code == 403
    guest.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    d = guest.get("/api/usage").json()
    assert d["scope"] == "host" and "proc" not in [c["name"] for c in d["children"]]
    assert guest.get("/api/usage").json()["cached"] is True
    assert guest.get("/api/usage", params={"refresh": True}).json()["cached"] is False
