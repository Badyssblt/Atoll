import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.store import LABEL, ROLE, Secrets, container_body, free_port, load_catalog, sidecar_body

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
        sec = Secrets(":memory:").ensure(a["id"], a.get("secrets", []))
        body = container_body(a, {p["container"]: p["default"] for p in a["ports"]}, a["id"], "/srv/apps", "100.64.0.1", secrets=sec)
        hc = body["HostConfig"]
        assert hc["Privileged"] is False and "no-new-privileges:true" in hc["SecurityOpt"]
        assert not {"CapAdd", "Devices", "PidMode"} & hc.keys()
        # sans réseau demandé : jamais de NetworkMode ; une pile n'a que son réseau privé
        assert hc.get("NetworkMode", f"atoll-{a['id']}") == f"atoll-{a['id']}" and ("NetworkMode" in hc) == bool(a.get("sidecars"))
        for sc in a.get("sidecars", []):
            sb = sidecar_body(a, sc, a["id"], "/srv/apps", sec)
            assert sb["HostConfig"]["Privileged"] is False and sb["HostConfig"]["NetworkMode"] == f"atoll-{a['id']}"
            assert "PortBindings" not in sb["HostConfig"] and not any("docker.sock" in b for b in sb["HostConfig"]["Binds"])
            assert sb["Labels"][LABEL] == a["id"] and sb["Labels"][ROLE] == sc["name"]
            assert all(b.startswith(f"/srv/apps/{a['id']}/") for b in sb["HostConfig"]["Binds"])
        # dossiers de données sous le dossier de l'app, ou volume Docker nommé en lecture seule (Traefik)
        assert all(b.startswith(f"/srv/apps/{a['id']}/") or (b.endswith(":ro") and not b.startswith("/")) for b in hc["Binds"])
        assert not any("docker.sock" in b for b in hc["Binds"])
        assert all(x[0]["HostIp"] == "100.64.0.1" for x in hc["PortBindings"].values())
        assert body["Labels"][LABEL] == a["id"]


def test_user_key_runs_non_root_images_as_root_only_when_asked():
    sec = {"DB_PASSWORD": "x"}
    for sid, expected in (("grafana", "0"), ("n8n", "0"), ("immich", None), ("stirling-pdf", None)):
        body = container_body(CATALOG[sid], {p["container"]: p["default"] for p in CATALOG[sid]["ports"]}, sid, "/srv/apps", "100.64.0.1", secrets=sec)
        assert body.get("User") == expected
    assert CATALOG["paperless-ngx"]["sso"]["callback"].startswith("/accounts/oidc/")


def test_menus_du_catalogue(tmp_path):
    assert CATALOG["stirling-pdf"]["menus"]
    for chemin in ("http://evil.example/x", "//evil.example/x", "merge"):
        bad = [{**KUMA, "menus": [{"label": "Outils", "items": [{"label": "X", "path": chemin}]}]}]
        (tmp_path / "c.json").write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(AssertionError):
            load_catalog(tmp_path / "c.json")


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


# ---------- piles d'apps (Authentik : serveur + travailleur + base) ----------

AUTH = CATALOG["authentik"]


def stack_mocks(mock):
    mock.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    mock.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"ok"}\n'))
    net = mock.post("/networks/create").mock(return_value=httpx.Response(201, json={"Id": "n"}))
    ids = iter("abcdef")
    create = mock.post("/containers/create").mock(side_effect=lambda r: httpx.Response(201, json={"Id": next(ids) * 64}))
    start = mock.post(url__regex=r".*/containers/\w+/start").mock(return_value=httpx.Response(204))
    return net, create, start


async def wait_done(app):
    for _ in range(200):
        if not app.state.store.jobs:
            return
        await asyncio.sleep(0.01)


async def test_stack_install_creates_network_then_helpers_then_main(mock_docker, tmp_path):
    net, create, start = stack_mocks(mock_docker)
    app = app_for(db_path=str(tmp_path / "d.sqlite"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.post("/api/store/authentik/install", json={})).status_code == 202
            await wait_done(app)
            assert json.loads(net.calls[0].request.content)["Name"] == "atoll-authentik"
            names = [x.request.url.params["name"] for x in create.calls]
            assert names == ["authentik-db", "authentik-worker", "authentik"] and start.call_count == 3  # le principal en dernier
            db, worker, main = (json.loads(x.request.content) for x in create.calls)
            for b in (db, worker, main):
                assert b["HostConfig"]["NetworkMode"] == "atoll-authentik" and b["HostConfig"]["Privileged"] is False
            assert "PortBindings" not in db["HostConfig"] and "PortBindings" not in worker["HostConfig"]
            assert main["HostConfig"]["PortBindings"] == {"9000/tcp": [{"HostIp": "100.64.0.1", "HostPort": "9140"}]}
            assert main["Cmd"] == ["server"] and worker["Cmd"] == ["worker"] and "Cmd" not in db
            env = lambda b: dict(e.split("=", 1) for e in b["Env"])  # noqa: E731
            # le même mot de passe aléatoire des deux côtés, jamais l'espace réservé du catalogue
            pw = env(db)["POSTGRES_PASSWORD"]
            assert len(pw) >= 40 and "{secret" not in pw
            assert env(main)["AUTHENTIK_POSTGRESQL__PASSWORD"] == pw == env(worker)["AUTHENTIK_POSTGRESQL__PASSWORD"]
            assert env(main)["AUTHENTIK_SECRET_KEY"] == env(worker)["AUTHENTIK_SECRET_KEY"] != pw
            assert env(main)["AUTHENTIK_POSTGRESQL__HOST"] == "authentik-db"
            # le travailleur partage les dossiers du serveur ; la base a le sien
            assert worker["HostConfig"]["Binds"] == main["HostConfig"]["Binds"]
            assert db["HostConfig"]["Binds"] == ["/srv/apps/authentik/database:/var/lib/postgresql/data"]
            assert pw not in json.dumps((await c.get("/api/store")).json())
            a = (await c.get("/api/audit")).json()["entries"][0]
            assert a["outcome"] == "ok" and "3 conteneurs" in a["detail"] and pw not in json.dumps(a)


async def test_stack_secrets_survive_a_reinstall(mock_docker, tmp_path):
    net, create, start = stack_mocks(mock_docker)
    app = app_for(db_path=str(tmp_path / "d.sqlite"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/store/authentik/install", json={})
            await wait_done(app)
    first = json.loads(create.calls[0].request.content)["Env"]
    app2 = app_for(db_path=str(tmp_path / "d.sqlite"))  # nouveau démarrage, même base : mêmes mots de passe, mêmes données
    async with app2.router.lifespan_context(app2):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
            await c.post("/api/store/authentik/install", json={})
            await wait_done(app2)
    assert json.loads(create.calls[3].request.content)["Env"] == first


async def test_failed_stack_install_is_rolled_back(mock_docker, tmp_path):
    net, create, start = stack_mocks(mock_docker)
    ids = iter("abcdef")
    def maybe(r):
        if r.url.params["name"] == "authentik":
            return httpx.Response(500, text="boum")
        return httpx.Response(201, json={"Id": next(ids) * 64})
    create.mock(side_effect=maybe)
    stop = mock_docker.post(url__regex=r".*/containers/\w+/stop").mock(return_value=httpx.Response(204))
    rm = mock_docker.delete(url__regex=r".*/containers/\w+").mock(return_value=httpx.Response(204))
    rmnet = mock_docker.delete("/networks/atoll-authentik").mock(return_value=httpx.Response(204))
    app = app_for(db_path=str(tmp_path / "d.sqlite"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/store/authentik/install", json={})
            for _ in range(200):
                if app.state.store.jobs.get("authentik", {}).get("state") == "error":
                    break
                await asyncio.sleep(0.01)
            assert app.state.store.jobs["authentik"]["state"] == "error"
            # la base et le travailleur déjà créés sont retirés, et le réseau aussi : on peut réessayer
            assert rm.call_count == 2 and rmnet.called


async def test_stack_uninstall_removes_every_container_and_the_network(mock_docker, tmp_path):
    L = {LABEL: "authentik"}
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[
        container("a", "authentik", labels=L, ports=[{"PublicPort": 9140, "PrivatePort": 9000, "Type": "tcp"}]),
        container("b", "authentik-db", labels={**L, ROLE: "db"}), container("c", "authentik-worker", labels={**L, ROLE: "worker"})]))
    mock_docker.get(url__regex=r".*/containers/\w+/(json|stats)").mock(return_value=httpx.Response(200, json={}))
    stop = mock_docker.post(url__regex=r".*/containers/\w+/stop").mock(return_value=httpx.Response(204))
    rm = mock_docker.delete(url__regex=r".*/containers/\w+").mock(return_value=httpx.Response(204))
    rmnet = mock_docker.delete("/networks/atoll-authentik").mock(return_value=httpx.Response(204))
    with TestClient(app_for(db_path=str(tmp_path / "d.sqlite"))) as c:
        view = {a["id"]: a for a in c.get("/api/store").json()["apps"]}["authentik"]
        assert view["installed"]["name"] == "authentik" and len(view["installed"]["members"]) == 2 and view["stack"] == ["db", "worker"]
        assert c.post("/api/store/authentik/uninstall", json={"confirm": True}).status_code == 200
        assert stop.call_count == 3 and rm.call_count == 3 and rmnet.called


def test_bad_stack_catalog_rejected(tmp_path):
    for bad in ({**AUTH, "secrets": ["DB_PASSWORD"]},  # AUTHENTIK_SECRET_KEY utilisé mais non déclaré
                {**AUTH, "sidecars": [{"name": "db", "image": "postgres:16", "ports": [{"container": 5432, "default": 5432}]}]},
                {**AUTH, "sidecars": [{"name": "Db!", "image": "postgres:16"}]},
                {**AUTH, "sidecars": [{"name": "db", "image": "postgres:16", "volumes": [{"container": "/d", "sub": "../x"}]}]}):
        (tmp_path / "c.json").write_text(json.dumps([bad]), encoding="utf-8")
        with pytest.raises(AssertionError):
            load_catalog(tmp_path / "c.json")


# ---------- mises à jour ----------

def kuma_installed(image_id="sha256:old"):
    c = container("b", "uptime-kuma", labels={LABEL: "uptime-kuma"}, ports=[{"PrivatePort": 3001, "PublicPort": 3005}])
    return {**c, "ImageID": image_id}


async def _wait_idle(app):
    for _ in range(200):
        if not app.state.store.jobs and app.state.store.check["state"] != "running":
            return
        await asyncio.sleep(0.01)


async def test_check_updates_flags_apps_whose_image_changed(mock_docker):
    listing(mock_docker, [kuma_installed("sha256:old")])
    pull = mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"Pulling"}\n'))
    mock_docker.get(url__regex=r".*/images/louislam/uptime-kuma:1/json").mock(return_value=httpx.Response(200, json={"Id": "sha256:new"}))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.post("/api/store/check-updates")).status_code == 202
            await _wait_idle(app)
            got = (await c.get("/api/store")).json()
            kuma = next(a for a in got["apps"] if a["id"] == "uptime-kuma")
            assert pull.called and kuma["update"] is True and got["check"]["state"] == "idle" and got["check"]["at"]
            assert all(not a["update"] for a in got["apps"] if a["id"] != "uptime-kuma")
            assert (await c.get("/api/audit")).json()["entries"][0]["action"] == "app-check-updates"


async def test_check_updates_says_nothing_when_image_is_the_same(mock_docker):
    listing(mock_docker, [kuma_installed("sha256:same")])
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"Up to date"}\n'))
    mock_docker.get(url__regex=r".*/images/louislam/uptime-kuma:1/json").mock(return_value=httpx.Response(200, json={"Id": "sha256:same"}))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/store/check-updates")
            await _wait_idle(app)
            assert not any(a["update"] for a in (await c.get("/api/store")).json()["apps"])


async def test_update_recreates_the_app_with_the_same_ports_and_folder(mock_docker):
    # la route précise d'abord : respx garde la première qui correspond
    mock_docker.get(url__regex=r".*/containers/b+/json").mock(return_value=httpx.Response(200, json={"HostConfig": {"Binds": ["/srv/apps/kuma/data:/app/data"]}}))
    listing(mock_docker, [kuma_installed()])
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"Pulling"}\n'))
    stop = mock_docker.post(f"/containers/{'b' * 12}/stop").mock(return_value=httpx.Response(204))
    rm = mock_docker.delete(f"/containers/{'b' * 12}").mock(return_value=httpx.Response(204))
    create = mock_docker.post("/containers/create").mock(return_value=httpx.Response(201, json={"Id": "f" * 64}))
    start = mock_docker.post(f"/containers/{'f' * 64}/start").mock(return_value=httpx.Response(204))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.post("/api/store/uptime-kuma/update")).status_code == 409  # confirmation obligatoire
            assert not rm.called
            assert (await c.post("/api/store/uptime-kuma/update", json={"confirm": True})).status_code == 202
            await _wait_idle(app)
            body = json.loads(create.calls[0].request.content)
            assert stop.called and rm.called and start.called
            assert body["HostConfig"]["PortBindings"] == {"3001/tcp": [{"HostIp": "100.64.0.1", "HostPort": "3005"}]}
            assert body["HostConfig"]["Binds"] == ["/srv/apps/kuma/data:/app/data"]
            a = (await c.get("/api/audit")).json()["entries"][0]
            assert a["action"] == "app-update" and a["outcome"] == "ok"


def edit_mocks(mock, create_status=201):
    mock.get(url__regex=r".*/containers/b+/json").mock(return_value=httpx.Response(200, json={"HostConfig": {"Binds": ["/srv/apps/kuma/data:/app/data"]}}))
    kuma = kuma_installed()
    kuma["Labels"]["homelab-ui.env"] = json.dumps({"OLD": "1"})
    listing(mock, [kuma, container("x", "other", ports=[{"PrivatePort": 80, "PublicPort": 3100}])])
    pull = mock.post("/images/create").mock(return_value=httpx.Response(200, content=b"{}\n"))
    mock.post(f"/containers/{'b' * 12}/stop").mock(return_value=httpx.Response(204))
    mock.delete(f"/containers/{'b' * 12}").mock(return_value=httpx.Response(204))
    mock.delete(url__regex=r".*/containers/f+").mock(return_value=httpx.Response(204))
    mock.post(url__regex=r".*/containers/f+/(start|stop)").mock(return_value=httpx.Response(204))
    return pull


async def test_edit_changes_ports_and_env_without_pulling(mock_docker):
    pull = edit_mocks(mock_docker)
    create = mock_docker.post("/containers/create").mock(return_value=httpx.Response(201, json={"Id": "f" * 64}))
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            kuma = next(a for a in (await c.get("/api/store")).json()["apps"] if a["id"] == "uptime-kuma")
            assert "env" not in kuma["installed"]  # liste ouverte aux invités : pas de variables
            assert (await c.get("/api/store/uptime-kuma/config")).json()["env"] == {"OLD": "1"}
            body = {"ports": {"3001": 3010}, "env": {"API_KEY": "s3cret"}}
            assert (await c.put("/api/store/uptime-kuma/config", json=body)).status_code == 409  # confirmation
            assert (await c.put("/api/store/uptime-kuma/config", json={**body, "ports": {"3001": 3100}, "confirm": True})).status_code == 409  # port pris
            assert (await c.put("/api/store/uptime-kuma/config", json={**body, "env": {"bad-key": "x"}, "confirm": True})).status_code == 400
            assert (await c.put("/api/store/uptime-kuma/config", json={**body, "confirm": True})).status_code == 202
            await _wait_idle(app)
            sent = json.loads(create.calls[0].request.content)
            assert not pull.called
            assert sent["HostConfig"]["PortBindings"] == {"3001/tcp": [{"HostIp": "100.64.0.1", "HostPort": "3010"}]}
            assert "API_KEY=s3cret" in sent["Env"] and "OLD=1" not in sent["Env"] and "TZ=Europe/Paris" in sent["Env"]
            assert json.loads(sent["Labels"]["homelab-ui.env"]) == {"API_KEY": "s3cret"}
            assert sent["HostConfig"]["Binds"] == ["/srv/apps/kuma/data:/app/data"]
            a = (await c.get("/api/audit")).json()["entries"][0]
            assert a["action"] == "app-edit" and a["outcome"] == "ok" and "3005→3010" in a["detail"] and "s3cret" not in a["detail"]


async def test_failed_edit_restores_previous_settings(mock_docker):
    edit_mocks(mock_docker)
    calls = []

    def create(request):
        calls.append(json.loads(request.content))
        return httpx.Response(500, json={"message": "port is already allocated"}) if len(calls) == 1 else httpx.Response(201, json={"Id": "f" * 64})
    mock_docker.post("/containers/create").mock(side_effect=create)
    app = app_for()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.put("/api/store/uptime-kuma/config", json={"ports": {"3001": 3010}, "env": {}, "confirm": True})).status_code == 202
            for _ in range(200):
                if app.state.store.jobs.get("uptime-kuma", {}).get("state") == "error":
                    break
                await asyncio.sleep(0.01)
            assert len(calls) == 2
            assert calls[1]["HostConfig"]["PortBindings"]["3001/tcp"][0]["HostPort"] == "3005" and "OLD=1" in calls[1]["Env"]
            assert "rétablis" in app.state.store.jobs["uptime-kuma"]["error"]


def test_update_keeps_the_user_env(mock_docker):
    body = container_body(KUMA, {3001: 3005}, "kuma", "/srv/apps", "100.64.0.1", extra_env={"TZ": "UTC", "X": "1"})
    assert "TZ=UTC" in body["Env"] and "TZ=Europe/Paris" not in body["Env"] and "X=1" in body["Env"]


def test_update_only_touches_installed_store_apps_and_respects_read_only(mock_docker):
    listing(mock_docker, [container("c", "jellyfin")])
    rm = mock_docker.delete(url__regex=r".*/containers/.*")
    with TestClient(app_for()) as c:
        assert c.post("/api/store/jellyfin/update", json={"confirm": True}).status_code == 404  # pas installée par le centre d'apps
        assert c.post("/api/store/uptime-kuma/update", json={"confirm": True}).status_code == 404
        assert not rm.called
    with TestClient(app_for(read_only=True)) as c:
        assert c.post("/api/store/uptime-kuma/update", json={"confirm": True}).status_code == 403
        assert c.post("/api/store/check-updates").status_code == 403


def test_image_inspect_is_whitelisted_but_not_path_tricks():
    DockerClient._check("GET", "/images/louislam/uptime-kuma:1/json")
    from app.docker_client import ForbiddenRequest
    for bad in ("/images/../containers/json", "/images/x/../json"):
        with pytest.raises(ForbiddenRequest):
            DockerClient._check("GET", bad)
    with pytest.raises(ForbiddenRequest):
        DockerClient._check("DELETE", "/images/louislam/uptime-kuma:1")


# ---------- apps personnalisées ----------

NGINX = {"name": "Mon Site", "image": "nginx:1.27", "ports": [{"container": 80, "default": 8081, "web": True}],
         "volumes": [{"container": "/usr/share/nginx/html", "sub": "html"}], "env": {"TZ": "Europe/Paris", "MOT_DE_PASSE": "s3cret"}}


@pytest.mark.parametrize("patch", [
    {"image": "Nginx; rm -rf /"}, {"image": "-v/:/host alpine"}, {"image": "nginx@sha256:abc"}, {"name": ""},
    {"ports": []}, {"ports": [{"container": 0}]}, {"ports": [{"container": 80}, {"container": 80}]},
    {"volumes": [{"container": "/data", "sub": "../etc"}]}, {"volumes": [{"container": "/data", "sub": "/etc"}]},
    {"volumes": [{"container": "/data:/host", "sub": "d"}]}, {"env": {"minuscule": "x"}}, {"env": {"A;B": "x"}},
])
def test_custom_model_refuses_dangerous_input(patch):
    from app.store import StoreError, build_custom
    with pytest.raises(StoreError) as e:
        build_custom({**NGINX, **patch})
    assert e.value.status == 400


def test_custom_model_is_unprivileged_and_confined_to_the_data_folder():
    from app.store import build_custom
    app = build_custom(NGINX)
    assert app["id"] == "perso-mon-site" and app["custom"] and app["category"] == "Perso"
    body = container_body(app, {80: 8081}, "perso-mon-site", "/srv/apps", "100.64.0.1")
    hc = body["HostConfig"]
    assert hc["Privileged"] is False and hc["SecurityOpt"] == ["no-new-privileges:true"] and "NetworkMode" not in hc and "CapAdd" not in hc
    assert hc["Binds"] == ["/srv/apps/perso-mon-site/html:/usr/share/nginx/html"]
    assert hc["PortBindings"]["80/tcp"] == [{"HostIp": "100.64.0.1", "HostPort": "8081"}]
    assert "Cmd" not in body


async def test_custom_app_lifecycle_and_secrets_stay_private(mock_docker, tmp_path):
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"ok"}\n'))
    create = mock_docker.post("/containers/create").mock(return_value=httpx.Response(201, json={"Id": "a" * 64}))
    mock_docker.post(url__regex=r".*/containers/\w+/start").mock(return_value=httpx.Response(204))
    db = str(tmp_path / "d.sqlite")
    app = app_for(db_path=db)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.post("/api/store/custom", json={**NGINX, "image": "nginx; evil"})).status_code == 400
            assert (await c.post("/api/store/custom", json={**NGINX, "name": "Jellyfin"})).status_code == 201  # perso-jellyfin ≠ jellyfin
            r = await c.post("/api/store/custom", json=NGINX)
            assert r.status_code == 201 and r.json() == {"id": "perso-mon-site"}
            listed = (await c.get("/api/store")).json()
            mine = next(a for a in listed["apps"] if a["id"] == "perso-mon-site")
            assert mine["custom"] and "s3cret" not in json.dumps(listed)
            assert (await c.post("/api/store/perso-mon-site/install", json={"ports": {"80": 8081}})).status_code == 202
            await wait_done(app)
            assert "MOT_DE_PASSE=s3cret" in json.loads(create.calls[0].request.content)["Env"]
            e = [x for x in (await c.get("/api/audit")).json()["entries"] if x["action"] == "app-custom-add"]
            assert e and "s3cret" not in json.dumps(e)
            assert (await c.request("DELETE", "/api/store/custom/perso-mon-site", json={})).status_code == 409  # confirmation
            assert (await c.request("DELETE", "/api/store/custom/uptime-kuma", json={"confirm": True})).status_code == 404  # catalogue
    app2 = app_for(db_path=db)  # redémarrage : le modèle est relu depuis la base
    assert "perso-mon-site" in app2.state.store.catalog


async def test_custom_app_removal_and_read_only(mock_docker, tmp_path):
    mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[]))
    app = app_for(db_path=str(tmp_path / "d.sqlite"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.post("/api/store/custom", json=NGINX)
            assert (await c.request("DELETE", "/api/store/custom/perso-mon-site", json={"confirm": True})).status_code == 200
            assert "perso-mon-site" not in app.state.store.catalog
    ro = app_for(read_only=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ro), base_url="http://t") as c:
        assert (await c.post("/api/store/custom", json=NGINX)).status_code == 403
