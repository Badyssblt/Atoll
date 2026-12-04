"""Un seul flux SSE pour les flux permanents (services, système, demandes de permission, mises à jour d'Atoll).

Les navigateurs n'ouvrent que 6 connexions HTTP/1.1 par serveur : avec trois flux par onglet, deux onglets
suffisaient à bloquer toutes les autres requêtes. Ici chaque événement porte le nom de son flux d'origine
(`event: services`, `event: system`, `event: permissions`, `event: update`).
"""
import asyncio
from collections.abc import AsyncIterator, Callable


async def merged(streams: dict[str, Callable[[], AsyncIterator[str]]], ping: float = 15.0) -> AsyncIterator[str]:
    q: asyncio.Queue[str] = asyncio.Queue()

    async def pump(name: str, gen: AsyncIterator[str]):
        async for chunk in gen:
            if chunk.startswith("data: "):  # les « : ping » des flux d'origine sont remplacés par le nôtre
                await q.put(f"event: {name}\n{chunk}")

    tasks = [asyncio.create_task(pump(n, make())) for n, make in streams.items()]
    try:
        while True:
            try:
                yield await asyncio.wait_for(q.get(), timeout=ping)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
