"""Sessions Claude Code : lecture des transcripts (lecture seule) et envoi de texte via tmux.

Les transcripts sont les fichiers JSONL de ~/.claude/projects/<dossier>/<id>.jsonl, montés en `:ro`.
Le chemin d'un transcript n'est jamais construit depuis l'entrée de l'utilisateur : on retrouve
l'identifiant dans la liste des fichiers existants.
"""
import asyncio
import base64
import json
import os
import re
import time
from pathlib import Path

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}  # pas de SVG : il peut contenir du script
SESSION_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,29}$")  # un compte Claude = un dossier ~/.claude/accounts/<nom> (CLAUDE_CONFIG_DIR)
TAIL_BYTES = 262_144
HEAD_BYTES = 131_072  # le titre généré par Claude (« ai-title ») et le premier message sont écrits au début du fichier
CHUNK_BYTES = 4_194_304
PAGE = 200  # événements envoyés d'un coup ; les plus anciens se chargent à la demande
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
        elif kind == "image":
            src = b.get("source") or {}
            if src.get("type") == "base64" and src.get("media_type") in IMAGE_TYPES and base:
                # L'image (base64, lourde) reste dans le fichier : on n'envoie qu'une référence, voir ClaudeSessions.image().
                out.append({"id": eid, "ts": ts, "kind": "image", "uuid": base, "index": i, "media": src["media_type"]})
        elif kind == "tool_use":
            ev = {"id": eid, "ts": ts, "kind": "tool", "tool_use_id": b.get("id"), **tool_summary(b.get("name", ""), b.get("input"))}
            todos = (b.get("input") or {}).get("todos") if b.get("name") == "TodoWrite" else None
            if isinstance(todos, list):  # liste de tâches de Claude, affichée au-dessus de la zone de saisie
                ev["todos"] = [{"text": clip(t.get("content") or "", 200), "status": t.get("status") or "pending"}
                               for t in todos[:50] if isinstance(t, dict)]
            out.append(ev)
        elif kind == "tool_result":
            out.append({"id": eid, "ts": ts, "kind": "result", "tool_use_id": b.get("tool_use_id"),
                        "ok": not b.get("is_error"), "text": clip(result_text(b.get("content")).strip(), 400)})
            for j, x in enumerate(b.get("content") if isinstance(b.get("content"), list) else []):
                src = x.get("source") or {} if isinstance(x, dict) and x.get("type") == "image" else {}
                if src.get("type") == "base64" and src.get("media_type") in IMAGE_TYPES and base:
                    # Image que Claude a regardée (capture lue avec Read, rendu du Model Studio…) : `sub` = rang dans le résultat.
                    out.append({"id": f"{eid}:{j}", "ts": ts, "kind": "image", "uuid": base, "index": i, "sub": j, "media": src["media_type"], "tool": True})
    return out


def meta_from(obj: dict) -> dict:
    m = {}
    # Deux titres : « custom-title » (session renommée par l'utilisateur) l'emporte sur « ai-title » (titre généré par Claude Code).
    if obj.get("type") == "custom-title" and obj.get("customTitle"):
        m["custom_title"] = obj["customTitle"]
    if obj.get("type") == "ai-title" and obj.get("aiTitle"):
        m["ai_title"] = obj["aiTitle"]
    if obj.get("type") == "summary" and obj.get("summary"):
        m["summary"] = obj["summary"]  # anciens transcripts
    if obj.get("type") == "last-prompt" and obj.get("lastPrompt"):
        m["last_prompt"] = obj["lastPrompt"]
    if obj.get("type") == "mode" and obj.get("mode"):
        m["mode"] = obj["mode"]
    elif obj.get("permissionMode"):
        m["mode"] = obj["permissionMode"]
    msg = obj.get("message") if obj.get("type") == "assistant" else None
    if isinstance(msg, dict) and isinstance(msg.get("usage"), dict) and msg.get("model") != "<synthetic>":
        u = msg["usage"]
        if msg.get("model"):
            m["model"] = msg["model"]
        # Taille du contexte = ce que Claude a relu pour ce message (entrée + cache).
        m["context"] = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    for k_src, k_dst in (("cwd", "cwd"), ("gitBranch", "branch")):
        if obj.get(k_src):
            m[k_dst] = obj[k_src]
    if obj.get("timestamp"):
        m["last_activity"] = obj["timestamp"]
    return m


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def add_usage(st: dict, obj: dict) -> None:
    """Cumule les tokens d'un message de Claude. Un message est écrit sur plusieurs lignes (une par bloc) avec le même
    `usage` : on ne le compte qu'une fois, par identifiant de message."""
    msg = obj.get("message") if obj.get("type") == "assistant" else None
    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or msg.get("id") == st["mid"]:
        return
    st["mid"] = msg.get("id")
    for k in USAGE_KEYS:
        st["usage"][k] += int(msg["usage"].get(k) or 0)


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


def read_head(path: Path, n: int) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


def read_tail(path: Path, n: int) -> tuple[bytes, bool, int]:
    size = path.stat().st_size
    with open(path, "rb") as f:
        f.seek(max(0, size - n))
        return f.read(), size > n, size


class ClaudeSessions:
    def __init__(self, home: str, clock=time.time):
        self.home = Path(home) if home else None
        self.projects = self.home / "projects" if home else None
        self.clock = clock
        self._cache: dict = {}
        self._hist: dict = {}  # transcripts déjà lus en entier (6 au plus)

    @property
    def configured(self) -> bool:
        return bool(self.projects and self.projects.is_dir())

    def accounts(self) -> list[dict]:
        """Comptes supplémentaires : un dossier par compte sous `accounts/`. « connecté » = le fichier de connexion existe."""
        if not self.configured:
            return []
        return [{"name": d.name, "logged": (d / ".credentials.json").is_file()}
                for d in sorted((self.home / "accounts").glob("*")) if d.is_dir() and ACCOUNT_RE.match(d.name)]

    def roots(self) -> list[Path]:
        """Dossiers `projects` du compte par défaut puis de chaque compte supplémentaire."""
        return [self.projects, *(self.home / "accounts" / a["name"] / "projects" for a in self.accounts())] if self.configured else []

    def account_of(self, path: Path) -> str:
        """Compte qui possède ce transcript ('' = compte par défaut) : sa reprise (`--resume`) ne marche qu'avec ce compte."""
        return "" if path.parent.parent == self.projects else path.parent.parent.parent.name

    def find(self, sid: str) -> Path | None:
        if not self.configured or not SESSION_RE.match(sid):
            return None
        return next((p for r in self.roots() for p in r.glob(f"*/{sid}.jsonl")), None)

    def meta(self, path: Path) -> dict:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if (hit := self._cache.get(key)) is not None:
            return hit
        tail, partial, size = read_tail(path, TAIL_BYTES)
        # Début du fichier (titre IA, vrai premier message, identité de la conversation) puis fin (renommage, dernier message, mode).
        objs = parse_lines(read_head(path, HEAD_BYTES), False)
        head_len = len(objs)
        if size > TAIL_BYTES + HEAD_BYTES:
            objs += parse_lines(tail, partial)
        elif size > HEAD_BYTES:  # les deux zones se recouvrent : on lit simplement tout ce qui dépasse la tête
            objs = parse_lines(read_head(path, size), False)
            head_len = len(objs)
        meta, preview, first, replies, root = {}, "", "", 0, None
        for i, obj in enumerate(objs):
            meta.update(meta_from(obj))
            if root is None and obj.get("type") in ("user", "assistant") and obj.get("uuid") and not obj.get("isMeta"):
                root = obj["uuid"]  # une reprise (--resume) recopie l'historique : même racine que la session d'origine
            for e in events_from(obj):
                if e["kind"] in ("user", "assistant"):
                    preview = e["text"]
                    replies += e["kind"] == "assistant"
                if e["kind"] == "user" and not first and i < head_len:
                    first = e["text"]
        title = (meta.get("custom_title") or meta.get("ai_title") or meta.get("summary") or first or meta.get("last_prompt")
                 or Path(meta.get("cwd", path.parent.name)).name)
        res = {"id": path.stem, "title": clip(title, 70), "renamed": bool(meta.get("custom_title")), "cwd": meta.get("cwd"),
               "account": self.account_of(path), "branch": meta.get("branch"), "model": meta.get("model"), "context": meta.get("context"), "mode": meta.get("mode"), "mode_label": MODE_LABELS.get(meta.get("mode"), meta.get("mode")),
               "last_activity": meta.get("last_activity"), "preview": clip(preview, 140), "root": root,
               "real": bool(first and replies),  # une vraie conversation : un message de l'utilisateur et une réponse de Claude
               "active": self.clock() - st.st_mtime < ACTIVE_SECONDS}
        if len(self._cache) > 500:
            self._cache.clear()
        self._cache[key] = res
        return res

    def list(self, days: float = 14, limit: int = 60) -> list[dict]:
        """Sessions récentes, la plus récente d'abord : sans les fichiers vides ou sans réponse, et une seule entrée par conversation
        (une session reprise avec --resume est un nouveau fichier qui recopie l'ancien : on garde le plus récent)."""
        if not self.configured:
            return []
        cutoff = self.clock() - days * 86400
        files = [(p.stat().st_mtime, p) for r in self.roots() for p in r.glob("*/*.jsonl")]
        files = sorted((f for f in files if f[0] >= cutoff), key=lambda f: f[0], reverse=True)
        out, roots = [], {}
        for _, p in files:
            m = self.meta(p)
            if not m["real"]:
                continue
            if m["root"] and m["root"] in roots:
                roots[m["root"]]["resumed"] += 1
                continue
            m = {**m, "resumed": 0}
            if m["root"]:
                roots[m["root"]] = m
            out.append(m)
            if len(out) >= limit:
                break
        return out

    def image(self, path: Path, uuid: str, index: int, sub: int | None = None) -> tuple[bytes, str] | None:
        """Octets et type de l'image n°`index` du message `uuid` (relue dans le transcript, jamais mise en mémoire).
        `sub` : rang de l'image dans le résultat d'outil n°`index` (images que Claude a regardées)."""
        if not SESSION_RE.match(uuid):
            return None
        needle = uuid.encode()
        with open(path, "rb") as f:
            for raw in f:
                if needle not in raw:
                    continue
                for obj in parse_lines(raw, False):
                    content = (obj.get("message") or {}).get("content")
                    if obj.get("uuid") == uuid and isinstance(content, list) and 0 <= index < len(content):
                        b = content[index]
                        if sub is not None:
                            inner = b.get("content") if isinstance(b, dict) and b.get("type") == "tool_result" else None
                            b = inner[sub] if isinstance(inner, list) and 0 <= sub < len(inner) else None
                        src = b.get("source") or {} if isinstance(b, dict) and b.get("type") == "image" else {}
                        if src.get("type") == "base64" and src.get("media_type") in IMAGE_TYPES:
                            try:
                                return base64.b64decode(src.get("data") or "", validate=True), src["media_type"]
                            except ValueError:
                                return None
        return None

    def _load(self, path: Path) -> dict:
        """Tous les événements du transcript, du début à la dernière ligne complète. Relu seulement depuis la fin déjà lue."""
        size = path.stat().st_size
        st = self._hist.get(str(path))
        if st is None or st["offset"] > size:  # première lecture, ou fichier remplacé / tronqué
            st = {"offset": 0, "events": [], "usage": dict.fromkeys(USAGE_KEYS, 0), "mid": None}
        with open(path, "rb") as f:
            f.seek(st["offset"])
            buf = b""
            while chunk := f.read(CHUNK_BYTES):
                buf += chunk
                *whole, buf = buf.split(b"\n")
                for obj in parse_lines(b"\n".join(whole), False):
                    st["events"] += events_from(obj)
                    add_usage(st, obj)
                st["offset"] += sum(len(x) + 1 for x in whole)
        self._hist.pop(str(path), None)  # le plus récemment lu passe en dernier : c'est le plus ancien qui sort
        if len(self._hist) >= 6:
            self._hist.pop(next(iter(self._hist)))
        self._hist[str(path)] = st
        return st

    def history(self, path: Path, limit: int = PAGE, before: int | None = None) -> dict:
        """Les `limit` événements qui précèdent l'index `before` (par défaut : les derniers). `start` = index du premier renvoyé :
        les index ne changent pas quand la conversation s'allonge, on s'en sert pour charger la suite vers le début."""
        st = self._load(path)
        events = st["events"]
        end = len(events) if before is None else max(0, min(before, len(events)))
        start = max(0, end - limit)
        return {"events": events[start:end], "offset": st["offset"], "start": start, "total": len(events), "usage": dict(st["usage"])}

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
