import json

import httpx

from app.frame_proxy import clean_headers, make_app, wanted_ports


def test_clean_headers_drops_only_framing_rules():
    raw = [(b"X-Frame-Options", b"DENY"), (b"Content-Security-Policy", b"default-src 'self'; frame-ancestors 'none'"),
           (b"Transfer-Encoding", b"chunked"), (b"Set-Cookie", b"a=1")]
    assert clean_headers(raw) == [(b"Content-Security-Policy", b"default-src 'self'"), (b"Set-Cookie", b"a=1")]
    assert clean_headers([(b"content-security-policy", b"frame-ancestors 'self'")]) == []


def test_wanted_ports(tmp_path):
    f = tmp_path / "frames.json"
    assert wanted_ports(f, 10000) == set()  # fichier absent
    f.write_text(json.dumps([8085, 60000]))
    assert wanted_ports(f, 10000) == {8085}  # 70000 dépasse 65535


async def test_proxy_forwards_and_unblocks():
    seen = {}

    def upstream(req: httpx.Request):
        seen["url"], seen["host"] = str(req.url), req.headers["host"]
        async def chunks():  # corps en flux, comme une vraie app (le relais lit la réponse brute)
            yield b"pdf"
        return httpx.Response(200, headers={"X-Frame-Options": "DENY"}, content=chunks())

    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = make_app("100.64.0.1", 10000, {8085}, client)
    proxied = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("1.2.3.4", 1)), base_url="http://homelab:18085")
    # ASGITransport fixe scope["server"] d'après l'URL : port 18085 → app 8085
    r = await proxied.get("/login?x=1")
    assert r.status_code == 200 and r.content == b"pdf" and "x-frame-options" not in r.headers
    assert seen == {"url": "http://100.64.0.1:8085/login?x=1", "host": "homelab:18085"}
    other = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://homelab:18086")
    assert (await other.get("/")).status_code == 404  # port hors centre d'apps : refusé
