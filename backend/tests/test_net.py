"""Réseau : service de l'hôte (analyse de ss / ip neigh / ufw, réveil, règles) et routeur de la boîte aux lettres."""
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.netctl import RuleBody, Speed, make_router, rule_line

spec = importlib.util.spec_from_file_location("atoll_net", Path(__file__).parents[2] / "scripts" / "atoll-net.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

SS = """tcp   LISTEN 0 4096   127.0.0.1:2375   0.0.0.0:*  users:(("docker-proxy",pid=1,fd=4))
tcp   LISTEN 0 4096 100.101.102.103:8080 0.0.0.0:*  users:(("docker-proxy",pid=2,fd=4))
tcp   LISTEN 0 128      0.0.0.0:22     0.0.0.0:*  users:(("sshd",pid=3,fd=3))
tcp   LISTEN 0 128         [::]:22        [::]:*  users:(("sshd",pid=3,fd=4))
udp   UNCONN 0 0   192.168.1.5%eth0:68  0.0.0.0:*  users:(("systemd-network",pid=4,fd=5))
"""


def test_ss_is_parsed_with_scope_and_process():
    ports = script.parse_ss(SS)
    by = {(p["proto"], p["port"], p["addr"]): p for p in ports}
    assert by[("tcp", 2375, "127.0.0.1")]["scope"] == "local"
    assert by[("tcp", 8080, "100.101.102.103")]["scope"] == "tailnet"
    assert by[("tcp", 22, "0.0.0.0")]["scope"] == "all" and by[("tcp", 22, "0.0.0.0")]["process"] == "sshd"
    assert by[("tcp", 22, "::")]["scope"] == "all"
    assert by[("udp", 68, "192.168.1.5")]["scope"] == "all"  # le réseau local compte comme ouvert
    assert [p["port"] for p in ports] == sorted(p["port"] for p in ports)


def test_neighbours_keep_real_devices_only():
    items = [
        {"dst": "192.168.1.20", "dev": "eth0", "lladdr": "AA:BB:CC:00:11:22", "state": ["REACHABLE"]},
        {"dst": "fe80::1", "dev": "eth0", "lladdr": "aa:bb:cc:00:11:22", "state": ["STALE"]},   # même appareil, IPv6 locale : ignorée
        {"dst": "172.17.0.2", "dev": "docker0", "lladdr": "02:42:ac:11:00:02", "state": ["REACHABLE"]},
        {"dst": "192.168.1.30", "dev": "eth0", "state": ["FAILED"]},
        {"dst": "192.168.1.3", "dev": "eth0", "lladdr": "aa:bb:cc:00:11:33", "state": ["STALE"]},
    ]
    got = script.parse_neigh(items)
    assert [d["ip"] for d in got] == ["192.168.1.3", "192.168.1.20"]
    assert got[1]["reachable"] is True and got[0]["reachable"] is False


UFW = """Status: active

     To                         Action      From
     --                         ------      ----
[ 1] Anywhere on tailscale0     ALLOW IN    Anywhere
[ 2] 22/tcp                     ALLOW IN    Anywhere
[ 3] 8080/tcp                   DENY IN     192.168.1.0/24
[ 4] 22/tcp (v6)                ALLOW IN    Anywhere (v6)
"""


def test_ufw_status_is_parsed():
    fw = script.parse_ufw(UFW)
    assert fw["active"] is True and [r["n"] for r in fw["rules"]] == [1, 2, 3, 4]
    assert fw["rules"][0]["to"] == "Anywhere on tailscale0"
    assert fw["rules"][2] == {"n": 3, "to": "8080/tcp", "action": "DENY IN", "source": "192.168.1.0/24"}
    assert script.parse_ufw("Status: inactive\n") == {"active": False, "rules": []}


def test_magic_packet_is_six_ff_then_sixteen_macs():
    p = script.magic("aa:bb:cc:00:11:22")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbcc001122") and p[-6:] == p[6:12]


@pytest.fixture
def ran(monkeypatch):
    calls = []
    monkeypatch.setattr(script, "run", lambda args, timeout=20: calls.append(args) or "")
    monkeypatch.setattr(script.shutil, "which", lambda n: f"/usr/sbin/{n}")
    return calls


def test_host_builds_ufw_commands_without_a_shell(ran):
    script.ufw("allow 8080/tcp")
    script.ufw("deny 53/udp 192.168.1.0/24")
    script.ufw("delete 3")
    assert ran == [["ufw", "allow", "8080/tcp"],
                   ["ufw", "deny", "proto", "udp", "from", "192.168.1.0/24", "to", "any", "port", "53"],
                   ["ufw", "--force", "delete", "3"]]


@pytest.mark.parametrize("order", ["allow 80/tcp; rm -rf /", "allow 99999/tcp", "allow 80/icmp", "allow 80/tcp $(id)", "deny 80/tcp not-an-ip",
                                   "delete x", "delete 12345", "reset", "allow", "allow 0/tcp"])
def test_host_refuses_odd_rules(ran, order):
    with pytest.raises(ValueError):
        script.ufw(order)
    assert ran == []


def test_enabling_the_firewall_first_lets_tailscale_and_ssh_through(ran):
    script.ufw("enable")
    assert ran == [["ufw", "allow", "in", "on", "tailscale0"], ["ufw", "allow", "22/tcp"], ["ufw", "--force", "enable"]]


def test_wake_refuses_bad_mac():
    for bad in ("zz:zz:zz:zz:zz:zz", "aa:bb:cc", "aa-bb-cc-00-11-22"):
        with pytest.raises(ValueError):
            script.wake(bad)


def test_main_keeps_last_scan_when_an_action_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(script, "BOX", str(tmp_path))
    (tmp_path / "net.json").write_text(json.dumps({"ports": [1], "devices": [2], "firewall": {"active": True}, "speed": {"down": 1}, "at": 1}))
    monkeypatch.setattr(script, "wake", lambda mac: f"ok {mac}")
    (tmp_path / "net").write_text("wake aa:bb:cc:00:11:22")
    script.main()
    st = json.loads((tmp_path / "net.json").read_text())
    assert st["ok"] is True and st["ports"] == [1] and st["speed"] == {"down": 1} and st["message"].startswith("ok")
    assert not (tmp_path / "net").exists()
    (tmp_path / "net").write_text("format c:")
    script.main()
    assert json.loads((tmp_path / "net.json").read_text())["ok"] is False


# ---------- routeur ----------

class FakeAudit:
    def __init__(self):
        self.entries = []

    async def record(self, *a):
        self.entries.append(a)


def host_service(box: Path, replies: dict):
    """Fait le travail du service de l'hôte : prend la ligne déposée et écrit net.json."""
    seen = []

    def loop():
        end = time.time() + 6
        while time.time() < end:
            f = box / "net"
            if f.exists():
                line = f.read_text()
                f.unlink()
                seen.append(line)
                word = line.split(" ", 1)[0]
                (box / "net.json").write_text(json.dumps({**replies.get(word, {"ok": True, "message": "fait"}), "at": int(time.time()) + 1}))
            time.sleep(0.02)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return seen


def client(tmp_path, read_only=False):
    audit = FakeAudit()
    app = FastAPI()
    app.include_router(make_router(str(tmp_path), lambda r: "admin", audit, read_only, Speed(":memory:"), wait=3, settle=3, settle_speed=3))
    return TestClient(app), audit


def test_scan_wake_and_speed_history(tmp_path):
    seen = host_service(tmp_path, {
        "scan": {"ok": True, "ports": [{"port": 22}], "devices": [], "firewall": {"installed": True, "active": False, "rules": []}},
        "speedtest": {"ok": True, "speed": {"down": 480.5, "up": 90.1, "ping": 12.3, "server": "X (Paris)", "at": 1000}}})
    c, audit = client(tmp_path)
    assert c.get("/api/net").json()["available"] is True
    assert c.post("/api/net/scan").json()["state"]["ports"] == [{"port": 22}]
    assert c.post("/api/net/wake", json={"mac": "AA:BB:CC:00:11:22"}).status_code == 200
    assert c.post("/api/net/wake", json={"mac": "nope"}).status_code == 400
    sp = c.post("/api/net/speedtest").json()
    assert sp["speed"][0]["down"] == 480.5
    assert c.get("/api/net").json()["speed"][0]["server"] == "X (Paris)"
    assert seen == ["scan", "wake aa:bb:cc:00:11:22", "speedtest"]
    assert [a[1] for a in audit.entries] == ["net-scan", "net-wake", "net-speedtest"]


def test_firewall_needs_confirmation_and_protects_tailscale(tmp_path):
    rules = [{"n": 1, "to": "Anywhere on tailscale0", "action": "ALLOW IN", "source": "Anywhere"},
             {"n": 2, "to": "8080/tcp", "action": "ALLOW IN", "source": "Anywhere"}]
    (tmp_path / "net.json").write_text(json.dumps({"firewall": {"installed": True, "active": True, "rules": rules}, "at": 1}))
    fw = {"ok": True, "message": "fait", "firewall": {"installed": True, "active": True, "rules": rules}}  # le vrai service renvoie la liste à jour
    seen = host_service(tmp_path, {"allow": fw, "delete": fw})
    c, audit = client(tmp_path)
    body = {"action": "allow", "port": 9000, "proto": "tcp", "source": "192.168.1.0/24"}
    assert c.post("/api/net/firewall", json=body).status_code == 409                              # confirmation
    assert c.post("/api/net/firewall", json={**body, "confirm": True}).status_code == 200
    assert c.post("/api/net/firewall", json={"action": "delete", "n": 1, "confirm": True}).status_code == 409   # règle Tailscale
    assert c.post("/api/net/firewall", json={"action": "delete", "n": 7, "confirm": True}).status_code == 404
    assert c.post("/api/net/firewall", json={"action": "delete", "n": 2, "confirm": True}).status_code == 200
    assert seen == ["allow 9000/tcp 192.168.1.0/24", "delete 2"]
    assert any(a[1] == "net-firewall" and a[3] == "refused" for a in audit.entries)


def test_rule_line_validation():
    assert rule_line(RuleBody(action="enable")) == "enable"
    for bad in (RuleBody(action="allow", port=0), RuleBody(action="allow", port=80, proto="icmp"), RuleBody(action="allow", port=80, source="a;b"),
                RuleBody(action="delete", n=0), RuleBody(action="format")):
        with pytest.raises(HTTPException):
            rule_line(bad)


def test_read_only_and_missing_service(tmp_path):
    c, _ = client(tmp_path, read_only=True)
    assert c.post("/api/net/wake", json={"mac": "aa:bb:cc:00:11:22"}).status_code == 403
    assert c.post("/api/net/firewall", json={"action": "enable", "confirm": True}).status_code == 403
    assert c.post("/api/net/speedtest").status_code == 403
    off = FastAPI()
    off.include_router(make_router("", lambda r: "admin", FakeAudit()))
    t = TestClient(off)
    assert t.get("/api/net").json()["available"] is False
    assert t.post("/api/net/scan").status_code == 503
