# Atoll

Interface web en français pour piloter un homelab : services Docker, moniteur système, fichiers, terminal tmux,
sessions Claude Code et centre d'apps. Bureau façon macOS sur PC, accueil façon iOS sur téléphone.
Prévue pour n'être joignable que par Tailscale.

## Installer (une commande)

Sur un Ubuntu Server (ou Debian), depuis ton compte habituel, **sans le code source** :

```bash
docker run --rm ghcr.io/badyssblt/atoll:latest cat /dist/install.sh | sudo bash
```

(Docker absent ? `curl -fsSL https://get.docker.com | sudo sh` d'abord.) Le script télécharge l'image publiée, en extrait ses fichiers
d'installation dans `/opt/atoll`, installe Tailscale si besoin, démarre Atoll et l'expose **seulement sur Tailscale** (HTTPS si l'option est
activée dans ta console Tailscale), puis affiche l'adresse et un **code d'installation**. Ouvre l'adresse, saisis le code, crée ton compte :
tout le reste (fuseau horaire, corbeille, Claude Code…) se règle dans l'app **Réglages**.
Sur le serveur, la commande `atoll` gère le reste : `status`, `update`, `logs`, `code`, `reconfigure`, `uninstall`.
Détails, options et publication de l'image : [docs/INSTALL.md](docs/INSTALL.md).

- Backend : FastAPI, SSE, SQLite. Frontend : Svelte 5, CSS maison. Docker via docker-socket-proxy.
- Déploiement : `docker-compose.yml` (voir les variables d'environnement dans ce fichier et dans `backend/app/config.py`).
- Documentation : [CLAUDE.md](CLAUDE.md) (point d'entrée), [docs/](docs), [ROADMAP.md](ROADMAP.md).
