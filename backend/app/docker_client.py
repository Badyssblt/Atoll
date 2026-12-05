"""Client Docker via docker-socket-proxy.

Liste blanche par (méthode, chemin) :
  GET  /containers/json, /containers/{id}/json, /stats, /logs
  POST /containers/{id}/start | stop | restart
  GET  /images/{nom}/json (identifiant d'une image : détecter une mise à jour)
  Centre d'apps uniquement : POST /images/create, POST /containers/create, DELETE /containers/{id},
  POST /networks/create et DELETE /networks/{nom} (réseau privé d'une pile d'apps à plusieurs conteneurs)
Tout le reste (exec, volumes, suppression d'images, connexion d'un conteneur existant à un réseau…) est refusé avant même d'être envoyé.
"""
import json
import re
from collections.abc import AsyncIterator

import httpx

_ID = r"(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]+"  # jamais « . » ni « .. »
ALLOWED = (
    ("GET", re.compile(r"^/containers/json$")),
    ("GET", re.compile(rf"^/containers/{_ID}/json$")),
    ("GET", re.compile(rf"^/containers/{_ID}/stats$")),
    ("GET", re.compile(rf"^/containers/{_ID}/logs$")),
    ("POST", re.compile(rf"^/containers/{_ID}/(start|stop|restart)$")),
    ("POST", re.compile(r"^/images/create$")),
    ("GET", re.compile(r"^/images/(?!.*\.\.)[A-Za-z0-9_.:/@-]+/json$")),
    ("POST", re.compile(r"^/containers/create$")),
    ("DELETE", re.compile(rf"^/containers/{_ID}$")),
    ("POST", re.compile(r"^/networks/create$")),
    ("DELETE", re.compile(rf"^/networks/{_ID}$")),
)
ACTIONS = ("start", "stop", "restart")


class ForbiddenRequest(Exception):
    pass


class DockerUnavailable(Exception):
    pass


class DockerClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=30.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _check(method: str, path: str) -> None:
        if not any(m == method and p.match(path) for m, p in ALLOWED):
            raise ForbiddenRequest(f"{method} {path}")

    async def _get(self, path: str, params: dict | None = None):
        self._check("GET", path)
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

    async def image_id(self, ref: str) -> str | None:
        """Identifiant local d'une image (nom:étiquette), ou None si elle n'existe pas."""
        path = f"/images/{ref}/json"
        self._check("GET", path)
        try:
            r = await self._client.get(path)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json().get("Id")
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def stats(self, cid: str) -> dict:
        return await self._get(f"/containers/{cid}/stats", {"stream": "false"})

    async def act(self, cid: str, action: str) -> None:
        path = f"/containers/{cid}/{action}"
        self._check("POST", path)
        try:
            r = await self._client.post(path, params={"t": 10} if action != "start" else None)
            if r.status_code not in (204, 304):  # 304 : déjà dans cet état
                r.raise_for_status()
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def pull(self, image: str) -> AsyncIterator[str]:
        """Télécharge une image ; produit les messages d'avancement de Docker."""
        name, _, tag = image.rpartition(":") if ":" in image.split("/")[-1] else (image, "", "latest")
        self._check("POST", "/images/create")
        try:
            async with self._client.stream("POST", "/images/create", params={"fromImage": name, "tag": tag}, timeout=None) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if msg.get("error"):
                        raise DockerUnavailable(msg["error"])
                    yield msg.get("status", "")
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def create(self, name: str, body: dict) -> str:
        self._check("POST", "/containers/create")
        try:
            r = await self._client.post("/containers/create", params={"name": name}, json=body)
            r.raise_for_status()
            return r.json()["Id"]
        except httpx.HTTPError as e:
            detail = e.response.text[:300] if isinstance(e, httpx.HTTPStatusError) else str(e)
            raise DockerUnavailable(detail) from e

    async def remove(self, cid: str) -> None:
        path = f"/containers/{cid}"
        self._check("DELETE", path)
        try:
            r = await self._client.delete(path)
            if r.status_code != 404:
                r.raise_for_status()
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def create_network(self, name: str, labels: dict) -> None:
        """Réseau privé d'une pile d'apps. Déjà existant (409) : on le réutilise."""
        self._check("POST", "/networks/create")
        try:
            r = await self._client.post("/networks/create", json={"Name": name, "Driver": "bridge", "Labels": labels})
            if r.status_code != 409:
                r.raise_for_status()
        except httpx.HTTPError as e:
            raise DockerUnavailable(e.response.text[:300] if isinstance(e, httpx.HTTPStatusError) else str(e)) from e

    async def remove_network(self, name: str) -> None:
        path = f"/networks/{name}"
        self._check("DELETE", path)
        try:
            r = await self._client.delete(path)
            if r.status_code not in (404, 409):  # absent, ou encore utilisé : on laisse
                r.raise_for_status()
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e

    async def logs(self, cid: str, tail: int = 200) -> AsyncIterator[tuple[str, str]]:
        """Suit les journaux : produit (flux, ligne)."""
        path = f"/containers/{cid}/logs"
        self._check("GET", path)
        tty = (await self.inspect(cid)).get("Config", {}).get("Tty", False)
        params = {"stdout": 1, "stderr": 1, "follow": 1, "tail": tail, "timestamps": 1}
        try:
            async with self._client.stream("GET", path, params=params, timeout=None) as r:
                r.raise_for_status()
                chunks = r.aiter_bytes()
                frames = _raw(chunks) if tty else _demux(chunks)
                async for item in frames:
                    yield item
        except httpx.HTTPError as e:
            raise DockerUnavailable(str(e)) from e


async def _lines(stream: str, data: bytes, buf: dict) -> AsyncIterator[tuple[str, str]]:
    buf[stream] = buf.get(stream, b"") + data
    *done, buf[stream] = buf[stream].split(b"\n")
    for line in done:
        yield stream, line.decode("utf-8", "replace").rstrip("\r")


async def _raw(chunks) -> AsyncIterator[tuple[str, str]]:
    buf: dict = {}
    async for c in chunks:
        async for item in _lines("stdout", c, buf):
            yield item


async def _demux(chunks) -> AsyncIterator[tuple[str, str]]:
    """Format multiplexé Docker : 8 octets d'en-tête (flux, 0, 0, 0, taille) puis la charge."""
    raw = b""
    buf: dict = {}
    async for c in chunks:
        raw += c
        while len(raw) >= 8:
            size = int.from_bytes(raw[4:8], "big")
            if len(raw) < 8 + size:
                break
            stream = "stderr" if raw[0] == 2 else "stdout"
            payload, raw = raw[8 : 8 + size], raw[8 + size :]
            async for item in _lines(stream, payload, buf):
                yield item
