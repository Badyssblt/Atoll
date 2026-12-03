#!/usr/bin/env python3
"""Hook Claude Code `PermissionRequest` : relaie la demande à homelab-ui et attend la décision.

Installation (dans ~/.claude/settings.json de l'hôte) :
  {"hooks": {"PermissionRequest": [{"hooks": [{"type": "command", "timeout": 580,
     "command": "python3 /chemin/homelab_permission_hook.py"}]}]}}
Variables d'environnement : HOMELAB_UI_URL (ex. http://100.x.y.z:8080), HOMELAB_UI_TOKEN (= HOOK_TOKEN du serveur).

Règle de sûreté : en cas de doute (application injoignable, délai dépassé, réponse inattendue), le script
ne décide RIEN et sort avec 0 : Claude Code affiche alors sa demande habituelle dans le terminal.
Il n'écrit jamais autre chose qu'une décision explicite « allow » ou « deny » sur la sortie standard.
"""
import json
import os
import sys
import urllib.request

WAIT = float(os.environ.get("HOMELAB_UI_WAIT", "570"))


def decide(payload: dict, url: str, token: str, wait: float = WAIT) -> dict | None:
    req = urllib.request.Request(
        url.rstrip("/") + "/api/hook/permission", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Hook-Token": token}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=wait) as r:
            answer = json.load(r)
    except Exception:
        return None
    behavior = answer.get("behavior") if isinstance(answer, dict) else None
    if behavior not in ("allow", "deny"):
        return None
    decision = {"behavior": behavior}
    if behavior == "deny":
        decision["message"] = str(answer.get("message") or "Refusé depuis homelab-ui")
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


def main() -> int:
    url, token = os.environ.get("HOMELAB_UI_URL"), os.environ.get("HOMELAB_UI_TOKEN")
    if not url or not token:
        return 0
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    out = decide(payload, url, token)
    if out:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
