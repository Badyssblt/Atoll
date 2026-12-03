"""Sessions Claude Code : lecture des transcripts (lecture seule) et envoi de texte via tmux.

Les transcripts sont les fichiers JSONL de ~/.claude/projects/<dossier>/<id>.jsonl, montés en `:ro`.
Le chemin d'un transcript n'est jamais construit depuis l'entrée de l'utilisateur : on retrouve
l'identifiant dans la liste des fichiers existants.
"""
import asyncio
import json
import os
import re
import time
from pathlib import Path

SESSION_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
TAIL_BYTES = 262_144
HISTORY_BYTES = 1_572_864
ACTIVE_SECONDS = 600
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "tmux"}
TEST_RE = re.compile(r"\b(pytest|vitest|jest|npm (run )?test|pnpm (run )?test|yarn test|cargo test|go test|dotnet test|unittest)\b")
CATEGORY = {"Read": "read", "Glob": "search", "Grep": "search", "Edit": "edit", "MultiEdit": "edit",
            "NotebookEdit": "edit", "Write": "write", "Bash": "command", "PowerShell": "command"}
NOISE_PREFIXES = ("<command-", "<local-command", "<system-reminder", "<ide_", "Caveat:")
MODE_LABELS = {"default": "Manuel", "acceptEdits": "Édition auto", "plan": "Plan", "auto": "Auto",
               "dontAsk": "Sans demande", "bypassPermissions": "Sans permission"}


def clip(value, n: int) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


def tool_summary(name: str, inp: dict) -> dict:
    inp = inp if isinstance(inp, dict) else {}
    cat = CATEGORY.get(name, "other")
    if cat in ("read", "edit", "write"):
        target = inp.get("file_path") or inp.get("notebook_path") or ""
    elif cat == "command":
        target = inp.get("command") or ""
    elif cat == "search":
        target = inp.get("pattern") or ""
    else:
        target = ""
    out = {"tool": name, "category": cat, "target": clip(target, 300)}
    if cat == "command" and TEST_RE.search(target):
        out["test"] = True
    return out


def result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def events_from(obj: dict) -> list[dict]:
    """Une ligne de transcript → événements d'interface (messages, outils, résultats)."""
    typ, msg = obj.get("type"), obj.get("message")
    if typ not in ("user", "assistant") or not isinstance(msg, dict) or obj.get("isMeta"):
        return []
    ts, base = obj.get("timestamp"), obj.get("uuid") or ""
    content, out = msg.get("content"), []
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for i, b in enumerate(content or []):
        if not isinstance(b, dict):
            continue
        eid, kind = f"{base}:{i}", b.get("type")
        if kind == "text":
            text = (b.get("text") or "").strip()
            if not text or text.startswith(NOISE_PREFIXES):
                continue
            out.append({"id": eid, "ts": ts, "kind": "user" if typ == "user" else "assistant", "text": clip(text, 6000)})
        elif kind == "tool_use":
            out.append({"id": eid, "ts": ts, "kind": "tool", "tool_use_id": b.get("id"),
                        **tool_summary(b.get("name", ""), b.get("input"))})
        elif kind == "tool_result":
            out.append({"id": eid, "ts": ts, "kind": "result", "tool_use_id": b.get("tool_use_id"),
                        "ok": not b.get("is_error"), "text": clip(result_text(b.get("content")).strip(), 400)})
    return out


def meta_from(obj: dict) -> dict:
    m = {}
    if obj.get("type") == "custom-title" and obj.get("customTitle"):
        m["title"] = obj["customTitle"]
    if obj.get("type") == "last-prompt" and obj.get("lastPrompt"):
        m["last_prompt"] = obj["lastPrompt"]
    if obj.get("type") == "mode" and obj.get("mode"):
        m["mode"] = obj["mode"]
    elif obj.get("permissionMode"):
        m["mode"] = obj["permissionMode"]
    for k_src, k_dst in (("cwd", "cwd"), ("gitBranch", "branch")):
        if obj.get(k_src):
            m[k_dst] = obj[k_src]
    if obj.get("timestamp"):
        m["last_activity"] = obj["timestamp"]
    return m


def parse_lines(raw: bytes, drop_first: bool) -> list[dict]:
    lines = raw.split(b"\n")
    if drop_first:
        lines = lines[1:]  # première ligne probablement coupée
    out = []
    for line in lines:
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def read_tail(path: Path, n: int) -> tuple[bytes, bool, int]:
    size = path.stat().st_size
    with open(path, "rb") as f:
        f.seek(max(0, size - n))
        return f.read(), size > n, size


class ClaudeSessions:
    def __init__(self, home: str, clock=time.time):
        self.projects = Path(home) / "projects" if home else None
        self.clock = clock
        self._cache: dict = {}

    @property
    def configured(self) -> bool:
        return bool(self.projects and self.projects.is_dir())

    def find(self, sid: str) -> Path | None:
        if not self.configured or not SESSION_RE.match(sid):
            return None
        return next(iter(self.projects.glob(f"*/{sid}.jsonl")), None)

    def meta(self, path: Path) -> dict:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if (hit := self._cache.get(key)) is not None:
            return hit
        raw, partial, _ = read_tail(path, TAIL_BYTES)
        meta, preview, first = {}, "", ""
        for obj in parse_lines(raw, partial):
            meta.update(meta_from(obj))
            for e in events_from(obj):
                if e["kind"] in ("user", "assistant"):
                    preview = e["text"]
                if e["kind"] == "user" and not first:
                    first = e["text"]
        title = meta.get("title") or first or meta.get("last_prompt") or Path(meta.get("cwd", path.parent.name)).name
        res = {"id": path.stem, "title": clip(title, 70), "cwd": meta.get("cwd"), "branch": meta.get("branch"),
               "mode": meta.get("mode"), "mode_label": MODE_LABELS.get(meta.get("mode"), meta.get("mode")),
               "last_activity": meta.get("last_activity"), "preview": clip(preview, 140),
               "active": self.clock() - st.st_mtime < ACTIVE_SECONDS}
        if len(self._cache) > 500:
            self._cache.clear()
        self._cache[key] = res
        return res

    def list(self, days: float = 3, limit: int = 30) -> list[dict]:
        if not self.configured:
            return []
        cutoff = self.clock() - days * 86400
        files = [(p.stat().st_mtime, p) for p in self.projects.glob("*/*.jsonl")]
        files = sorted((f for f in files if f[0] >= cutoff), key=lambda f: f[0], reverse=True)[:limit]
        return [self.meta(p) for _, p in files]

    def history(self, path: Path, limit: int = 150) -> dict:
        raw, partial, size = read_tail(path, HISTORY_BYTES)
        events, meta = [], {}
        for obj in parse_lines(raw, partial):
            meta.update(meta_from(obj))
            events += events_from(obj)
        return {"events": events[-limit:], "offset": size, "meta": meta}

    async def follow(self, path: Path, offset: int, interval: float = 1.0):
        """Produit (événements, méta) à chaque ajout dans le fichier. Gère la ligne partielle de fin."""
        buf = b""
        while True:
            try:
                size = path.stat().st_size
            except OSError:
                return
            if size < offset:  # fichier remplacé ou tronqué
                offset, buf = 0, b""
            if size > offset:
                with open(path, "rb") as f:
                    f.seek(offset)
                    buf += f.read(size - offset)
                offset = size
                *whole, buf = buf.split(b"\n")
                events, meta = [], {}
                for obj in parse_lines(b"\n".join(whole), False):
                    meta.update(meta_from(obj))
                    events += events_from(obj)
                if events or meta:
                    yield events, meta
            await asyncio.sleep(interval)


def parse_panes(out: str) -> list[dict]:
    panes = []
    for line in out.splitlines():
        p = line.split("\t")
        if len(p) == 4 and p[0].startswith("%"):
            panes.append({"pane": p[0], "session": p[1], "path": os.path.normpath(p[2]), "command": p[3]})
    return panes


def pick_panes(panes: list[dict], cwd: str | None) -> list[dict]:
    """Terminaux tmux qui peuvent héberger la session : même dossier ; on écarte les simples shells s'il y a le choix."""
    if not cwd:
        return []
    same = [p for p in panes if p["path"] == os.path.normpath(cwd)]
    busy = [p for p in same if p["command"] not in SHELLS]
    return busy or same


def clean_text(text: str, limit: int = 4000) -> str:
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    return re.sub(r"\s*\n\s*", " ", text).strip()[:limit]
