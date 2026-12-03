import pytest

from app.docker_client import DockerClient, ForbiddenRequest

from .conftest import BASE


@pytest.mark.parametrize("path", [
    "/images/json", "/exec/abc/start",
    "/containers/../info", "/volumes", "/containers/abc/json/../../x",
])
async def test_non_whitelisted_paths_refused(path):
    c = DockerClient(BASE)
    with pytest.raises(ForbiddenRequest):
        await c._get(path)
    await c.aclose()


@pytest.mark.parametrize("method,path", [
    ("POST", "/containers/abc/kill"), ("POST", "/containers/abc/exec"), ("POST", "/exec/abc/start"),
    ("GET", "/containers/abc/start"), ("POST", "/containers/abc/json"), ("POST", "/containers/abc/stop/../kill"),
    ("DELETE", "/images/abc"), ("POST", "/images/abc/push"), ("POST", "/networks/create"), ("POST", "/volumes/create"),
    ("DELETE", "/containers/abc/../../images/x"), ("POST", "/containers/create/../abc/exec"), ("POST", "/build"),
])
def test_dangerous_requests_refused(method, path):
    with pytest.raises(ForbiddenRequest):
        DockerClient._check(method, path)


@pytest.mark.parametrize("action", ["start", "stop", "restart"])
def test_whitelisted_actions_pass(action):
    DockerClient._check("POST", f"/containers/abc/{action}")


async def test_act_refuses_unknown_action():
    c = DockerClient(BASE)
    with pytest.raises(ForbiddenRequest):
        await c.act("abc", "kill")
    await c.aclose()
