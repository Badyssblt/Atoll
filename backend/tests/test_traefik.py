import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app
from app.store import LABEL

from .conftest import BASE, container


def app_for(tmp_path, **kw):
    base = dict(docker_url=BASE, static_dir="/x", db_path=str(tmp_path / "db.sqlite"), store_data_root="/srv/apps",
                store_bind_ip="100.64.0.1", store_network="atoll-apps", traefik_dir=str(tmp_path))
    return create_app(Settings(**{**base, **kw}), docker=DockerClient(BASE), poll=False)


def tcp(port, ip="0.0.0.0"):
    return {"PublicPort": port, "Type": "tcp", "IP": ip}


def containers(mock):
    mock.get("/containers/json").mock(return_value=httpx.Response(200, json=[
        container("a", "jellyfin", ports=[tcp(8096), tcp(8096, "::")]),
        container("b", "minecraft", ports=[tcp(25565), tcp(25575)]),
        container("c", "interne", ports=[tcp(9000, "127.0.0.1")]),
        container("d", "docker-socket-proxy-1", ports=[tcp(2375)]),
        container("e", "traefik", labels={LABEL: "traefik"}, ports=[tcp(8088)]),
        container("f", "kuma", labels={LABEL: "uptime-kuma"}, ports=[tcp(3001, "100.64.0.1")]),
    ]))
    mock.get(url__regex=r".*/containers/\w+/(json|stats)").mock(return_value=httpx.Response(200, json={}))


def written(tmp_path):
    return json.loads((tmp_path / "atoll.yml").read_text(encoding="utf-8"))


def test_view_lists_reachable_ports_only(mock_docker, tmp_path):
    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        v = c.get("/api/traefik").json()
        assert v["installed"] is True and v["domain"] == "" and v["enabled"] is True
        keys = {s["key"]: s for s in v["services"]}
        # ni loopback, ni briques d'Atoll, ni Traefik lui-même ; IPv4 et IPv6 ne font qu'une ligne
        assert set(keys) == {"jellyfin:8096", "minecraft:25565", "minecraft:25575", "kuma:3001"}
        assert keys["jellyfin:8096"]["host"] == "jellyfin" and keys["minecraft:25565"]["host"] == "minecraft-25565"
        assert keys["kuma:3001"]["store"] is True and not any(s["on"] for s in keys.values())


def test_domain_then_routes_write_the_traefik_file(mock_docker, tmp_path):
    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        assert c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}]}).status_code == 409
        assert c.put("/api/traefik/domain", json={"domain": "Maison.FR"}).json() == {"domain": "maison.fr"}
        assert written(tmp_path) == {}
        r = c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}, {"key": "kuma:3001", "host": "kuma"}]})
        assert r.json() == {"routes": 2}
        cfg = written(tmp_path)["http"]
        assert cfg["routers"]["film"] == {"rule": "Host(`film.maison.fr`)", "service": "film", "entryPoints": ["web"]}
        assert cfg["services"]["film"]["loadBalancer"]["servers"] == [{"url": "http://100.64.0.1:8096"}]
        assert [s["on"] for s in c.get("/api/traefik").json()["services"] if s["key"] == "jellyfin:8096"] == [True]
        assert c.put("/api/traefik/routes", json={"routes": []}).json() == {"routes": 0}
        assert written(tmp_path) == {}
        acts = [e["action"] for e in c.get("/api/audit").json()["entries"]]
        assert "traefik-domain" in acts and acts.count("traefik-routes") == 2


@pytest.mark.parametrize("domain", ["a", "maison", "mai son.fr", "x.fr`)||Host(`y", "-a.fr", "a..fr", "a.f"])
def test_bad_domain_refused(mock_docker, tmp_path, domain):
    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        assert c.put("/api/traefik/domain", json={"domain": domain}).status_code == 400
        assert not (tmp_path / "atoll.yml").read_text(encoding="utf-8").strip().strip("{}")


@pytest.mark.parametrize("item", [
    {"key": "jellyfin:8096", "host": "Film`)"}, {"key": "jellyfin:8096", "host": "a.b"}, {"key": "jellyfin:8096", "host": "-x"},
    {"key": "inconnu:80", "host": "x"}, {"key": "interne:9000", "host": "x"}, {"key": "../etc:1", "host": "x"}])
def test_bad_routes_refused(mock_docker, tmp_path, item):
    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        c.put("/api/traefik/domain", json={"domain": "maison.fr"})
        assert c.put("/api/traefik/routes", json={"routes": [item]}).status_code == 400
        assert written(tmp_path) == {}


def test_duplicate_names_refused(mock_docker, tmp_path):
    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        c.put("/api/traefik/domain", json={"domain": "maison.fr"})
        r = c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "x"}, {"key": "kuma:3001", "host": "x"}]})
        assert r.status_code == 400


def test_read_only_and_disabled(mock_docker, tmp_path):
    containers(mock_docker)
    with TestClient(app_for(tmp_path, read_only=True)) as c:
        assert c.put("/api/traefik/domain", json={"domain": "maison.fr"}).status_code == 403
    with TestClient(app_for(tmp_path, traefik_dir="")) as c:
        assert c.get("/api/traefik").json()["enabled"] is False
        assert c.put("/api/traefik/domain", json={"domain": "maison.fr"}).status_code == 403


def test_install_with_traefik_adds_and_uninstall_removes_the_route(mock_docker, tmp_path):
    containers(mock_docker)
    mock_docker.post("/images/create").mock(return_value=httpx.Response(200, content=b'{"status":"ok"}\n'))
    mock_docker.post("/containers/create").mock(return_value=httpx.Response(201, json={"Id": "f" * 64}))
    mock_docker.post(f"/containers/{'f' * 64}/start").mock(return_value=httpx.Response(204))
    with TestClient(app_for(tmp_path)) as c:
        # sans domaine : refusé, rien n'est installé
        assert c.post("/api/store/memos/install", json={"traefik": True}).status_code == 409
        c.put("/api/traefik/domain", json={"domain": "maison.fr"})
        r = c.post("/api/store/memos/install", json={"traefik": True, "ports": {"5230": 5299}})
        assert r.status_code == 202
        assert written(tmp_path)["http"]["services"]["memos"]["loadBalancer"]["servers"] == [{"url": "http://100.64.0.1:5299"}]
        # la route de jellyfin, renommée « memos », survit à la désinstallation de l'app memos
        c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "memos"}]})
        mock_docker.get("/containers/json").mock(return_value=httpx.Response(200, json=[
            container("a", "memos", labels={LABEL: "memos"}, ports=[tcp(5299, "100.64.0.1")])]))
        mock_docker.post(url__regex=r".*/containers/\w+/stop").mock(return_value=httpx.Response(204))
        mock_docker.delete(url__regex=r".*/containers/\w+").mock(return_value=httpx.Response(204))
        assert c.post("/api/store/memos/uninstall", json={"confirm": True}).status_code == 200
        assert "memos" in written(tmp_path)["http"]["routers"]


def test_add_makes_a_taken_name_unique(tmp_path):
    from app.traefik import Routes
    r = Routes(":memory:", str(tmp_path / "atoll.yml"), "100.64.0.1")
    assert r.add("a:8000", "web") == "web" and r.add("b:8001", "web") == "web-8001"
    r.drop_name("a")
    assert r.routes() == {"b:8001": "web-8001"}


def check_containers(mock):
    mock.get("/containers/json").mock(return_value=httpx.Response(200, json=[
        container("a", "jellyfin", ports=[tcp(8096)]),
        container("e", "traefik", labels={LABEL: "traefik"}, ports=[{"PublicPort": 8088, "PrivatePort": 80, "Type": "tcp", "IP": "100.64.0.1"}]),
    ]))
    mock.get(url__regex=r".*/containers/\w+/(json|stats)").mock(return_value=httpx.Response(200, json={}))


def test_check_reports_each_link(mock_docker, tmp_path, monkeypatch):
    from app import traefik
    check_containers(mock_docker)
    seen = []

    async def fake_probe(ip, port, host):
        seen.append((ip, port, host))
        return 200 if host.startswith("film") else 404

    monkeypatch.setattr(traefik, "probe", fake_probe)
    monkeypatch.setattr(traefik, "dns_lookup", lambda name, server, timeout=2.0: ["100.64.0.1"])
    with TestClient(app_for(tmp_path)) as c:
        v = c.get("/api/traefik/check").json()
        assert [s["id"] for s in v["steps"]] == ["domain"] and v["steps"][0]["ok"] is False  # sans domaine, on s'arrête là
        c.put("/api/traefik/domain", json={"domain": "maison.fr"})
        c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}]})
        v = c.get("/api/traefik/check").json()
        by = {s["id"]: s for s in v["steps"]}
        assert by["domain"]["ok"] and "maison.fr" in by["domain"]["warning"]  # peut exister sur Internet
        assert by["traefik"]["ok"] and by["dns"]["ok"] and by["routes"]["ok"] and by["tailscale"]["ok"] is None
        assert v["addresses"] == [{"name": "jellyfin", "host": "film.maison.fr", "url": "http://film.maison.fr:8088/", "status": 200, "ok": True}]
        assert ("100.64.0.1", 8088, "film.maison.fr") in seen
        c.put("/api/traefik/domain", json={"domain": "maison.lan"})
        assert c.get("/api/traefik/check").json()["steps"][0]["warning"] == ""  # domaine privé : pas d'avertissement


def test_check_flags_dead_dns_and_unreachable_traefik(mock_docker, tmp_path, monkeypatch):
    from app import traefik
    check_containers(mock_docker)

    async def down(ip, port, host):
        return None

    def no_dns(name, server, timeout=2.0):
        raise TimeoutError

    monkeypatch.setattr(traefik, "probe", down)
    monkeypatch.setattr(traefik, "dns_lookup", no_dns)
    with TestClient(app_for(tmp_path)) as c:
        c.put("/api/traefik/domain", json={"domain": "maison.lan"})
        c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}]})
        by = {s["id"]: s for s in c.get("/api/traefik/check").json()["steps"]}
        assert by["traefik"]["ok"] is False and by["dns"]["ok"] is False and by["routes"]["ok"] is False
        assert "film.maison.lan" in by["routes"]["detail"]


# ---------- HTTPS : autorité locale limitée au domaine ----------

def test_https_issues_a_cert_limited_to_the_domain(mock_docker, tmp_path):
    from cryptography import x509

    containers(mock_docker)
    with TestClient(app_for(tmp_path)) as c:
        assert c.put("/api/traefik/https", json={"on": True}).status_code == 409                      # pas de domaine
        c.put("/api/traefik/domain", json={"domain": "maison.lan"})
        c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}]})
        assert "tls" not in written(tmp_path) and c.get("/api/traefik/ca.pem").status_code == 404
        assert c.put("/api/traefik/https", json={"on": True}).json()["on"] is True
        conf = written(tmp_path)
        assert conf["http"]["routers"]["film"]["entryPoints"] == ["web", "websecure"] and conf["http"]["routers"]["film"]["tls"] == {}
        assert conf["tls"]["certificates"] == [{"certFile": "/etc/traefik/dynamic/atoll-cert.pem", "keyFile": "/etc/traefik/dynamic/atoll-key.pem"}]
        leaf = x509.load_pem_x509_certificate((tmp_path / "atoll-cert.pem").read_bytes())
        ca = x509.load_pem_x509_certificate(c.get("/api/traefik/ca.pem").content)
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        assert names == ["maison.lan", "*.maison.lan"] and leaf.issuer == ca.subject
        leaf.verify_directly_issued_by(ca)
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints).value
        assert [n.value for n in nc.permitted_subtrees] == ["maison.lan"]       # l'autorité ne vaut que pour ce domaine
        assert not any(f.name.startswith("ca") for f in tmp_path.iterdir())     # la clé de l'autorité n'est jamais écrite pour Traefik
        assert "PRIVATE KEY" not in ca.public_bytes(__import__("cryptography").hazmat.primitives.serialization.Encoding.PEM).decode()
        v = c.get("/api/traefik").json()["https"]
        assert v["on"] is True and v["ca"] is True and v["expires"]
        first = (tmp_path / "atoll-cert.pem").read_bytes()
        c.put("/api/traefik/routes", json={"routes": []})
        c.put("/api/traefik/routes", json={"routes": [{"key": "jellyfin:8096", "host": "film"}]})
        assert (tmp_path / "atoll-cert.pem").read_bytes() == first               # pas de nouveau certificat à chaque écriture
        c.put("/api/traefik/domain", json={"domain": "autre.lan"})                # autre domaine : nouvelle autorité, à réinstaller
        assert x509.load_pem_x509_certificate(c.get("/api/traefik/ca.pem").content).subject != ca.subject
        assert c.put("/api/traefik/https", json={"on": False}).json()["on"] is False
        assert "tls" not in written(tmp_path)
