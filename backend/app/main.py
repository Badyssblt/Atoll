import asyncio
import json
import os
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocketException
from starlette.requests import HTTPConnection
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audit import Audit
from .collector import Collector
from .config import Settings
from .alerts import Alerts
from .events import Events, make_router as events_router
from .push import Push, make_router as push_router
from .system import UpdateWatch, make_router as system_router
from .terminal import Tmux, make_router as terminal_router
from .auth import COOKIE, Auth, make_router as auth_router
from .files import FileStore, make_admin_scope, make_router as files_router, make_scope
from .netshare import NetShares, make_router as netshare_router
from .hostsvc import HostServices, make_router as hostsvc_router
from .aptup import make_router as apt_router
from .perf import TempLog, make_router as perf_router
from .power import PowerReader, parse_upsc
from .trash import Trash, make_router as trash_router
from .shares import Shares, make_router as shares_router
from .backup import Backups, make_router as backups_router
from .docker_client import ACTIONS, DockerClient, DockerUnavailable
from .live import merged
from .monitor import SystemMonitor
from .agent import Agents, Runner, make_router as agent_router
from .claude import ClaudeSessions
from .claude_api import make_router as claude_router
from .permissions import PermissionBroker
from .prefs import Prefs, make_router as settings_router, set_timezone
from .store import AppStore, CustomApps, Secrets, load_catalog, make_router as store_router
from .tailnet import Access, make_router as tailnet_router
from .traefik import Routes, make_router as traefik_router
from .usage import make_router as usage_router
from .storage import make_router as storage_router
from .battery import make_router as battery_router
from .wifi import make_router as wifi_router
from .netctl import Speed, make_router as net_router
from .expose import make_router as expose_router
from .offsite import make_router as offsite_router, problem as offsite_problem, read_state as offsite_state
from .oidc import make_router as oidc_router
from .sso import Authentik

DESTRUCTIVE = ("stop", "restart")
OPEN = {("POST", "/api/hook/permission"), ("GET", "/api/store")}  # exceptions à la garde administrateur


class ActionBody(BaseModel):
    confirm: bool = False


def actor_of(request: Request) -> str:
    # `tailscale serve` ajoute l'identité de l'utilisateur dans cet en-tête.
    return request.headers.get("tailscale-user-login") or "tailnet"


def mount_writable(path: str) -> bool:
    """Le disque monté à `path` est-il monté en lecture-écriture ? (Sans statvfs, par exemple sous Windows : oui.)"""
    try:
        return not os.statvfs(path).f_flag & os.ST_RDONLY
    except (AttributeError, OSError):
        return True


def sse(data: dict, event: str | None = None) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data)}\n\n"


def create_app(settings: Settings | None = None, docker: DockerClient | None = None, poll: bool = True,
               monitor: SystemMonitor | None = None, tmux: Tmux | None = None,
               claude: ClaudeSessions | None = None, broker: PermissionBroker | None = None, runner: Runner | None = None,
               hostsvc: HostServices | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    docker = docker or DockerClient(settings.docker_url)
    collector = Collector(docker, settings.poll_interval, settings.max_concurrency, settings.protected)
    audit = Audit(settings.db_path)
    auth = Auth(settings.db_path, settings.admin_user, settings.admin_password, settings.setup_code)
    if auth.setup_pending:  # sans administrateur : le code d'installation se trouve dans les journaux du conteneur
        print(f"[atoll] Installation : code d'installation {auth.setup_code}", flush=True)
    prefs = Prefs(settings.db_path)
    trash_dir = settings.trash_dir or (str(Path(tempfile.gettempdir()) / f"atoll-trash-{os.getpid()}") if settings.db_path == ":memory:"
                                       else str(Path(settings.db_path).parent / "trash"))
    trash = Trash(settings.db_path, trash_dir, settings.trash_days)
    shares = Shares(settings.db_path)
    updates = UpdateWatch(ctl_dir=settings.ctl_dir)
    templog = TempLog(settings.db_path)
    monitor = monitor or SystemMonitor(settings.host_proc, settings.host_sys, settings.disks,
                                       interval=settings.monitor_interval, nvidia_smi=settings.nvidia_smi,
                                       smart_dir=str(Path(settings.ctl_dir) / "smart") if settings.ctl_dir else "")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def housekeeping():  # tâches de fond : sauvegardes planifiées, purge de la corbeille et des liens expirés
            last_purge = 0.0
            while True:
                await backups.tick()
                if alerts:
                    await alerts.tick()
                if time.monotonic() - last_purge > 3600:
                    last_purge = time.monotonic()
                    await asyncio.to_thread(trash.purge_old)
                    await asyncio.to_thread(shares.purge_expired)
                await asyncio.sleep(30)
        chores = watcher = temps = None
        if poll:
            collector.start()
            monitor.start()
            chores = asyncio.create_task(housekeeping())
            watcher = asyncio.create_task(updates.run())
            temps = asyncio.create_task(templog.run(monitor))
        yield
        if chores:
            chores.cancel()
        if watcher:
            watcher.cancel()
        if temps:
            temps.cancel()
        await backups.wait_idle(5)  # laisse finir une sauvegarde en cours avant de fermer les bases
        await collector.stop()
        await monitor.stop()
        audit.close()
        events.close()
        push.close()
        auth.close()
        trash.close()
        shares.close()
        backups.close()
        prefs.close()
        templog.close()

    app = FastAPI(title="Atoll", lifespan=lifespan)
    app.state.collector = collector
    app.state.audit = audit
    app.state.monitor = monitor
    app.state.trash = trash
    app.state.shares = shares
    upload_max = settings.max_upload_mb * 1024**2
    # Invité : le dossier partagé, en lecture seule dès que la connexion existe (sinon comportement d'origine).
    guest_files = FileStore(settings.files_root, settings.files_writable and not settings.read_only and not auth.enabled,
                            upload_max)
    auth.on_enable.append(lambda: setattr(guest_files, "writable", False))  # la connexion vient d'être créée : invité en lecture seule
    host_writable = mount_writable(settings.files_host_root) if settings.files_host_root else False
    saved = prefs.stored()
    want_write = saved.get("host_write", settings.files_host_write)
    if "trash_days" in saved:
        trash.days = saved["trash_days"]
    if "timezone" in saved:
        try:
            set_timezone(saved["timezone"])
        except Exception:  # noqa: BLE001 — un fuseau devenu inconnu ne doit pas empêcher le démarrage
            pass
    if settings.files_host_root:
        admin_files = FileStore(settings.files_host_root, want_write and host_writable and not settings.read_only, upload_max,
                                host=True, deny=settings.files_deny, share_path=settings.files_share_path)
    else:
        admin_files = FileStore(settings.files_root, settings.files_writable and not settings.read_only, upload_max)
    app.include_router(auth_router(auth, audit, actor_of))
    scope = make_scope(guest_files, admin_files, auth, actor_of)

    def current_prefs() -> dict:
        return {"trash_days": trash.days, "timezone": os.environ.get("TZ") or "UTC",
                "host_write": bool(settings.files_host_root) and admin_files.writable}

    def apply_pref(key: str, value) -> None:
        if key == "trash_days":
            trash.days = value
        elif key == "timezone":
            set_timezone(value)
        elif key == "host_write" and settings.files_host_root:
            admin_files.writable = bool(value) and host_writable and not settings.read_only

    def settings_info(logged: bool) -> dict:
        return {"host_mounted": bool(settings.files_host_root), "host_writable": host_writable, "read_only": settings.read_only,
                "env_password": auth.env_managed, "login": auth.enabled, "terminal": bool(settings.tmux_socket),
                "claude": bool(settings.claude_home), "store": apps.enabled, "install_dir": settings.install_dir or "/opt/atoll",
                "hook": {"configured": bool(settings.hook_token), "token": settings.hook_token if logged else None}}
    backups = Backups(settings.db_path, {"share": guest_files, **({"host": admin_files} if admin_files.host else {})}, audit)
    app.state.backups = backups
    events = Events(settings.db_path)
    push = Push(settings.db_path)
    app.state.push = push
    alerts = Alerts(settings.ntfy_url, settings.disk_alert_percent, monitor, collector, backups, temp_celsius=settings.temp_alert_celsius, events=events,
                    offsite=lambda: offsite_problem(offsite_state(settings.ctl_dir)) if settings.ctl_dir else None,
                    push=lambda title, text: push.notify(title, text, app="journaux", tag="alerte"))
    app.include_router(files_router(guest_files, admin_files, auth, audit, actor_of, trash=trash))
    app.include_router(trash_router(trash, scope, audit, settings.read_only))
    app.include_router(usage_router(scope))
    app.include_router(backups_router(backups, scope, auth, audit, settings.read_only))
    app.include_router(shares_router(shares, {"share": guest_files, **({"host": admin_files} if admin_files.host else {})},
                                     scope, auth, audit, settings.read_only))
    tmux = tmux or Tmux(settings.tmux_socket, settings.tmux_bin)
    admin_scope = make_admin_scope(scope, auth)

    def is_admin(conn: HTTPConnection) -> bool:
        s = auth.who(conn.cookies.get(COOKIE))
        return not auth.enabled or bool(s and s[1] == "admin")

    def need_admin(conn: HTTPConnection) -> None:
        """Terminal, Claude, Docker, Centre d'apps : administrateur seulement dès que la connexion existe."""
        # Le hook s'authentifie par son jeton ; la liste des apps installées garnit le lanceur des invités.
        if (conn.scope.get("method"), conn.url.path) in OPEN or is_admin(conn):
            return
        if conn.scope["type"] == "websocket":
            raise WebSocketException(4403, "Réservé à l'administrateur")
        raise HTTPException(403, "Réservé à l'administrateur")
    admin_only = [Depends(need_admin)]
    app.include_router(system_router(settings.files_host_root, ctl_dir=settings.ctl_dir, audit=audit, read_only=settings.read_only,
                                     watch=updates, guard=lambda request: admin_scope(request)[1]))
    app.include_router(perf_router(templog, str(Path(settings.host_sys) / "devices/system/cpu"), settings.ctl_dir,
                                   lambda request: admin_scope(request)[1], audit, settings.read_only))
    app.include_router(events_router(events, lambda request: admin_scope(request)[1]))
    app.include_router(push_router(push, lambda request: admin_scope(request)[1], audit, actor_of))
    app.include_router(apt_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit, settings.read_only))
    app.include_router(storage_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit, settings.read_only))
    app.include_router(terminal_router(tmux, audit, actor_of, settings.read_only), dependencies=admin_only)
    claude = claude or ClaudeSessions(settings.claude_home)
    broker = broker or PermissionBroker()
    broker.notify = push.permission
    frames = str(Path(settings.db_path).parent / "frames.json") if settings.frame_offset and settings.db_path != ":memory:" else None
    apps = AppStore(docker, load_catalog(settings.store_catalog), settings.store_data_root, settings.store_bind_ip,
                    settings.frame_offset, frames, settings.store_network, Secrets(settings.db_path), CustomApps(settings.db_path))
    app.state.store = apps
    app.include_router(settings_router(prefs, current_prefs, apply_pref, settings_info, scope, auth, audit, settings.read_only))
    routes = Routes(settings.db_path, str(Path(settings.traefik_dir) / "atoll.yml") if settings.traefik_dir else "", settings.store_bind_ip)
    routes.render()  # le fichier suit la base dès le démarrage (domaine ou noms changés hors de l'interface)
    app.state.routes = routes
    app.include_router(store_router(apps, audit, actor_of, settings.read_only, collector.refresh, routes), dependencies=admin_only)
    app.include_router(traefik_router(routes, docker, audit, actor_of, settings.read_only), dependencies=admin_only)

    async def web_apps() -> list[dict]:
        return [{"id": v["id"], "name": v["name"], "web_port": v["web_port"]} for v in await apps.view() if v["installed"] and v["web_port"]]
    app.include_router(expose_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit, web_apps, settings.read_only))
    netshares = NetShares(settings.db_path, docker, admin_files if admin_files.host else None, settings.store_bind_ip)
    app.include_router(netshare_router(netshares, audit, actor_of, settings.read_only, guard=lambda request: admin_scope(request)[1]))
    hostsvc = hostsvc or HostServices(str(Path(settings.ctl_dir) / "services.sock") if settings.ctl_dir else "")

    async def nut_read() -> list[dict]:
        if not hostsvc.configured:
            return []
        reply = await hostsvc.call({"op": "ups"}, 8)
        return [u for x in reply.get("ups", []) if (u := parse_upsc(x["name"], x["text"]))]
    if getattr(monitor, "power", None) is None:
        monitor.power = PowerReader(settings.host_sys, nut_read)
    async def provision_atoll(extra_host: str) -> dict:
        access = await apps.authentik()
        return await Authentik(*access).provision("atoll", "Atoll", "/api/auth/oidc/callback", settings.store_bind_ip, routes.domain, extra_host=extra_host) if access else {}
    app.include_router(oidc_router(auth, audit, provision_atoll, lambda request: admin_scope(request)[1], settings.read_only))
    app.include_router(offsite_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit, settings.read_only))
    app.include_router(battery_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit,
                                      lambda: monitor.power.read(), settings.read_only))
    app.include_router(wifi_router(settings.host_sys, settings.ctl_dir, lambda request: admin_scope(request)[1], audit, settings.read_only))
    app.include_router(net_router(settings.ctl_dir, lambda request: admin_scope(request)[1], audit, settings.read_only, Speed(settings.db_path)))
    app.include_router(hostsvc_router(hostsvc, audit, actor_of, settings.read_only, guard=lambda request: admin_scope(request)[1]))
    app.include_router(tailnet_router(Access(settings.db_path), routes, audit, actor_of, settings.read_only,
                                      guard=lambda request: admin_scope(request)[1], login_enabled=lambda: auth.enabled,
                                      api_url=settings.tailscale_api_url))
    app.include_router(claude_router(claude, broker, tmux, audit, actor_of, settings.read_only,
                                     settings.hook_token, settings.hook_wait), dependencies=admin_only)
    runner = runner or Runner(str(Path(settings.ctl_dir) / "claude.sock") if settings.ctl_dir else "")
    agents = Agents(runner, broker, settings.hook_wait)
    agents.notify = lambda title, text, sid: push.notify(title, text, app="claude", tag=f"done-{sid}")
    app.include_router(agent_router(agents, claude, audit, actor_of, settings.read_only),
                       dependencies=admin_only)

    @app.get("/api/live")
    async def live(request: Request):
        streams = {"services": collector.stream, "system": monitor.stream, "update": updates.stream}
        if is_admin(request):  # les demandes de Claude montrent des commandes : pas pour les invités
            streams["permissions"] = broker.stream
        return StreamingResponse(
            merged(streams),
            media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/config")
    async def config():
        return {"read_only": settings.read_only}

    @app.get("/api/services")
    async def list_services():
        snap = collector.snapshot
        if snap is None and not poll:
            snap = await collector.refresh()
        if snap is None or (snap.get("error") and not snap["services"]):
            raise HTTPException(503, "Docker est injoignable")
        return snap

    @app.get("/api/services/stream")
    async def stream_services():
        return StreamingResponse(
            collector.stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def find(name: str) -> dict:
        for s in (collector.snapshot or {}).get("services", []):
            if s["name"] == name:
                return s
        raise HTTPException(404, "Service inconnu")

    @app.post("/api/services/{name}/{action}", dependencies=admin_only)
    async def act(name: str, action: str, request: Request, body: ActionBody | None = None):
        if action not in ACTIONS:
            raise HTTPException(404, "Action inconnue")
        who, target = actor_of(request), name
        service = find(name)
        if settings.read_only:
            await audit.record(who, action, target, "refused", "mode lecture seule")
            raise HTTPException(403, "Mode lecture seule")
        if service["protected"] and action in DESTRUCTIVE:
            await audit.record(who, action, target, "refused", "service protégé")
            raise HTTPException(403, "Service protégé")
        if action in DESTRUCTIVE and not (body and body.confirm):
            raise HTTPException(409, "confirmation_required")
        try:
            await docker.act(name, action)
        except DockerUnavailable as e:
            await audit.record(who, action, target, "failed", str(e)[:200])
            raise HTTPException(502, "Docker a refusé ou n'a pas répondu") from e
        await audit.record(who, action, target, "ok")
        snap = await collector.refresh()
        return next((s for s in snap["services"] if s["name"] == name), service)

    @app.get("/api/system")
    async def system():
        if monitor.snapshot is None:
            if poll:
                raise HTTPException(503, "Premier relevé en cours")
            monitor.prime()
            await monitor.sample()
        return monitor.snapshot

    @app.get("/api/system/stream")
    async def stream_system():
        return StreamingResponse(
            monitor.stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/audit")
    async def get_audit(limit: int = 50, q: str = "", outcome: str = ""):
        return {"entries": audit.recent(max(1, min(limit, 500)), q.strip()[:80], outcome[:20])}

    @app.get("/api/services/{name}/logs")
    async def logs(name: str, tail: int = 200):
        find(name)
        tail = max(0, min(tail, 1000))

        async def gen():
            try:
                async for stream, line in docker.logs(name, tail):
                    ts, _, text = line.partition(" ")
                    yield sse({"t": ts, "stream": stream, "line": text})
            except DockerUnavailable:
                yield sse({"error": "docker_unreachable"}, event="error")

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    if os.path.isdir(settings.static_dir):
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="static")
    return app


def get_app() -> FastAPI:
    return create_app()
