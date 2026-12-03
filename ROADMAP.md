# Feuille de route

Règles : branche `claude-dev`, tests avant chaque commit, jamais de push sur `main`.
Chaque action est dans une liste blanche et inscrite au journal d'audit.

- [x] **Phase 1** : conteneurs Docker en lecture seule + page Services (REST + SSE).
- [x] **Phase 2** : démarrer / arrêter / redémarrer (confirmation, audit SQLite, services protégés, mode `READ_ONLY`), journaux en direct.
- [x] **Phase 3** : moniteur serveur (CPU, RAM, GPU via nvidia-smi, températures hwmon, disques, historique ~4 min).
- [ ] Phase 4 : fichiers, puis terminal tmux.
- [ ] Phase 5 : sessions Claude en direct, permissions, revue Forgejo, notifications.

## Convention de labels Docker
`homelab.group`, `homelab.description`, `homelab.icon` (box, git, game, bell, folder, shield), `homelab.protected=true` (interdit arrêt et redémarrage).
Sans label : le projet compose sert de groupe.

## Moniteur
Réglages : `HOST_PROC`, `HOST_SYS`, `DISK_PATHS` (`chemin=Nom,...`), `NVIDIA_SMI`, `MONITOR_INTERVAL`.
Sans GPU ou sans capteurs, la page l'indique au lieu d'échouer.

## Développement
    python -m venv .venv && .venv/Scripts/pip install -r backend/requirements-dev.txt
    cd backend && ../.venv/Scripts/python -m pytest
    python -m uvicorn dev.fake_docker:app --port 2375   # faux Docker
    python dev/fake_host.py                              # faux /proc et /sys (puis HOST_PROC=dev/host/proc HOST_SYS=dev/host/sys NVIDIA_SMI="python dev/fake_nvidia.py")
    cd frontend && npm i && npm test && npm run build
