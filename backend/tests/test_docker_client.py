import pytest

from app.docker_client import DockerClient, ForbiddenRequest

from .conftest import BASE


@pytest.mark.parametrize("path", [
    "/containers/abc/start", "/containers/abc/stop", "/images/json", "/exec/abc/start",
    "/containers/../info", "/volumes", "/containers/abc/json/../../x",
])
async def test_non_whitelisted_paths_refused(path):
    c = DockerClient(BASE)
    with pytest.raises(ForbiddenRequest):
        await c._get(path)
    await c.aclose()


async def test_no_write_methods_exposed():
    c = DockerClient(BASE)
    assert not any(hasattr(c, n) for n in ("post", "start", "stop", "restart", "delete", "kill"))
    await c.aclose()
