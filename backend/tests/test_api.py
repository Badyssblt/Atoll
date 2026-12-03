import httpx

from .conftest import container, inspect, stats


def setup(m):
    m.get("/containers/json").respond(json=[
        container("a", "forgejo", labels={"homelab.group": "Jeux et développement",
                                           "homelab.description": "Git"},
                  ports=[{"PublicPort": 3000}]),
        container("b", "minecraft-creatif", state="exited"),
        container("c", "ntfy", labels={"com.docker.compose.project": "notif"}),
    ])
    m.get(url__regex=r"/containers/a+/json").respond(json=inspect())
    m.get(url__regex=r"/containers/b+/json").respond(json=inspect())
    m.get(url__regex=r"/containers/c+/json").respond(json=inspect(health="unhealthy"))
    m.get(url__regex=r"/containers/[ac]+/stats").respond(json=stats())


def test_list_services(client, mock_docker):
    setup(mock_docker)
    r = client.get("/api/services")
    assert r.status_code == 200
    body = r.json()
    by = {s["name"]: s for s in body["services"]}
    assert by["forgejo"]["group"] == "Jeux et développement"
    assert by["forgejo"]["description"] == "Git"
    assert by["forgejo"]["cpu"] == 20.0 and by["forgejo"]["ports"] == [3000]
    assert by["minecraft-creatif"]["status"] == "stopped" and by["minecraft-creatif"]["cpu"] is None
    assert by["ntfy"]["status"] == "warning" and by["ntfy"]["group"] == "notif"
    assert body["totals"]["total"] == 3 and body["totals"]["running"] == 2
    assert body["totals"]["watch"] == ["ntfy"]


def test_docker_unreachable_gives_503(client, mock_docker):
    mock_docker.get("/containers/json").mock(side_effect=httpx.ConnectError("boom"))
    r = client.get("/api/services")
    assert r.status_code == 503


def test_only_get_requests_reach_docker(client, mock_docker):
    setup(mock_docker)
    client.get("/api/services")
    assert mock_docker.calls
    assert all(c.request.method == "GET" for c in mock_docker.calls)
    assert all(c.request.url.path.startswith("/containers/") for c in mock_docker.calls)


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}
