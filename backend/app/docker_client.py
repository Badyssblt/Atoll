"""Client Docker en lecture seule, via docker-socket-proxy.

Liste blanche : uniquement des GET sur ces trois chemins.
"""
import re

import httpx

ALLOWED = (
    re.compile(r"^/containers/json$"),
    re.compile(r"^/containers/[A-Za-z0-9_.-]+/json$"),
    re.compile(r"^/containers/[A-Za-z0-9_.-]+/stats$"),
)


class ForbiddenRequest(Exception):
    pass


class DockerUnavailable(Exception):
    pass


class DockerClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict | None = None):
        if not any(p.match(path) for p in ALLOWED):
            raise ForbiddenRequest(path)
        try:
            r = await self._client.get(path, params=params)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def list_containers(self) -> list[dict]:
        return await self._get("/containers/json", {"all": "true"})

    async def inspect(self, cid: str) -> dict:
        return await self._get(f"/containers/{cid}/json")

    async def stats(self, cid: str) -> dict:
        return await self._get(f"/containers/{cid}/stats", {"stream": "false"})
