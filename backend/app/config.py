import os
from pathlib import Path
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    docker_url: str = "http://docker-socket-proxy:2375"
    poll_interval: float = 5.0
    max_concurrency: int = 10
    static_dir: str = "static"
    db_path: str = "/data/homelab.db"
    read_only: bool = False
    protected: tuple[str, ...] = ("atoll", "homelab-ui", "docker-socket-proxy")
    host_proc: str = "/proc"
    host_sys: str = "/sys"
    disk_paths: str = "/=Système"  # « chemin=Nom,chemin=Nom »
    monitor_interval: float = 3.0
    nvidia_smi: str = "nvidia-smi"
    files_root: str = "/files"
    files_writable: bool = True
    max_upload_mb: int = 500
    admin_user: str = "admin"
    admin_password: str = ""  # vide : connexion désactivée, tout le monde est invité
    install_dir: str = ""  # dossier d'Atoll SUR L'HÔTE (pour afficher le chemin du hook Claude Code)
    setup_code: str = ""  # code d'installation imposé (sinon tiré au hasard et écrit dans les journaux)
    files_host_root: str = ""  # disque de l'hôte monté dans le conteneur (ex. /host) ; vide : l'admin voit seulement le partage
    files_host_write: bool = False  # écriture sur le disque de l'hôte (le volume doit aussi être monté en écriture)
    files_share_path: str = ""  # chemin du dossier partagé SUR L'HÔTE (raccourci des Fichiers)
    files_deny: tuple[str, ...] = ()  # chemins en plus à cacher (ex. /data de l'app, /srv/secrets)
    trash_dir: str = ""  # corbeille ; vide : à côté de la base de données
    trash_days: int = 30  # purge automatique des éléments de la corbeille plus anciens
    tmux_socket: str = ""  # vide : terminal désactivé
    tmux_bin: str = "tmux"
    ctl_dir: str = ""  # boîte aux lettres vers l'hôte (redémarrer / éteindre) ; vide : boutons masqués
    claude_home: str = ""  # dossier ~/.claude monté en lecture seule ; vide : page Claude désactivée
    hook_token: str = ""  # jeton du hook de permission ; vide : demandes de permission désactivées
    hook_wait: float = 540.0
    store_data_root: str = ""  # chemin SUR L'HÔTE des données des apps installées ; vide : installation désactivée
    store_bind_ip: str = ""    # IP où publier les ports des apps (l'IP Tailscale) ; vide : installation désactivée
    store_network: str = ""    # réseau Docker réservé aux apps qui le demandent (ex. Traefik) ; vide : ces apps sont refusées
    tailscale_api_url: str = "https://api.tailscale.com/api/v2"  # API de Tailscale (changée seulement par les tests)
    traefik_dir: str = ""      # dossier où écrire la configuration de Traefik (volume partagé) ; vide : adresses désactivées
    store_catalog: str = str(Path(__file__).with_name("catalog.json"))
    frame_offset: int = 0      # relais d'encadrement (frame_proxy.py) : apps ouvertes sur port + décalage ; 0 : désactivé
    ntfy_url: str = ""  # adresse du sujet ntfy (ex. https://ntfy.sh/mon-sujet) ; vide : pas d'alertes
    disk_alert_percent: float = 90.0
    temp_alert_celsius: float = 85.0  # alerte quand le processeur atteint cette température

    @property
    def disks(self) -> list[tuple[str, str]]:
        pairs = [p.partition("=") for p in self.disk_paths.split(",") if p.strip()]
        return [(path.strip(), label.strip() or path.strip()) for path, _, label in pairs]

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            docker_url=os.getenv("DOCKER_PROXY_URL", cls.docker_url),
            poll_interval=float(os.getenv("POLL_INTERVAL", cls.poll_interval)),
            max_concurrency=int(os.getenv("MAX_CONCURRENCY", cls.max_concurrency)),
            static_dir=os.getenv("STATIC_DIR", cls.static_dir),
            db_path=os.getenv("DB_PATH", cls.db_path),
            read_only=os.getenv("READ_ONLY", "0") == "1",
            host_proc=os.getenv("HOST_PROC", cls.host_proc),
            host_sys=os.getenv("HOST_SYS", cls.host_sys),
            disk_paths=os.getenv("DISK_PATHS", cls.disk_paths),
            files_root=os.getenv("FILES_ROOT", cls.files_root),
            files_writable=os.getenv("FILES_WRITABLE", "1") == "1",
            trash_dir=os.getenv("TRASH_DIR", cls.trash_dir),
            trash_days=int(os.getenv("TRASH_DAYS", cls.trash_days)),
            tmux_socket=os.getenv("TMUX_SOCKET", cls.tmux_socket),
            tmux_bin=os.getenv("TMUX_BIN", cls.tmux_bin),
            ctl_dir=os.getenv("CTL_DIR", cls.ctl_dir),
            claude_home=os.getenv("CLAUDE_HOME", cls.claude_home),
            hook_token=os.getenv("HOOK_TOKEN", cls.hook_token),
            hook_wait=float(os.getenv("HOOK_WAIT", cls.hook_wait)),
            store_data_root=os.getenv("STORE_DATA_ROOT", cls.store_data_root),
            store_bind_ip=os.getenv("STORE_BIND_IP", cls.store_bind_ip),
            store_network=os.getenv("STORE_NETWORK", cls.store_network),
            tailscale_api_url=os.getenv("TAILSCALE_API_URL", cls.tailscale_api_url),
            traefik_dir=os.getenv("TRAEFIK_DIR", cls.traefik_dir),
            store_catalog=os.getenv("STORE_CATALOG", cls.store_catalog),
            frame_offset=int(os.getenv("FRAME_OFFSET", cls.frame_offset)),
            ntfy_url=os.getenv("NTFY_URL", cls.ntfy_url),
            disk_alert_percent=float(os.getenv("DISK_ALERT_PERCENT", cls.disk_alert_percent)),
            temp_alert_celsius=float(os.getenv("TEMP_ALERT_CELSIUS", cls.temp_alert_celsius)),
            max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", cls.max_upload_mb)),
            admin_user=os.getenv("ADMIN_USER", cls.admin_user),
            admin_password=os.getenv("ADMIN_PASSWORD", cls.admin_password),
            setup_code=os.getenv("SETUP_CODE", cls.setup_code),
            install_dir=os.getenv("ATOLL_INSTALL_DIR", cls.install_dir),
            files_host_root=os.getenv("FILES_HOST_ROOT", cls.files_host_root),
            files_host_write=os.getenv("FILES_HOST_WRITE", "0") == "1",
            files_share_path=os.getenv("FILES_SHARE_PATH", cls.files_share_path),
            files_deny=tuple(x for x in os.getenv("FILES_DENY", "").split(",") if x),
            nvidia_smi=os.getenv("NVIDIA_SMI", cls.nvidia_smi),
            monitor_interval=float(os.getenv("MONITOR_INTERVAL", cls.monitor_interval)),
            protected=tuple(x for x in os.getenv("PROTECTED", ",".join(cls.protected)).split(",") if x),
        )
