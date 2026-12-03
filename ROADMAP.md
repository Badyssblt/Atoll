# Feuille de route

Règles : branche `claude-dev`, tests avant chaque commit, jamais de push sur `main`.
Chaque action est dans une liste blanche et inscrite au journal d'audit.

- [x] **Phase 1** : conteneurs Docker en lecture seule + page Services (REST + SSE).
- [x] **Phase 2** : démarrer / arrêter / redémarrer (confirmation, audit SQLite, services protégés, mode `READ_ONLY`), journaux en direct.
- [ ] Phase 3 : moniteur serveur (CPU, RAM, GPU, températures, disques).
- [ ] Phase 4 : fichiers, puis terminal tmux.
- [ ] Phase 5 : sessions Claude en direct, permissions, revue Forgejo, notifications.

## Convention de labels Docker
`homelab.group`, `homelab.description`, `homelab.icon` (box, git, game, bell, folder, shield), `homelab.protected=true` (interdit arrêt et redémarrage).
Sans label : le projet compose sert de groupe.

## Développement
    python -m venv .venv && .venv/Scripts/pip install -r backend/requirements-dev.txt
    cd backend && ../.venv/Scripts/python -m pytest
    python -m uvicorn dev.fake_docker:app --port 2375   # faux Docker
    cd frontend && npm i && npm test && npm run build
