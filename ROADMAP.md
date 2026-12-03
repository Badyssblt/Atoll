# Feuille de route

Règles : branche `claude-dev`, tests avant chaque commit, jamais de push sur `main`.
Chaque action est dans une liste blanche et inscrite au journal d'audit.

- [x] **Phase 1** : conteneurs Docker en lecture seule + page Services (REST + SSE).
- [x] **Phase 2** : démarrer / arrêter / redémarrer (confirmation, audit SQLite, services protégés, mode `READ_ONLY`), journaux en direct.
- [x] **Phase 3** : moniteur serveur (CPU, RAM, GPU via nvidia-smi, températures hwmon, disques, historique ~4 min).
- [x] **Phase 4** : explorateur du dossier partagé (aperçu images et texte, téléchargement, envoi) et terminal web relié aux sessions tmux.
- [ ] Phase 5 : sessions Claude en direct, permissions, revue Forgejo, notifications.

## Convention de labels Docker
`homelab.group`, `homelab.description`, `homelab.icon` (box, git, game, bell, folder, shield), `homelab.protected=true` (interdit arrêt et redémarrage).
Sans label : le projet compose sert de groupe.

## Fichiers
Racine : `FILES_ROOT`. Les chemins sont résolus (liens symboliques compris) et ne peuvent pas sortir de la racine.
Pas de suppression ni de renommage. Un envoi ne remplace jamais un fichier : `a.png` devient `a (1).png`.
Les aperçus ne sont que des images raster et du texte ; le SVG et le HTML ne sont servis qu'en téléchargement.
Réglages : `FILES_ROOT`, `FILES_WRITABLE`, `MAX_UPLOAD_MB`.

## Terminal
Attache seulement aux sessions déjà listées par le serveur tmux de l'hôte (socket monté dans `/tmux`).
Aucun shell libre. `READ_ONLY=1` attache en lecture seule (`tmux attach -r`) et ignore la saisie.
**Attention** : écrire dans une session tmux, c'est agir avec les droits de l'utilisateur de l'hôte (celui de `APP_UID`).
Garde l'app joignable uniquement par Tailscale. Chaque attache et détache est dans le journal d'audit ;
la saisie elle-même n'est pas enregistrée. Réglages : `TMUX_SOCKET`, `TMUX_BIN`.

## Moniteur
Réglages : `HOST_PROC`, `HOST_SYS`, `DISK_PATHS` (`chemin=Nom,...`), `NVIDIA_SMI`, `MONITOR_INTERVAL`.
Sans GPU ou sans capteurs, la page l'indique au lieu d'échouer.

## Développement
    python -m venv .venv && .venv/Scripts/pip install -r backend/requirements-dev.txt
    cd backend && ../.venv/Scripts/python -m pytest
    python -m uvicorn dev.fake_docker:app --port 2375   # faux Docker
    PYTHONPATH=backend python dev/run_dev.py            # faux tmux + dossier partagé d'exemple
    python dev/fake_host.py                              # faux /proc et /sys (puis HOST_PROC=dev/host/proc HOST_SYS=dev/host/sys NVIDIA_SMI="python dev/fake_nvidia.py")
    cd frontend && npm i && npm test && npm run build
