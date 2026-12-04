import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.store import LABEL, container_body, free_port, load_catalog

from .conftest import BASE, container

CATALOG = load_catalog(Settings().store_catalog)
KUMA = CATALOG["uptime-kuma"]


def settings(**kw):
    base = dict(docker_url=BASE, static_dir="/x", db_path=":memory:", store_data_root="/srv/apps", store_bind_ip="100.64.0.1")
    return Settings(**{**base, **kw})


def app_for(**kw):
    return create_app(settings(**kw), docker=DockerClient(BASE), poll=False)


def listing(mock, items):
    mock.get("/containers/json").mock(return_value=httpx.Response(200, json=items))
    mock.get(url__regex=r".*/containers/\w+/(json|stats)").mock(return_value=httpx.Response(200, json={}))


def audit(c):
    return c.get("/api/audit").json()["entries"]


def test_catalog_is_valid_and_safe():
    assert len(CATALOG) >= 5
    for a in CATALOG.values():
        body = container_body(a, {p["container"]: p["default"] for p in a["ports"]}, a["id"], "/srv/apps", "100.64.0.1")
        hc = body["HostConfig"]
        assert hc["Privileged"] is False and "no-new-privileges:true" in hc["SecurityOpt"]
        assert not {"CapAdd", "NetworkMode", "Devices", "PidMode"} & hc.keys()  # sans réseau demandé : jamais de NetworkMode
        # dossiers de données sous le dossier de l'app, ou volume Docker nommé en lecture seule (Traefik)
        assert all(b.startswith(f"/srv/apps/{a['id']}/") or (b.endswith(":ro") and not b.startswith("/")) for b in hc["Binds"])
        assert not any("docker.sock" in b for b in hc["Binds"])
        assert all(x[0]["HostIp"] == "100.64.0.1" for x in hc["PortBindings"].values())
        assert body["Labels"][LABEL] == a["id"]


def test_bad_catalog_rejected(tmp_path):
    bad = [{**KUMA, "volumes": [{"container": "/data", "sub": "../../etc"}]}]
    (tmp_path / "c.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(AssertionError):
        load_catalog(tmp_path / "c.json")


def test_free_port():
    assert free_port(3001, {3001, 3002}) == 3003 and free_port(80, set()) == 80


def test_view_marks_installed_and_suggests_free_ports(mock_docker):
    listing(mock_docker, [
        container("a", "uptime-kuma-perso", ports=[{"PublicPort": 8096}]),
        container("b", "uptime-kuma", labels={LABEL: "uptime-kuma"}, ports=[{"PublicPort": 3001}]),
    ])
    with TestClient(app_for()) as c:
        r = c.get("/api/store").json()
        by = {a["id"]: a for a in r["apps"]}
        assert r["enabled"] is True
        assert by["uptime-kuma"]["installed"]["state"] == "running" and by["uptime-kuma"]["web_port"] == 3001
        assert by["jellyfin"]["installed"] is None and by["jellyfin"]["ports"][0]["suggested"] == 8097
        assert by["uptime-kuma"]["frame_port"] is None  # relais désactivé par défaut


def test_view_publishes_frame_ports(mock_docker, tmp_path):
    listing(mock_docker, [container("b", "uptime-kuma", labels={LABEL: "uptime-kuma"}, ports=[{"PublicPort": 3001}])])
    with TestClient(app_for(db_path=str(tmp_path / "h.db"), frame_offset=10000)) as c:
        by = {a["id"]: a for a in c.get("/api/store").json()["apps"]}
    assert by["uptime-kuma"]["frame_port"] == 13001 and by["jellyfin"]["frame_port"] is None
    assert json.loads((tmp_path / "frames.json").read_text()) == [3001]


async def test_install_pulls_creates_starts_and_audits(mock_docker):
    listing(mock_docker, [])
    pull = mock_docker.post("/images/create").mock(return_value=httpx.Response(
        200, content=b'{"status":"Pulling from louislam/uptime-kuma"}\n{"status":"Download complete"}\n'))
    create = mock_docker.post("/containers/create").mock(return_value=httpx.Response(201, json={"Id": "f" * 64}))
    start = mock_docker.post(f"/containers/{'f' * 64}/start").mock(return_value=httpx.Response(204))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/store/uptime-kuma/install", json={"ports": {"3001": 3005}, "folder": "kuma"})
            assert r.status_code == 202
            for _ in range(100):
                if not app.state.store.jobs:
                    break
                await asyncio.sleep(0.01)
            assert start.called and pull.calls[0].request.url.params["fromImage"] == "louislam/uptime-kuma"
            assert pull.calls[0].request.url.params["tag"] == "1"
            body = json.loads(create.calls[0].request.content)
            assert create.calls[0].request.url.params["name"] == "uptime-kuma"
            assert body["HostConfig"]["PortBindings"] == {"3001/tcp": [{"HostIp": "100.64.0.1", "HostPort": "3005"}]}
            assert body["HostConfig"]["Binds"] == ["/srv/apps/kuma/data:/app/data"]
            a = (await c.get("/api/audit")).json()["entries"][0]
            assert a["action"] == "app-install" and a["outcome"] == "ok"


async def test_install_failure_is_reported(mock_docker):
    listing(mock_docker, [])
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"error":"manifest unknown"}\n'))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/store/jellyfin/install", json={})
            for _ in range(100):
                if app.state.store.jobs.get("jellyfin", {}).get("state") == "error":
                    break
                await asyncio.sleep(0.01)
            job = app.state.store.jobs["jellyfin"]
            assert job["error"] == "manifest unknown"
            assert (await c.get("/api/audit")).json()["entries"][0]["outcome"] == "failed"


@pytest.mark.parametrize("body,status", [
    ({"ports": {"3001": 80}}, 400), ({"ports": {"3001": 70000}}, 400), ({"ports": {"3001": "abc"}}, 422),
    ({"ports": {"3001": 8080}}, 409), ({"folder": "../etc"}, 400), ({"folder": "a/b"}, 400), ({"folder": "Majuscule"}, 400),
])
def test_install_input_refused(mock_docker, body, status):
    listing(mock_docker, [container("a", "x", ports=[{"PublicPort": 8080}])])
    create = mock_docker.post("/containers/create")
    with TestClient(app_for()) as c:
        assert c.post("/api/store/uptime-kuma/install", json=body).status_code == status
        assert not create.called


def test_install_unknown_app_already_installed_disabled_readonly(mock_docker):
    listing(mock_docker, [container("b", "uptime-kuma", labels={LABEL: "uptime-kuma"})])
    with TestClient(app_for()) as c:
        assert c.post("/api/store/nginx-libre/install", json={}).status_code == 404
        assert c.post("/api/store/uptime-kuma/install", json={}).status_code == 409
    with TestClient(app_for(store_bind_ip="")) as c:
        assert c.get("/api/store").json()["enabled"] is False
        assert c.post("/api/store/jellyfin/install", json={}).status_code == 403
    with TestClient(app_for(read_only=True)) as c:
        assert c.post("/api/store/jellyfin/install", json={}).status_code == 403
        assert audit(c)[0]["outcome"] == "refused"


def test_uninstall_needs_confirmation_and_only_touches_store_apps(mock_docker):
    listing(mock_docker, [
        container("b", "uptime-kuma", labels={LABEL: "uptime-kuma"}),
        container("c", "jellyfin"),  # installé à la main : jamais touché
    ])
    stop = mock_docker.post(f"/containers/{'b' * 12}/stop").mock(return_value=httpx.Response(204))
    rm = mock_docker.delete(f"/containers/{'b' * 12}").mock(return_value=httpx.Response(204))
    rm_other = mock_docker.delete(url__regex=r".*/containers/c+$")
    with TestClient(app_for()) as c:
        assert c.post("/api/store/uptime-kuma/uninstall").status_code == 409
        assert not rm.called
        assert c.post("/api/store/jellyfin/uninstall", json={"confirm": True}).status_code == 404
        assert not rm_other.called
        assert c.post("/api/store/uptime-kuma/uninstall", json={"confirm": True}).json() == {"removed": True}
        assert stop.called and rm.called
        assert audit(c)[0]["action"] == "app-uninstall" and "données conservées" in audit(c)[0]["detail"]


# ---------- ports UDP, ports imposés, commande ----------

def test_catalog_is_big_enough_and_ports_do_not_collide():
    assert len(CATALOG) >= 40
    seen: dict[int, str] = {}
    for a in CATALOG.values():
        for p in a["ports"]:
            if p.get("fixed"):  # imposé par le protocole (DNS 53, RustDesk…) : deux apps peuvent le viser, le 409 à l'installation les départage
                continue
            assert p["default"] not in seen, f"{a['id']} et {seen[p['default']]} veulent le port {p['default']}"
            seen[p["default"]] = a["id"]
        assert a["summary"] and a["category"] and a["image"]


def test_udp_ports_are_published_on_both_protocols():
    body = container_body(CATALOG["rustdesk-server"], {p["container"]: p["default"] for p in CATALOG["rustdesk-server"]["ports"]},
                          "rustdesk-server", "/srv/apps", "100.64.0.1")
    pb = body["HostConfig"]["PortBindings"]
    assert {"21116/tcp", "21116/udp", "21115/tcp", "21117/tcp"} <= pb.keys() and "21115/udp" not in pb
    assert pb["21116/udp"][0]["HostPort"] == "21116" and set(body["ExposedPorts"]) == set(pb)


def test_command_is_passed_through():
    assert container_body(CATALOG["ntfy"], {80: 8091}, "ntfy", "/srv/apps", "100.64.0.1")["Cmd"] == ["serve"]
    assert "Cmd" not in container_body(KUMA, {3001: 3001}, "k", "/srv/apps", "100.64.0.1")


def test_fixed_ports_ignore_user_choice_and_report_conflicts(mock_docker):
    app = app_for()
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    with TestClient(app) as c:
        view = {a["id"]: a for a in c.get("/api/store").json()["apps"]}["rustdesk-server"]
        assert all(p["fixed"] and p["suggested"] == p["default"] for p in view["ports"]) and view["note"]
        # un port « imposé » ne peut pas être détourné : la valeur envoyée est ignorée, 21115 reste 21115
        mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[
            container("a", "autre", ports=[{"PublicPort": 21116, "Type": "tcp"}])]))
        r = c.post("/api/store/rustdesk-server/install", json={"ports": {"21116": 30000}})
        assert r.status_code == 409 and "21116" in r.json()["detail"]


TRAEFIK = CATALOG["traefik"]


def test_network_is_opt_in_and_dedicated():
    ports = {p["container"]: p["default"] for p in TRAEFIK["ports"]}
    assert container_body(TRAEFIK, ports, "t", "/srv/apps", "100.64.0.1", "atoll-apps")["HostConfig"]["NetworkMode"] == "atoll-apps"
    assert "NetworkMode" not in container_body(TRAEFIK, ports, "t", "/srv/apps", "100.64.0.1")["HostConfig"]
    # une app qui ne le demande pas ne rejoint jamais ce réseau, même s'il est configuré
    assert "NetworkMode" not in container_body(KUMA, {3001: 3001}, "k", "/srv/apps", "100.64.0.1", "atoll-apps")["HostConfig"]
    assert [a["id"] for a in CATALOG.values() if a.get("network")] == ["traefik"]


def test_traefik_is_safe_and_reads_docker_through_the_readonly_proxy():
    body = container_body(TRAEFIK, {p["container"]: p["default"] for p in TRAEFIK["ports"]}, "traefik", "/srv/apps", "100.64.0.1", "atoll-apps")
    assert not any("docker.sock" in b for b in body["HostConfig"]["Binds"])
    cmd = body["Cmd"]
    assert "--providers.docker.endpoint=tcp://docker-socket-proxy-ro:2375" in cmd
    assert "--providers.docker.exposedbydefault=false" in cmd and "--providers.docker.network=atoll-apps" in cmd
    # 80 et 443 de l'hôte restent libres : le centre d'apps ne publie que sur 1024-65535
    assert all(int(p["default"]) >= 1024 for p in TRAEFIK["ports"])


def test_network_app_refused_until_compose_creates_the_network(mock_docker):
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    with TestClient(app_for()) as c:  # STORE_NETWORK vide : ancien docker-compose.yml
        r = c.post("/api/store/traefik/install", json={})
        assert r.status_code == 409 and "atoll update" in r.json()["detail"]
        assert audit(c)[0]["outcome"] == "refused"


def test_dns_app_substitutes_domain_and_publishes_port_53_on_the_tailnet_ip_only():
    dns = CATALOG["dns-tailnet"]
    body = container_body(dns, {53: 53}, "dns", "/srv/apps", "100.64.0.1", "", "maison.lan")
    assert body["Cmd"][0] == "--address=/maison.lan/100.64.0.1"
    assert body["HostConfig"]["PortBindings"] == {"53/tcp": [{"HostIp": "100.64.0.1", "HostPort": "53"}],
                                                  "53/udp": [{"HostIp": "100.64.0.1", "HostPort": "53"}]}
    # seul un port imposé peut être sous 1024
    assert all(p.get("fixed") for a in CATALOG.values() for p in a["ports"] if p["default"] < 1024)


def test_dns_app_needs_a_domain_first(mock_docker, tmp_path):
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    with TestClient(app_for(db_path=str(tmp_path / "d.sqlite"), traefik_dir=str(tmp_path))) as c:
        r = c.post("/api/store/dns-tailnet/install", json={})
        assert r.status_code == 409 and "domaine" in r.json()["detail"]


def test_dns_apps_exclude_each_other_on_port_53(mock_docker):
    from .conftest import container
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[
        container("a", "dns-tailnet", labels={LABEL: "dns-tailnet"}, ports=[{"PublicPort": 53, "Type": "udp"}])]))
    with TestClient(app_for()) as c:
        r = c.post("/api/store/adguard-home/install", json={})
        assert r.status_code == 409 and "53" in r.json()["detail"]
