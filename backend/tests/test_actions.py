import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app

from .conftest import BASE, container, inspect, stats
from .test_api import setup


@pytest.fixture
def ready(client, mock_docker):
    setup(mock_docker)
    client.get("/api/services")  # remplit l'instantané
    return client


def audit(client):
    return client.get("/api/audit").json()["entries"]


def test_start_needs_no_confirmation_and_is_audited(ready, mock_docker):
    route = mock_docker.post("/containers/minecraft-creatif/start").respond(204)
    r = ready.post("/api/services/minecraft-creatif/start")
    assert r.status_code == 200 and route.called
    e = audit(ready)[0]
    assert (e["action"], e["target"], e["outcome"], e["actor"]) == ("start", "minecraft-creatif", "ok", "tailnet")


@pytest.mark.parametrize("action", ["stop", "restart"])
def test_destructive_needs_confirmation(ready, mock_docker, action):
    route = mock_docker.post(url__regex=rf"/containers/forgejo/{action}").respond(204)
    r = ready.post(f"/api/services/forgejo/{action}")
    assert r.status_code == 409 and not route.called
    assert audit(ready) == []  # rien n'a été tenté
    r = ready.post(f"/api/services/forgejo/{action}", json={"confirm": True})
    assert r.status_code == 200 and route.called
    assert audit(ready)[0]["action"] == action


def test_actor_comes_from_tailscale_header(ready, mock_docker):
    mock_docker.post("/containers/forgejo/restart").respond(204)
    ready.post("/api/services/forgejo/restart", json={"confirm": True},
               headers={"Tailscale-User-Login": "moi@example.com"})
    assert audit(ready)[0]["actor"] == "moi@example.com"


@pytest.mark.parametrize("action", ["kill", "rm", "exec", "pause"])
def test_unknown_actions_refused(ready, action):
    assert ready.post(f"/api/services/forgejo/{action}", json={"confirm": True}).status_code == 404


def test_unknown_service_404_and_no_docker_call(ready, mock_docker):
    route = mock_docker.post(url__regex=r"/containers/.*").respond(204)
    assert ready.post("/api/services/../start").status_code in (404, 405)
    assert ready.post("/api/services/inconnu/start").status_code == 404
    assert not route.called


def test_docker_failure_is_audited(ready, mock_docker):
    mock_docker.post("/containers/forgejo/restart").respond(500)
    r = ready.post("/api/services/forgejo/restart", json={"confirm": True})
    assert r.status_code == 502
    assert audit(ready)[0]["outcome"] == "failed"


def test_protected_service_cannot_be_stopped(mock_docker):
    setup(mock_docker)
    mock_docker.get("/containers/json").respond(json=[container("a", "homelab-ui")])
    app = create_app(Settings(docker_url=BASE, static_dir="/x", db_path=":memory:"), docker=DockerClient(BASE), poll=False)
    with TestClient(app) as c:
        c.get("/api/services")
        route = mock_docker.post(url__regex=r"/containers/.*").respond(204)
        r = c.post("/api/services/homelab-ui/stop", json={"confirm": True})
        assert r.status_code == 403 and not route.called
        assert c.get("/api/audit").json()["entries"][0]["outcome"] == "refused"


def test_read_only_mode_refuses_everything(mock_docker):
    setup(mock_docker)
    app = create_app(Settings(docker_url=BASE, static_dir="/x", db_path=":memory:", read_only=True),
                     docker=DockerClient(BASE), poll=False)
    with TestClient(app) as c:
        c.get("/api/services")
        route = mock_docker.post(url__regex=r"/containers/.*").respond(204)
        assert c.post("/api/services/forgejo/start").status_code == 403
        assert not route.called
        assert c.get("/api/config").json() == {"read_only": True}
