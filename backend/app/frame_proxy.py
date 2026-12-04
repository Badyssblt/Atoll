"""Relais d'encadrement (service « frame-proxy », réseau de l'hôte) : python -m app.frame_proxy

Beaucoup d'apps (Stirling PDF…) envoient X-Frame-Options: DENY ou une CSP « frame-ancestors » : le navigateur
refuse alors de les afficher dans une fenêtre d'Atoll. Ce relais écoute sur « port de l'app + FRAME_OFFSET »
pour chaque app web installée par le centre d'apps, et retire uniquement ces deux protections.
Un port par app : chaque app garde sa propre origine (cookies, stockage), séparée d'Atoll et des autres apps.
La liste des ports vient de frames.json, écrit par Atoll (store.py) dans le volume de données.
"""
import asyncio
import json
import os
import socket
from pathlib import Path

import httpx
import uvicorn

HOP = {b"connection", b"keep-alive", b"proxy-connection", b"transfer-encoding", b"upgrade", b"te", b"trailer"}


def clean_headers(raw: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    """En-têtes de réponse sans ce qui interdit l'encadrement ; le reste de la CSP est conservé."""
    out = []
    for k, v in raw:
        lk = k.lower()
        if lk in HOP or lk == b"x-frame-options":
            continue
        if lk == b"content-security-policy":
            v = b";".join(d for d in v.split(b";") if d.strip() and not d.strip().lower().startswith(b"frame-ancestors"))
            if not v:
                continue
        out.append((k, v))
    return out


def make_app(ip: str, offset: int, allowed: set[int], client: httpx.AsyncClient | None = None):
    client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, read=None))  # read=None : longues conversions de PDF

    async def plain(send, status: int, text: str):
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
        await send({"type": "http.response.body", "body": text.encode()})

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return  # shortcut : pas de WebSocket ; à ajouter si une app en a besoin dans une fenêtre
        target = scope["server"][1] - offset
        if target not in allowed:  # seulement les apps du centre d'apps, jamais un port quelconque de l'hôte
            return await plain(send, 404, "Aucune app sur ce port")

        async def body():
            while True:
                m = await receive()
                yield m.get("body", b"")
                if not m.get("more_body"):
                    break

        has_body = any(k.lower() in (b"content-length", b"transfer-encoding") for k, _ in scope["headers"])
        qs = scope["query_string"].decode("latin-1")
        url = f"http://{ip}:{target}{scope['raw_path'].decode('latin-1')}" + (f"?{qs}" if qs else "")
        headers = [(k, v) for k, v in scope["headers"] if k.lower() not in HOP]  # Host d'origine gardé : redirections justes
        req = client.build_request(scope["method"], url, headers=headers, content=body() if has_body else None)
        try:
            resp = await client.send(req, stream=True)
        except httpx.HTTPError:
            return await plain(send, 502, "L'app ne répond pas")
        try:
            await send({"type": "http.response.start", "status": resp.status_code, "headers": clean_headers(resp.headers.raw)})
            async for chunk in resp.aiter_raw():  # brut : la compression d'origine et Content-Length restent valables
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})
        finally:
            await resp.aclose()

    return app


def wanted_ports(path: Path, offset: int) -> set[int]:
    try:
        return {int(p) for p in json.loads(path.read_text()) if 0 < int(p) + offset <= 65535}
    except (OSError, ValueError, TypeError):
        return set()


async def main():
    ip, offset = os.getenv("STORE_BIND_IP", ""), int(os.getenv("FRAME_OFFSET", "10000"))
    path = Path(os.getenv("FRAMES_FILE", "/data/frames.json"))
    if not ip or not offset:
        print("[frame-proxy] STORE_BIND_IP ou FRAME_OFFSET vide : relais inactif", flush=True)
        await asyncio.Event().wait()
    allowed: set[int] = set()
    app = make_app(ip, offset, allowed)
    servers: dict[int, uvicorn.Server | None] = {}  # None : port déjà pris, on ne réessaie pas
    while True:
        wanted = wanted_ports(path, offset)
        for p in wanted - servers.keys():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((ip, p + offset))
            except OSError as e:
                print(f"[frame-proxy] port {p + offset} indisponible : {e}", flush=True)
                sock.close()
                servers[p] = None
                continue
            srv = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning", proxy_headers=False,
                                                server_header=False, date_header=False))  # ceux de l'app suffisent
            asyncio.create_task(srv.serve(sockets=[sock]))
            servers[p] = srv
        for p in servers.keys() - wanted:
            if srv := servers.pop(p):
                srv.should_exit = True
        allowed.clear()
        allowed.update(p for p, s in servers.items() if s)
        await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
