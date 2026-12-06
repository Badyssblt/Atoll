"""Demandes de permission de Claude Code, relayées par un hook `PermissionRequest`.

Le hook (hook/homelab_permission_hook.py) poste la demande ici et attend la décision. Si personne ne
répond avant le délai, ou si l'application est injoignable, le hook ne décide rien : Claude Code
affiche alors sa demande habituelle dans le terminal. L'interface ne peut donc qu'autoriser ou refuser
ce que Claude demande, jamais déclencher une action.
"""
import asyncio
import hmac
import json
import time
import uuid

from .claude import clip, tool_summary

MAX_PENDING = 50
RECENT = 30


class PermissionBroker:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.pending: dict[str, dict] = {}
        self._futures: dict[str, asyncio.Future] = {}
        self.recent: list[dict] = []
        self._subs: set[asyncio.Queue] = set()
        self.notify = None  # async (demande) : Web Push vers la PWA
        self._tasks: set[asyncio.Task] = set()

    def view(self) -> dict:
        return {"pending": [self.public(r) for r in self.pending.values()], "recent": self.recent}

    @staticmethod
    def public(r: dict) -> dict:
        return {k: r[k] for k in ("id", "session_id", "tool", "category", "target", "detail", "cwd", "mode", "created")}

    def _publish(self) -> None:
        snap = self.view()
        for q in self._subs:
            if q.full():
                q.get_nowait()
            q.put_nowait(snap)

    async def request(self, payload: dict, timeout: float) -> dict:
        """Bloque jusqu'à la décision. Retourne {"behavior": "allow"|"deny"|"none", "message"?}."""
        if len(self.pending) >= MAX_PENDING:
            return {"behavior": "none"}
        tool = str(payload.get("tool_name", ""))[:80]
        inp = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        summ = tool_summary(tool, inp)
        rid = uuid.uuid4().hex[:12]
        self.pending[rid] = {
            "id": rid, "session_id": str(payload.get("session_id", ""))[:40], "tool": tool,
            "category": summ["category"], "target": summ["target"] or clip(inp, 300),
            "detail": clip(inp.get("description") or inp.get("content") or inp.get("new_string") or "", 600),
            "cwd": str(payload.get("cwd", ""))[:300], "mode": payload.get("permission_mode"),
            "created": int(self.clock()),
        }
        fut = asyncio.get_running_loop().create_future()
        self._futures[rid] = fut
        self._publish()
        if self.notify:  # en tâche de fond : le hook n'attend pas les services de push
            task = asyncio.create_task(self.notify(self.public(self.pending[rid])))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return {"behavior": "none"}
        finally:  # aussi si le hook a raccroché
            done = self.pending.pop(rid, None)
            self._futures.pop(rid, None)
            if done and (fut.cancelled() or not fut.done()):
                self._remember(done, "expired")
            self._publish()

    def _remember(self, req: dict, outcome: str, who: str = "") -> None:
        self.recent.insert(0, {**self.public(req), "outcome": outcome, "by": who, "at": int(self.clock())})
        del self.recent[RECENT:]

    def decide(self, rid: str, behavior: str, who: str, message: str = "") -> dict | None:
        fut, req = self._futures.get(rid), self.pending.get(rid)
        if not fut or not req or fut.done() or behavior not in ("allow", "deny"):
            return None
        self._remember(req, "allowed" if behavior == "allow" else "denied", who)
        fut.set_result({"behavior": behavior, "message": clip(message, 300)})
        return req

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self._subs.add(q)
        try:
            yield f"data: {json.dumps(self.view())}\n\n"
            while True:
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), timeout=15))}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subs.discard(q)


def token_ok(expected: str, given: str | None) -> bool:
    return bool(expected) and bool(given) and hmac.compare_digest(expected, given)
