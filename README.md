# homelab-ui

Interface web en français pour piloter un homelab : services Docker, moniteur système, fichiers, terminal tmux,
sessions Claude Code et centre d'apps. Bureau façon macOS sur PC, accueil façon iOS sur téléphone.
Prévue pour n'être joignable que par Tailscale.

- Backend : FastAPI, SSE, SQLite. Frontend : Svelte 5, CSS maison. Docker via docker-socket-proxy.
- Déploiement : `docker-compose.yml` (voir les variables d'environnement dans ce fichier et dans `backend/app/config.py`).
- Documentation : [CLAUDE.md](CLAUDE.md) (point d'entrée), [docs/](docs), [ROADMAP.md](ROADMAP.md).
