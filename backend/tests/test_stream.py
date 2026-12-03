import json

from app.collector import Collector
from app.docker_client import DockerClient

from .conftest import BASE, container, inspect, stats


async def test_stream_sends_snapshot(mock_docker):
    mock_docker.get("/containers/json").respond(json=[container("a", "forgejo")])
    mock_docker.get(url__regex=r"/containers/a+/json").respond(json=inspect())
    mock_docker.get(url__regex=r"/containers/a+/stats").respond(json=stats())
    col = Collector(DockerClient(BASE))
    await col.refresh()
    first = await col.stream().__anext__()
    assert first.startswith("data: ")
    assert json.loads(first[6:])["services"][0]["name"] == "forgejo"
    await col.docker.aclose()
