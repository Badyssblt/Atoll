import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.files import FileStore
from app.main import create_app
from app.netshare import NAME, NetShares, ShareError

from .conftest import BASE, container


@pytest.fixture
def host(tmp_path):
    root = tmp_path / "host"
    (root / "srv/partage/photos").mkdir(parents=True)
    (root / "srv/partage/.ssh").mkdir()
    (root / "etc").mkdir()
    return root


def make(host, tmp_path):
    return NetShares(str(tmp_path / "db.sqlite"), DockerClient(BASE), FileStore(str(host), host=True), "100.64.0.1")


def app_for(host, tmp_path, **kw):
    base = dict(docker_url=BASE, static_dir="/x", db_path=str(tmp_path / "app.sqlite"), files_host_root=str(host), store_bind_ip="100.64.0.1")
    return create_app(Settings(**{**base, **kw}), docker=DockerClient(BASE), poll=False)


def test_share_rules(host, tmp_path):
    ns = make(host, tmp_path)
    ns.set_user("alice", "motdepasse1")
    ns.save_share("photos", "/srv/partage/photos", True, False, ["alice"])
    assert ns.shares() == [{"name": "photos", "path": "/srv/partage/photos", "writable": True, "guest": False, "users": ["alice"]}]
    ns.save_share("public", "/srv/partage/photos", True, True, [])  # invité : lecture seule, jamais d'écriture
    assert next(s for s in ns.shares() if s["name"] == "public")["writable"] is False
    for path, status in (("/", 400), ("/etc", 403), ("/srv/partage/.ssh", 403), ("/srv/absent", 404), ("/srv/../etc", 400), ("/srv/a;b", 400)):
        with pytest.raises(ShareError) as e:
            ns.save_share("x", path, False, False, ["alice"])
        assert e.value.status == status, path
    with pytest.raises(ShareError):  # ni compte, ni invité : partage inutilisable
        ns.save_share("x", "/srv/partage/photos", False, False, [])
    with pytest.raises(ShareError):  # compte inconnu
        ns.save_share("x", "/srv/partage/photos", False, False, ["bob"])
    for bad in ("Root", "1a", "a b", "x" * 40):
        with pytest.raises(ShareError):
            ns.set_user(bad, "motdepasse1")
    with pytest.raises(ShareError):
        ns.set_user("bob", "court")


def test_removing_the_last_account_removes_the_share(host, tmp_path):
    ns = make(host, tmp_path)
    ns.set_user("alice", "motdepasse1")
    ns.set_user("bob", "motdepasse2")
    ns.save_share("photos", "/srv/partage/photos", False, False, ["alice", "bob"])
    ns.drop_user("bob")
    assert ns.shares()[0]["users"] == ["alice"]
    ns.drop_user("alice")
    assert ns.shares() == []


def test_container_body_is_locked_down(host, tmp_path):
    ns = make(host, tmp_path)
    ns.set_user("alice", "motdepasse1")
    ns.save_share("photos", "/srv/partage/photos", False, False, ["alice"])
    ns.save_share("rw", "/srv/partage/photos", True, False, ["alice"])
    b = ns.body()
    env = dict(e.split("=", 1) for e in b["Env"])
    assert env["ACCOUNT_alice"] == "motdepasse1" and "ACCOUNT_atoll" in env
    assert env["UID_alice"] == "20000" and env["UID_atoll"] != env["UID_alice"]  # pas de collision avec l'uid du propriétaire
    h = b["Labels"]["atoll.netshare.cfg"]
    assert ns.body()["Labels"]["atoll.netshare.cfg"] == h  # stable malgré le mot de passe aléatoire du propriétaire
    ns.set_user("alice", "autremotdepasse")
    assert ns.body()["Labels"]["atoll.netshare.cfg"] != h
    ns.set_user("alice", "motdepasse1")
    assert "read only = yes" in env["SAMBA_VOLUME_CONFIG_photos"] and "valid users = alice" in env["SAMBA_VOLUME_CONFIG_photos"]
    assert "veto files = /.aws/" in env["SAMBA_VOLUME_CONFIG_photos"] and ".ssh" in env["SAMBA_VOLUME_CONFIG_photos"]
    assert b["HostConfig"]["Binds"] == ["/srv/partage/photos:/shares/photos:ro", "/srv/partage/photos:/shares/rw"]
    assert b["HostConfig"]["PortBindings"]["445/tcp"] == [{"HostIp": "100.64.0.1", "HostPort": "445"}]  # VPN seulement
    assert b["HostConfig"]["Privileged"] is False
    ns.set_lan(True)
    assert ns.body()["HostConfig"]["PortBindings"]["445/tcp"][0]["HostIp"] == ""  # réseau local : choix explicite


async def test_apply_recreates_the_container(host, tmp_path, mock_docker):
    ns = make(host, tmp_path)
    ns.set_user("alice", "motdepasse1")
    ns.save_share("photos", "/srv/partage/photos", True, False, ["alice"])
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[container("o", NAME, state="running")]))
    calls = []
    mock_docker.post(url__regex=r".*/containers/\w+/(stop|start)").mock(side_effect=lambda r: calls.append(r.url.path) or httpx.Response(204))
    mock_docker.delete(url__regex=r".*/containers/\w+").mock(side_effect=lambda r: calls.append("DELETE") or httpx.Response(204))
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, text=""))
    mock_docker.post("/containers/create").mock(side_effect=lambda r: calls.append(("create", json.loads(r.content)["Image"])) or httpx.Response(201, json={"Id": "n" * 64}))
    await ns.apply()
    assert ns.job is None
    assert [c if isinstance(c, str) else c[0] for c in calls] == [f"/containers/{'o' * 64}/stop", "DELETE", "create", f"/containers/{'n' * 64}/start"]
    ns.drop_share("photos")  # plus de partage : l'ancien conteneur est retiré, aucun nouveau
    calls.clear()
    await ns.apply()
    assert [c for c in calls if isinstance(c, tuple)] == []


def test_api_is_admin_only_audited_and_validated(host, tmp_path, mock_docker):
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    with TestClient(app_for(host, tmp_path)) as c:
        v = c.get("/api/netshare").json()
        assert v["enabled"] is True and v["state"] == "absent" and v["shares"] == [] and v["lan"] is False
        assert c.put("/api/netshare/users", json={"name": "alice", "password": "motdepasse1"}).status_code == 200
        assert "motdepasse1" not in json.dumps(c.get("/api/netshare").json())  # jamais renvoyé
        r = c.put("/api/netshare/shares", json={"name": "photos", "path": "/srv/partage/photos", "writable": True, "users": ["alice"]})
        assert r.status_code == 200
        assert c.put("/api/netshare/shares", json={"name": "x", "path": "/etc", "users": ["alice"]}).status_code == 403
        v = c.get("/api/netshare").json()
        assert v["shares"][0]["windows"] == "\\\\100.64.0.1\\photos" and v["shares"][0]["mac"] == "smb://100.64.0.1/photos"
        assert c.delete("/api/netshare/shares/photos").status_code == 409  # confirmation obligatoire
        assert c.request("DELETE", "/api/netshare/shares/photos", json={"confirm": True}).status_code == 200
        entries = c.get("/api/audit").json()["entries"]
        assert {e["action"] for e in entries} >= {"netshare-user", "netshare-share", "netshare-unshare"}
        assert "motdepasse1" not in json.dumps(entries)


def test_read_only_and_no_host_disk(host, tmp_path):
    with TestClient(app_for(host, tmp_path, read_only=True)) as c:
        assert c.put("/api/netshare/users", json={"name": "alice", "password": "motdepasse1"}).status_code == 403
    with TestClient(app_for(host, tmp_path, files_host_root="")) as c:
        assert c.get("/api/netshare").json()["enabled"] is False
        assert c.put("/api/netshare/users", json={"name": "alice", "password": "motdepasse1"}).status_code == 409


async def test_sync_recreates_only_when_the_container_does_not_match(host, tmp_path, mock_docker):
    ns = make(host, tmp_path)
    ns.set_user("alice", "motdepasse1")
    ns.save_share("photos", "/srv/partage/photos", True, False, ["alice"])
    cfg = ns.body()["Labels"]["atoll.netshare.cfg"]
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[container("o", NAME, labels={"atoll.netshare.cfg": cfg})]))
    await ns.sync()
    assert not ns._tasks  # à jour : rien à faire
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[container("o", NAME, labels={"atoll.netshare.cfg": "ancienne"})]))
    ns._tried = None
    await ns.sync()
    assert len(ns._tasks) == 1  # ancienne configuration : recréé
    await ns.sync()
    assert len(ns._tasks) == 1  # une seule tentative par configuration
