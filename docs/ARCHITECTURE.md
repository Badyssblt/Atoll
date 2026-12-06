# Architecture

## Vue d'ensemble

```
Navigateur (Svelte)  ──HTTP/SSE/WebSocket──►  Atoll (FastAPI, 1 worker, < 200 Mo)
                                                 ├─► docker-socket-proxy (liste blanche d'API Docker)
                                                 ├─► SQLite /data (audit, utilisateurs, sessions)
                                                 ├─► /host/root (disque de l'hôte, lecture seule par défaut)
                                                 ├─► /files (dossier partagé, portée invité)
                                                 ├─► /tmux (socket tmux de l'hôte) et /claude (transcripts, lecture seule)
                                                 └─◄ hook Claude Code (POST /api/hook/permission)
```

`docker-compose.yml` : le proxy n'autorise que `POST`, `IMAGES`, `CONTAINERS`. L'app tourne sous `APP_UID`, `mem_limit: 200m`.
`Dockerfile` : étape Node (build du front) puis `python:3.12-slim` + tmux, un seul worker uvicorn.

## Backend (`backend/app/`)

| Module | Rôle |
|---|---|
| `main.py` | `create_app(settings, docker, poll, monitor, tmux, claude, broker)` : assemble routes, auth, audit, statiques. `actor_of(request)` = en-tête `tailscale-user-login` ou « tailnet ». |
| `config.py` | `Settings.from_env()` (dataclass). Toutes les variables d'environnement passent par là. |
| `docker_client.py` | Client httpx asynchrone vers le proxy. **Liste blanche** de (méthode, regex de chemin) ; tout le reste est refusé. |
| `services.py` | Liste des conteneurs, démarrage/arrêt/redémarrage (confirmation pour stop/restart), logs en flux. |
| `monitor.py`, `collector.py` | Métriques système (CPU, mémoire, disques, températures, GPU nvidia-smi) lues dans /proc et /sys de l'hôte. |
| `files.py` | Explorateur de fichiers, deux portées (invité / admin), refus et protections. |
| `trash.py` | Corbeille : éléments déplacés dans `TRASH_DIR/<id>/`, index SQLite, restauration sans écrasement, purge automatique. |
| `shares.py` | Liens de partage publics (`/s/{jeton}`), mot de passe scrypt, expiration, limite, verrouillage ; pages HTML et téléchargements. |
| `backup.py` | Sauvegardes planifiées (archives .zip), historique, rétention, restauration ; planification en fonctions pures (`latest_slot`, `next_slot`, `is_due`). |
| `terminal.py` | Attache WebSocket aux sessions tmux de l'hôte ; `POST /api/terminal/sessions` crée un nouveau shell (session tmux, serveur tmux de l'hôte requis). |
| `claude.py`, `claude_api.py` | Sessions Claude Code : transcripts sous `CLAUDE_HOME`, envoi de texte par `tmux send-keys -l`, changement de mode par Maj+Tab (BTab). |
| `agent.py` (+ `scripts/claude-runner.py`) | Conversations Claude Code lancées depuis l'app : Atoll parle en JSON au service `atoll-claude` de l'hôte (socket `/ctl/claude.sock`) qui lance `claude -p` en flux. `Live` suit ce qui se passe maintenant (texte lettre par lettre, outils, sous-agents) ; `GET /api/agent/sessions/{id}/live` (SSE), `POST /api/agent/sessions` (nouvelle, avec mode et modèle), `/send`, `/mode`, `/model`, `/interrupt`, `/stop` ; `GET /api/agent/running` (sessions vivantes et leur état). Les permissions passent par `PermissionBroker`. |
| `permissions.py` | File des demandes de permission du hook (long-polling, jeton `HOOK_TOKEN`). |
| `store.py` + `catalog.json` | Centre d'apps : installation/désinstallation de conteneurs étiquetés. |
| `tailnet.py` | Gestion du tailnet (`/api/tailnet`) par l'API Tailscale : appareils, DNS fractionné, test DNS. Désactivé par défaut, clé en base. |
| `traefik.py` | Adresses Traefik (`/api/traefik`) : domaine + noms par service, écrits dans `atoll.yml` (fournisseur « file »). |
| `perf.py` (+ `scripts/atoll-perf.py`) | Mode silencieux / équilibré / plein régime du processeur (intel_pstate : turbo et plafond de fréquence) et courbe de température (table `temp_log`, une mesure par minute, 7 jours) : `GET /api/perf?hours=`, `POST /api/perf/mode`. Atoll dépose le mode dans `/ctl/perf` ; le service root `atoll-perf` écrit dans `/sys` et se souvient du choix au démarrage. Panneau `PerfPanel.svelte` dans le Moniteur. |
| `push.py` | Notifications Web Push de la PWA : clés VAPID créées au premier démarrage, abonnements (`GET /api/push`, `POST /api/push/subscribe`, `/unsubscribe`, `/test`, admin). Appelé par `Alerts.tick` (`push=`) et par `PermissionBroker.notify` (boutons Autoriser / Refuser). Service worker : `frontend/public/sw.js` (enregistré dans `main.js`), réglage : Réglages › Notifications (`lib/push.js`). |
| `events.py` | Historique des alertes (SQLite, 30 jours) : `GET /api/events`. Alimenté par `Alerts.tick`, même sans ntfy. App : `Journaux.svelte`. |
| `aptup.py` (+ `scripts/atoll-apt.py`) | Mises à jour du système (apt) : `GET /api/apt` (état lu dans `/ctl/apt.json`, journal en direct), `POST /api/apt/check`, `POST /api/apt/upgrade` (confirmation). Atoll dépose « check » / « upgrade » dans `/ctl/apt` ; le service root `atoll-apt` agit. Le redémarrage passe par `/api/system/power`. Admin seulement. Panneau : `SystemUpdates.svelte` dans Réglages. |
| `hostsvc.py` (+ `scripts/host-services.py`) | Services de l'hôte (unités `systemctl --user`, ex. Unity) : Atoll envoie `list` ou `do {name, action}` au service `atoll-services` (socket `/ctl/services.sock`) ; `GET /api/hostsvc`, `POST /api/hostsvc/{nom}/{start\|stop\|restart}`. Liste blanche dans `~/.config/atoll/host-services` sur l'hôte. Admin seulement. Affiché dans Services, groupe « Serveur » (`HostServices.svelte`). |
| `apps/Unity.svelte` (+ `lib/unity.js`, `scripts/hostunity.py`) | App Unity (build en un clic : `/api/hostsvc/unity-build` ; arrêt de l'éditeur après inactivité côté `atoll-services`, réglages `~/.config/atoll/unity`) : encadre noVNC (`:6080`, écran virtuel Xorg :1 du serveur) dans une fenêtre ; démarre l'écran puis `unity-editor` par les services de l'hôte (`hostsvc.py`). Chargée à la demande. |
| `sso.py` | Connexion unique : client de l'API d'Authentik (`provision` crée fournisseur OAuth2 + application) ; `store.py` l'appelle à la création des apps qui déclarent `sso` dans le catalogue (`AppStore.sso_env`), et `POST /api/store/{id}/sso` raccorde une app déjà installée. |
| `power.py` | Batterie / onduleur : sysfs + NUT (`upsc` via `atoll-services`). Fourni dans `snap["power"]` du moniteur ; alertes dans `alerts.py`. |
| `offsite.py` (+ `scripts/atoll-offsite.py`) | Copie chiffrée hors site (`/api/offsite`), boîte aux lettres `/ctl/offsite`, service root `atoll-offsite` + minuteur de nuit ; état publié sans secret. Admin seulement. |
| `oidc.py` | Connexion à Atoll avec Authentik (`/api/auth/oidc/*`), table `oidc` de `auth.py`, groupe Authentik → administrateur. |
| `battery.py` (+ `scripts/atoll-battery.py`) | Limite de charge de la batterie (`/api/battery/limit`), boîte aux lettres `/ctl/battery`, service root `atoll-battery` (réapplique le seuil au démarrage). Admin seulement. |
| `wifi.py` (+ `scripts/atoll-wifi.py`) | Wi-Fi allumé / éteint (`/api/wifi`, lecture de `/sys/class/rfkill`), boîte aux lettres `/ctl/wifi` (`on` / `off`), service root `atoll-wifi` (rfkill) ; refuse d'éteindre sans connexion filaire. Interrupteur dans Moniteur › Réseau. |
| `expose.py` (+ `scripts/atoll-expose.py`) | Exposition sur Internet par Tailscale Funnel (`/api/expose`), boîte aux lettres `/ctl/expose`, service root `atoll-expose`. Admin seulement. |
| `store.py` (`CustomApps`, `check_app`, `build_custom`) | Apps Docker personnalisées (`/api/store/custom`), modèles en SQLite, revalidés à la lecture. |
| `netctl.py` (+ `scripts/atoll-net.py`) | Réseau : ports en écoute (`ss`), appareils (`ip neigh`), Wake-on-LAN, test de débit, pare-feu `ufw`, par boîte aux lettres `/ctl/net` vers le service root `atoll-net` ; `GET /api/net`, `POST /api/net/{scan,wake,speedtest,firewall}`. Interface : `components/LanPanel.svelte` (Réglages › Réseau local). |
| `store.py` (`check_edit`, `start_update`) | Modifier une app installée : `GET`/`PUT /api/store/{id}/config` (ports publiés, variables gardées dans l'étiquette `homelab-ui.env`), recréation sans téléchargement, réglages précédents rétablis en cas d'échec. Côté interface : `apps/Store.svelte` (Découvrir, fiche, Mes apps, Gérer) ; `manageApp(id)` de `lib/apps.svelte.js` ouvre « Gérer » depuis le Launchpad, le Dock, Services ou une app ouverte. |
| `usage.py` | Espace occupé (`GET /api/usage?path=&refresh=`) : taille de chaque élément d'un dossier et plus gros fichiers, portée de Fichiers, un parcours à la fois, cache 10 min. App `Stockage.svelte` (treemap : `lib/storage.js`). |
| `storage.py` (+ `scripts/atoll-storage.py`) | Disques (`GET /api/storage`, `POST /api/storage/scan`, `POST /api/storage` `{action: mount\|unmount\|snapshot, target}`). Atoll dépose une ligne dans `/ctl/storage` ; le service root `atoll-storage` revérifie, agit et écrit `/ctl/storage.json`. Admin seulement. |
| `netshare.py` | Partages réseau SMB (`/api/netshare`) : comptes, dossiers, accès VPN/réseau local ; recrée le conteneur `atoll-samba` (image servercontainers/samba) d'après la base. Admin seulement. |
| `scripts/`, `install.sh`, `.github/workflows/` | Installation et publication : `install.sh` (extrait `/dist` de l'image), commande `atoll`, `entrypoint.sh` (UID de l'hôte), workflow de publication sur ghcr.io. |
| `auth.py` | Compte admin, scrypt, sessions, verrouillage, code d'installation (assistant de première connexion), changement de mot de passe. |
| `prefs.py` | Réglages modifiables depuis l'interface (corbeille, fuseau, écriture sur le disque) : table SQLite, validation, application à chaud. |
| `audit.py` | Journal SQLite de toutes les actions. |
| `live.py` | `merged()` : flux SSE unique `/api/live`. |

### API (préfixe `/api`)

- `health`, `config`, `audit`
- `auth/*` (login, logout, état de la session, `setup` : premier administrateur, `password`)
- `settings` (GET, PUT) : réglages et état du serveur, administrateur seulement ; le jeton du hook n'est donné qu'à un administrateur connecté
- `services` (+ `/stream`), `services/{nom}/{start|stop|restart}`, `services/{nom}/logs`
- `system` (+ `/stream`)
- `files` (GET), `files/content`, `files/text`, `files/upload` (PUT), `files/mkdir`, `files/rename`, `files/move`, `files/copy`, `files/newfile`, `files/compress`, `files/extract`, `files/delete` (POST), `files/search`, `files/download-zip` (GET) (POST), `files/trash` (POST)
- `trash` (GET), `trash/{id}/restore`, `trash/{id}/purge`, `trash/empty` (POST, confirmation pour purge et vidage)
- `shares` (GET, POST), `shares/{jeton}` (DELETE) ; **hors `/api`, publics** : `GET /s/{jeton}`, `GET|POST /s/{jeton}/download`
- `backups` (GET, POST), `backups/{id}` (PUT, DELETE avec confirmation), `backups/{id}/run` (202), `backups/{id}/runs`, `backups/runs/{id}/restore`, `backups/runs/{id}` (DELETE avec confirmation)
- `store` (GET), `store/{id}/install` (202, asynchrone), `store/{id}/uninstall` (confirmation requise)
- `claude/*`, `hook/permission` (en-tête `x-hook-token`)
- `live` : **le** flux SSE, événements nommés `services`, `system`, `permissions`, `update` (version disponible et progression d'une mise à jour d'Atoll, `system.py::UpdateWatch`).
  Les anciens flux par fonctionnalité existent encore (utilisés par les tests).

### Sauvegardes, corbeille, partage

- Chaque module a sa table SQLite dans la base d'Atoll. La boucle `housekeeping()` de `main.py` (toutes les 30 s) lance les sauvegardes dues ; chaque heure elle purge la corbeille et les liens expirés depuis longtemps. À l'arrêt, les sauvegardes en cours ont 5 s pour finir.
- Sauvegardes : portée `host` (admin) ou `share`. L'interface interroge `GET /api/backups` (1,5 s pendant une exécution, sinon 5 s) : `/api/live` n'est pas lié à la session et divulguerait les noms aux invités.
- Corbeille : une par portée ; elle n'existe que pour une portée inscriptible. L'interface la montre comme une vue de Fichiers (avec « Liens partagés »).
- Liens de partage : seul `/s/*` est public ; il n'ouvre que ce qui a été partagé et vérifie que la cible existe toujours dans la portée.

### Fichiers : deux portées

- **Invité** : racine du partage (`FILES_ROOT`). Écriture selon `FILES_WRITABLE` — mais avec connexion activée, l'invité est en lecture seule.
- **Admin** : disque de l'hôte (`FILES_HOST_ROOT`, ex. `/host/root`, monté `:ro`). Écriture seulement si `FILES_HOST_WRITE=1` **et** volume en lecture-écriture.
- Les chemins d'API sont relatifs à la racine de la portée. Les réponses indiquent `scope`, `root_name`, `places`, `writable`.
- Règles de refus : voir [SECURITY.md](SECURITY.md).

### Centre d'apps : schéma de `catalog.json` (44 apps)

Champs : `id, name, category, icon, tint, summary, image, ports[{container, default, label, web?, udp?, fixed?}],
volumes[{container, sub, label}], env, cmd, note, network?`. Validé par `load_catalog` au chargement (une erreur empêche le démarrage).
Les données vont sous `STORE_DATA_ROOT/<id>/<sub>`. Les ports sont liés à l'IP Tailscale (`STORE_BIND_IP`).
Port `fixed` : la valeur de l'utilisateur est ignorée, 409 si pris. Port `udp` : publié en tcp et udp.
Pile d'apps : `sidecars[{name, image, env, cmd, volumes, inherit?}]` (conteneurs d'accompagnement : base, travailleur ; `inherit: true` reprend l'env et les dossiers du principal) et `secrets[NOM]` (mots de passe tirés au hasard, insérés par `{secret:NOM}` dans `env`/`cmd`, gardés dans la table `store_secrets` pour qu'une réinstallation retrouve les données). Les conteneurs d'une pile rejoignent le réseau `atoll-<id>` (créé à l'installation, supprimé à la désinstallation) et s'appellent `<id>-<name>` ; seul le principal publie des ports. Installation : réseau, conteneurs d'accompagnement, principal en dernier ; en cas d'échec, tout ce qui a été créé est retiré. Les accompagnants portent l'étiquette `homelab.role`.
`network: true` : le conteneur rejoint le réseau `STORE_NETWORK` (`atoll-apps`, créé par `docker-compose.yml`) ; sans ce réglage (ancien compose), l'installation est refusée en 409. Traefik s'y connecte au proxy `docker-socket-proxy-ro`.

### Authentification

Un compte admin, créé de deux façons : `ADMIN_USER` / `ADMIN_PASSWORD` (le compte suit alors la configuration, mot de passe non modifiable depuis l'app)
ou l'assistant de première connexion (`POST /api/auth/setup` avec `SETUP_CODE`, ou un code tiré au hasard et écrit dans les journaux). Sans administrateur :
connexion désactivée, tout le monde est invité (le partage reste modifiable selon `FILES_WRITABLE`, comportement historique) et `GET /api/auth/me` annonce `setup: true`.
À la création du compte, l'invité passe en lecture seule sans redémarrage (`auth.on_enable`).
Cookie `hl_session` (HttpOnly, SameSite=Strict, Secure si `x-forwarded-proto: https`), durée 12 h, seul le SHA-256 du jeton est stocké.
Verrouillage après 5 échecs en 300 s (clé = en-tête tailscale ou IP).

## Frontend (`frontend/src/`)

- `App.svelte` : assemble bureau (Wallpaper, MenuBar, fenêtres, Dock, Launchpad, Spotlight) ou, sous 768 px, l'accueil mobile.
- `apps/*.svelte` : Services, Monitor, Files, Terminal, Claude, Logs, Preview, Store.
- `components/` : chrome macOS (`MenuBar`, `Dock` avec grossissement, `Window`, `Launchpad` Alt+F1, `Spotlight` Ctrl+Espace,
  `Notifications` via l'horloge), `LoginDialog`, `ConfirmDialog`, icônes (`AppIcon` pour les apps du bureau, `CatalogIcon` pour le catalogue).
- `lib/wm.svelte.js` (état) + `lib/wm.js` (fonctions pures testées) : gestionnaire de fenêtres. Constantes `MENU_H=26`, `DOCK_H=84`, `TITLE_H=38`.
  `localStorage` : `homelab.windows.v1` (fenêtres), `homelab.pinned.v1` (Dock).
- `lib/live.js` : `subscribe(nom, onmsg, onstate)` sur un `EventSource` partagé. Les stores `*.svelte.js` s'y abonnent.
- Styles globaux (`app.css`) : `.btn .tool .field .toolbar .statusbar .app .view .sidebar .state .hint .banner`.
  Un style Svelte scopé l'emporte sur un style global.
- xterm est chargé à la demande. `scripts/check-bundle.js` : démarrage ≤ 300 Ko, morceau paresseux ≤ 400 Ko.
- `assetsInlineLimit: 0` : les SVG restent des fichiers séparés.

### Icônes

`assets/icons/` : icônes de bureau dessinées (`accueil, services, moniteur, fichiers, sauvegardes, terminal, claude, partages, unity, store, reglages, logs, apercu` : une par app, obligatoire),
logos officiels `logo-<id>.svg` (29, voir `LOGOS.md`), secours dessinés `cat-dashy.svg` et `cat-pairdrop.svg`.
`CatalogIcon` essaie le logo, puis `cat-*`, puis une tuile colorée. Table dans `lib/logos.js`.

### Mobile (< 768 px)

Accueil façon iOS, une app à la fois en plein écran, bouton « Accueil » pour fermer.

## Claude Code

Le hook `hook/homelab_permission_hook.py` relaie chaque `PermissionRequest` à l'app et attend la décision (long-polling).
En cas de doute (app injoignable, délai dépassé), il ne décide rien : Claude Code affiche sa demande normale dans le terminal.
