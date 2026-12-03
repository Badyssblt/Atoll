import struct

from app.docker_client import _demux, _raw

from .conftest import inspect
from .test_api import setup


def frame(stream: int, text: str) -> bytes:
    data = text.encode()
    return struct.pack(">BxxxI", stream, len(data)) + data


async def collect(gen):
    return [x async for x in gen]


async def chunks(*parts):
    for p in parts:
        yield p


async def test_demux_splits_streams_and_lines():
    data = frame(1, "t1 a\nt2 b") + frame(2, "t3 err\n") + frame(1, "\n")
    out = await collect(_demux(chunks(data)))
    assert out == [("stdout", "t1 a"), ("stderr", "t3 err"), ("stdout", "t2 b")]


async def test_demux_handles_frames_split_across_chunks():
    data = frame(1, "hello\n")
    out = await collect(_demux(chunks(data[:3], data[3:10], data[10:])))
    assert out == [("stdout", "hello")]


async def test_raw_tty_lines():
    assert await collect(_raw(chunks(b"a\nb", b"c\n"))) == [("stdout", "a"), ("stdout", "bc")]


def test_logs_endpoint_streams_sse(client, mock_docker):
    setup(mock_docker)
    mock_docker.get(url__regex=r"/containers/forgejo/json").respond(json={**inspect(), "Config": {"Tty": False}})
    body = frame(1, "2026-12-03T09:00:00Z demarrage\n") + frame(2, "2026-12-03T09:00:01Z oups\n")
    route = mock_docker.get("/containers/forgejo/logs").respond(content=body)
    client.get("/api/services")
    r = client.get("/api/services/forgejo/logs?tail=5000")
    assert r.status_code == 200
    assert 'data: {"t": "2026-12-03T09:00:00Z", "stream": "stdout", "line": "demarrage"}' in r.text
    assert '"stream": "stderr"' in r.text
    assert route.calls.last.request.url.params["tail"] == "1000"  # plafonné


def test_logs_unknown_service_404(client, mock_docker):
    setup(mock_docker)
    client.get("/api/services")
    assert client.get("/api/services/nope/logs").status_code == 404
