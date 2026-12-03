import pytest
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.docker_client import DockerClient
from app.main import create_app

BASE = "http://proxy:2375"
NOW_START = "2026-12-03T08:00:00.123456789Z"


def container(cid, name, state="running", labels=None, ports=None, image="img:1"):
    return {"Id": cid * 64, "Names": [f"/{name}"], "State": state, "Image": image,
            "Labels": labels or {}, "Ports": ports or []}


def inspect(health=None, restarts=0, started="2020-01-01T00:00:00Z"):
    st = {"StartedAt": started}
    if health:
        st["Health"] = {"Status": health}
    return {"State": st, "RestartCount": restarts}


def stats(cpu=200, pre=100, sys=2000, presys=1000, cpus=2, usage=150_000_000, cache=50_000_000):
    return {"cpu_stats": {"cpu_usage": {"total_usage": cpu}, "system_cpu_usage": sys, "online_cpus": cpus},
            "precpu_stats": {"cpu_usage": {"total_usage": pre}, "system_cpu_usage": presys},
            "memory_stats": {"usage": usage, "stats": {"inactive_file": cache}}}


@pytest.fixture
def mock_docker():
    with respx.mock(base_url=BASE, assert_all_called=False) as m:
        yield m


@pytest.fixture
def client(mock_docker):
    app = create_app(Settings(docker_url=BASE, static_dir="/nonexistent", db_path=":memory:"),
                     docker=DockerClient(BASE), poll=False)
    with TestClient(app) as c:
        yield c
