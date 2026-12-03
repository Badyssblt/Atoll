import asyncio
import json

from app.live import merged


async def src(*items, then_wait=True):
    for i in items:
        yield i
    if then_wait:
        await asyncio.sleep(30)


def test_events_are_named_and_pings_dropped():
    async def go():
        got = []
        g = merged({"services": lambda: src(": ping\n\n", 'data: {"a": 1}\n\n'), "system": lambda: src('data: {"b": 2}\n\n')}, ping=0.05)
        async for chunk in g:
            got.append(chunk)
            if len([c for c in got if c.startswith("event:")]) == 2:
                break
        await g.aclose()
        return got

    got = asyncio.run(go())
    events = {c.split("\n")[0]: json.loads(c.split("data: ")[1]) for c in got if c.startswith("event:")}
    assert events == {"event: services": {"a": 1}, "event: system": {"b": 2}}


def test_keepalive_when_idle_and_sources_released():
    closed = []

    async def source():
        try:
            await asyncio.sleep(30)
            yield "data: {}\n\n"
        finally:
            closed.append(True)

    async def go():
        g = merged({"x": source}, ping=0.05)
        first = await g.__anext__()
        await g.aclose()
        await asyncio.sleep(0)
        return first

    assert asyncio.run(go()) == ": ping\n\n"
    assert closed == [True]
