import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / "hook" / "homelab_permission_hook.py"
spec = importlib.util.spec_from_file_location("hook", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def serve(answer, status=200):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["token"] = self.headers.get("X-Hook-Token")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}", seen


def test_allow_and_deny_format():
    srv, url, seen = serve({"behavior": "allow"})
    out = hook.decide({"tool_name": "Bash"}, url, "tok", 5)
    srv.shutdown()
    assert out == {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
    assert seen["token"] == "tok" and seen["body"]["tool_name"] == "Bash"
    srv, url, _ = serve({"behavior": "deny", "message": ""})
    out = hook.decide({}, url, "tok", 5)
    srv.shutdown()
    assert out["hookSpecificOutput"]["decision"] == {"behavior": "deny", "message": "Refusé depuis homelab-ui"}


def test_no_decision_in_every_doubtful_case():
    srv, url, _ = serve({"behavior": "none"})
    assert hook.decide({}, url, "t", 5) is None
    srv.shutdown()
    srv, url, _ = serve({"behavior": "allow"}, status=401)
    assert hook.decide({}, url, "t", 5) is None  # 401 : exception HTTP, aucune décision
    srv.shutdown()
    srv, url, _ = serve(["allow"])
    assert hook.decide({}, url, "t", 5) is None
    srv.shutdown()
    assert hook.decide({}, "http://127.0.0.1:1", "t", 1) is None  # injoignable


def run(stdin, env):
    return subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, timeout=20,
                          env={**{k: v for k, v in os.environ.items() if not k.startswith("HOMELAB")}, **env})


def test_script_end_to_end_and_silent_without_config():
    srv, url, _ = serve({"behavior": "allow"})
    r = run('{"tool_name":"Bash"}', {"HOMELAB_UI_URL": url, "HOMELAB_UI_TOKEN": "t"})
    srv.shutdown()
    assert r.returncode == 0 and json.loads(r.stdout)["hookSpecificOutput"]["decision"]["behavior"] == "allow"
    for env in ({}, {"HOMELAB_UI_URL": "http://127.0.0.1:1", "HOMELAB_UI_TOKEN": "t", "HOMELAB_UI_WAIT": "1"}):
        r = run('{"tool_name":"Bash"}', env)
        assert r.returncode == 0 and r.stdout == ""
    assert run("pas du json", {"HOMELAB_UI_URL": "x", "HOMELAB_UI_TOKEN": "t"}).stdout == ""
