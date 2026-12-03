# Journal des changements

Un commit = une entrée, la plus récente en haut. Branche `claude-dev`. À compléter à chaque commit.

| Commit | Changement |
|---|---|
| (image) | **Image Docker publique sur ghcr.io** : workflow GitHub Actions (`.github/workflows/image.yml`, tests puis build amd64 + arm64 sur tag `v*`). L'image embarque `install.sh`, les compose, la commande `atoll` et le hook dans `/dist` : plus besoin du code source sur le serveur (`docker run --rm ghcr.io/badyssblt/atoll cat /dist/install.sh \| sudo bash`). `atoll update` = `docker pull` + `up -d` (`--version` pour fixer ou revenir en arrière). L'UID de l'hôte n'est plus figé dans l'image : `scripts/entrypoint.sh` prépare `/data` puis abandonne les droits (`APP_UID` à l'exécution). Construction sur place conservée via `docker-compose.build.yml`. |
| (installation 2) | `install.sh` ne clone ni ne copie plus rien : il construit Atoll sur place, depuis le dossier où il se trouve (options `--repo`, `--branch`, `--dir` et `ATOLL_REPO` supprimées). `atoll update` reconstruit depuis ce dossier (plus de `git pull`) ; `--purge` ne supprime plus aucun fichier d'Atoll. Le chemin du hook Claude Code affiché dans l'app est celui du dossier réel (`ATOLL_INSTALL_DIR`). |
| (installation) | **Installation en une commande** : `install.sh` (Docker, Tailscale, `.env`, HTTPS Tailscale, GPU détecté, règle tmpfiles, démarrage, adresse + code) et commande `atoll` (status, url, code, logs, start/stop/restart, update, reconfigure, uninstall). **Assistant de première connexion** (code d'installation → compte → préférences → Claude Code) et app **Réglages** (fuseau horaire, corbeille, écriture sur le disque, mot de passe, hook Claude Code, état du serveur). Modules `prefs.py`, `auth.py` étendu, `/api/settings`, `/api/auth/setup|password`. Compose : GPU optionnel (`docker-compose.gpu.yml`), `HOST_MOUNT_MODE`, `BIND_IP`. Correctifs : `Dockerfile` (`\n` littéraux qui cassaient le build), `.dockerignore`, `tzdata`. 29 tests serveur, 6 tests front. |
| (sauvegardes) | Nouvelle app **Sauvegardes** : tâches planifiées (manuel / tous les jours / chaque semaine, heure locale, rattrapage d'un horaire manqué), archives `.zip` complètes vers un dossier de destination, ignorées si rien n'a changé, rétention (garde N archives), historique, restauration dans un nouveau dossier `restauration-…` (jamais d'écrasement), suppression d'archive ou de tâche avec confirmation. Module `backup.py`, routes `/api/backups`, interrogation régulière côté interface (pas de SSE : `/api/live` n'est pas lié à la session). 15 tests serveur, 6 tests front. |
| (corbeille + liens) | Fichiers : **corbeille** (Suppr = déplacement récupérable, restaurer sans écraser, supprimer définitivement, vider, purge automatique après `TRASH_DAYS`, 30 par défaut ; « Supprimer définitivement… » et Maj+Suppr restent possibles) et **liens de partage** publics `/s/{jeton}` (expiration, mot de passe, limite de téléchargements, révocation, dossier servi en .zip, blocage après 5 échecs). Modules `trash.py` et `shares.py`, routes `/api/trash`, `/api/shares`, `POST /api/files/trash`. 15 tests serveur, 3 tests front. Correctif : les limites zip (`ZIP_MAX_*`) sont de nouveau lues à l'appel. |
| (TODO) | `TODO.md` : fonctions de type DSM restant à faire (utilisateurs et droits, alertes, planificateur, journaux, tableau de bord…). |
| (icône zip) | Icône SVG dessinée pour les archives `.zip` (page orange, fermeture éclair, tirette), utilisée en grand dans la vue par icônes et en petit dans la liste, l'arbre et la recherche. |
| (explorateur complet) | Fichiers : compresser (.zip, un ou plusieurs éléments), extraire, dupliquer, copier / couper / coller, nouveau fichier texte, télécharger un dossier en .zip, sélection multiple (Ctrl / Maj + clic, Ctrl+A), recherche récursive. Routes `compress`, `extract`, `copy`, `newfile`, `search`, `download-zip` : mêmes protections que rename/move, secrets et liens symboliques jamais archivés, extraction protégée contre `../`, chemins absolus, liens et bombes (4 Go / 50 000 fichiers), audit. 13 tests serveur, 3 tests front. |
| (arbre 2) | Fichiers : l'arborescence montre aussi les fichiers (clic = les sélectionne dans leur dossier, double-clic = ouvrir), glisser-déposer depuis et vers l'arbre, clic droit dans l'arbre (ouvrir, nouveau dossier dans le dossier visé, renommer, supprimer, informations, copier le chemin). |
| (arbre) | Fichiers : la barre latérale est une arborescence (flèches pour déplier, sous-dossiers chargés à la demande, dépliée jusqu'au dossier courant, mise à jour après création/renommage/suppression/déplacement, dossiers cibles de glisser-déposer). |
| (animations) | Fenêtres animées façon macOS : zoom + fondu à l'ouverture et à la fermeture, repli vers l'icône du Dock à la réduction (et retour inverse), transition de taille pour agrandir/restaurer. Désactivées avec `prefers-reduced-motion`. |
| (déplacer) | Fichiers : déplacement par glisser-déposer (élément → dossier, barre latérale, fil d'Ariane). Route `POST /api/files/move` (mêmes protections que rename, jamais d'écrasement, audit) + 3 tests. |
| (fichiers) | Fichiers façon Finder : vue par icônes (miniatures d'images) ou liste, tri, recherche dans le dossier, menu clic droit (fichier / fond), nouveau dossier et renommage sur place, raccourcis (Entrée, Suppr, Ctrl+Maj+N, Ctrl+F, Ctrl+1/2). Tests de tri/recherche. |
| (docs) | `CLAUDE.md`, `README.md`, `docs/` (architecture, sécurité, développement, journal) ; section Fichiers de ROADMAP mise à jour. |
| 16347cb | Logos officiels des apps du catalogue (29 SVG, source et licence dans `LOGOS.md`) ; icônes dessinées pour Dashy et PairDrop. |
| c0c681a | Fichiers = disque de l'hôte pour l'admin (connexion, rôles, mkdir/rename/delete, secrets masqués) ; catalogue passé à 31 apps ; flux SSE unique `/api/live` (corrige le gel avec 2 onglets). |
| 14956dd | Vraies icônes SVG dessinées pour les apps du bureau. |
| 6222e99 | Refonte complète façon macOS : barre de menus, Dock avec grossissement, Launchpad, Spotlight, centre de notifications ; accueil mobile façon iOS. |
| 527ad3a | Panneau de contrôle et centre d'apps (installation façon Synology). |
| 255efec | Bureau façon KDE avec fenêtres (gestionnaire de fenêtres). |
| 646bc32 | Phase 5, interface : Claude Code (sessions, permissions, modes). |
| a1afac8 | Phase 5, backend : transcripts, hook de permission, envoi de texte. |
| cd11f34 | Phase 4 : moniteur (CPU, mémoire, disques, températures, GPU). |
| 4ab8e1f | Terminal, backend : attache aux sessions tmux. |
| eb12beb | Fichiers, backend : explorateur du partage. |
| ee439a5 | Phase 3, interface : actions sur les services. |
| 3e99518 | Phase 3, backend : démarrer, arrêter, redémarrer, avec confirmation et audit. |
| 2fc48ee | Phase 2, interface : logs en direct. |
| 028b3e4 | Phase 2, backend : logs en flux. |
| b241a3e | Front Svelte et faux Docker de développement. |
| f9a4058 | Phase 1, backend : liste des services en lecture seule. |
| 8f93f06 | Initialisation du dépôt. |
