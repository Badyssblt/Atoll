# Feuille de route

Règle : tests avant chaque commit.
Chaque action est dans une liste blanche et inscrite au journal d'audit.

- [x] **Phase 1** : conteneurs Docker en lecture seule + page Services (REST + SSE).
- [x] **Phase 2** : démarrer / arrêter / redémarrer (confirmation, audit SQLite, services protégés, mode `READ_ONLY`), journaux en direct.
- [x] **Phase 3** : moniteur serveur (CPU, RAM, GPU via nvidia-smi, températures hwmon, disques, historique ~4 min).
- [x] **Phase 4** : explorateur du dossier partagé (aperçu images et texte, téléchargement, envoi) et terminal web relié aux sessions tmux.
- [x] **Phase 5** : sessions Claude Code en direct (transcripts en lecture seule, fichiers lus/modifiés, commandes, tests), envoi de messages via tmux, mode affiché et demandes de permission (Autoriser / Refuser) via un hook `PermissionRequest`.
- [x] **Interface bureau** : fenêtres façon KDE Plasma, panneau (aperçus au survol, menu clic droit, épingler et réordonner, état et notifications, calendrier, afficher le bureau), lanceur, version téléphone.
- [x] **Centre d'apps** : catalogue relu (`backend/app/catalog.json`), installation et désinstallation (données conservées), apps installées dans le lanceur.
- [x] **Fichiers complets + connexion** : session invitée (dossier partagé, lecture seule) ou administrateur (tout le disque de l'hôte hors secrets ; créer, renommer, supprimer avec confirmation). Compte unique via `ADMIN_PASSWORD`, sessions en cookie HttpOnly, blocage après 5 échecs.
- [x] **Centre d'apps élargi** : 31 apps (RustDesk, Vaultwarden, Nextcloud, la suite *arr…), ports UDP et ports imposés, 39 icônes SVG dessinées.
- [x] **Un seul flux SSE** (`/api/live`) au lieu de trois par onglet : plus de blocage à partir de deux onglets.
- [x] Phase 7 : centre de notifications (demandes de Claude, alertes Docker, Tailscale, sauvegardes).

## Convention de labels Docker
`homelab.group`, `homelab.description`, `homelab.icon` (box, git, game, bell, folder, shield), `homelab.protected=true` (interdit arrêt et redémarrage).
Sans label : le projet compose sert de groupe.

## Fichiers
Deux portées : invité = `FILES_ROOT` (partage) ; admin = disque de l'hôte `FILES_HOST_ROOT` (écriture seulement avec `FILES_HOST_WRITE=1`).
Les chemins sont résolus (liens symboliques compris) et ne peuvent pas sortir de la racine de la portée.
Création de dossier, renommage et suppression existent (confirmation, refus à faible profondeur, zones système protégées, secrets masqués) :
détail dans [docs/SECURITY.md](docs/SECURITY.md). Un envoi ne remplace jamais un fichier : `a.png` devient `a (1).png`.
Les aperçus ne sont que des images raster et du texte ; le SVG et le HTML ne sont servis qu'en téléchargement.
Réglages : `FILES_ROOT`, `FILES_WRITABLE`, `FILES_HOST_ROOT`, `FILES_HOST_WRITE`, `FILES_DENY`, `FILES_SHARE_PATH`, `MAX_UPLOAD_MB`.

Documentation du projet : [CLAUDE.md](CLAUDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DEV.md](docs/DEV.md), [docs/CHANGELOG.md](docs/CHANGELOG.md).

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

## Phase 5 : mise en place et points non vérifiés

1. Générer un jeton : `openssl rand -hex 24`, le mettre dans `HOOK_TOKEN` (compose) et dans `HOMELAB_UI_TOKEN` côté hôte.
2. Sur l'hôte, dans `~/.claude/settings.json` :
   `{"hooks": {"PermissionRequest": [{"hooks": [{"type": "command", "timeout": 580, "command": "python3 /chemin/hook/homelab_permission_hook.py"}]}]}}`
   avec `HOMELAB_UI_URL=http://<ip-tailscale>:8080` et `HOMELAB_UI_TOKEN` dans l'environnement du shell qui lance Claude Code.
3. Lancer Claude Code dans tmux, depuis le dossier du projet (le terminal est retrouvé par son dossier courant ; s'il y en a plusieurs, l'envoi est désactivé).

Non vérifié sur une vraie installation (testé seulement avec des fausses données) :
- ce que fait Claude Code quand le hook échoue ou dépasse son délai (la doc ne le précise pas ; on suppose qu'il affiche sa demande habituelle) ;
- « Changer de mode » envoie Maj+Tab ; le raccourci et l'ordre des modes dépendent de la version ;
- le format des transcripts n'est pas une interface documentée : il peut changer ;
- reprise après limite d'utilisation : jamais observée en vrai dans le flux de `claude -p` (déduite des transcripts) ; elle est perdue si `atoll-claude` redémarre.

## Mise à jour depuis l'interface

Non vérifié sur une vraie installation (testé avec des fichiers simulés) : l'unité `atoll-update.path`/`.service`, le lancement de `atoll update` depuis systemd (PATH, droits), le remplacement du conteneur pendant que la page est ouverte (reconnexion du flux et rechargement), l'interrogation de l'API GitHub depuis le serveur.

## Centre d'apps

- N'installe que les apps de `backend/app/catalog.json`. Pour en ajouter une : y ajouter un modèle (image, ports, dossiers, variables), le relire, commiter. Le catalogue est vérifié au démarrage.
- L'utilisateur choisit seulement les ports (1024 à 65535, libres) et le nom du dossier de données, rangé sous `STORE_DATA_ROOT`.
- Conteneurs créés sans mode privilégié, avec `no-new-privileges`, ports publiés sur `STORE_BIND_IP` uniquement, étiquette `homelab-ui.store`. La désinstallation ne touche qu'aux conteneurs portant cette étiquette.
- Conséquence assumée : docker-socket-proxy laisse passer les écritures sur /containers et /images (POST=1, IMAGES=1). La liste blanche de homelab-ui reste la barrière.

Non vérifié sur une vraie installation (testé avec un faux Docker) : le téléchargement des images (noms et étiquettes du catalogue), la création réelle des conteneurs, le comportement de chaque app au premier lancement.

## Fichiers de l'administrateur et nouvelles apps : points non vérifiés

- Images collées : jamais envoyées au vrai `claude -p`. À vérifier : que le flux JSON d'entrée accepte des blocs `image` base64 dans `message.content`, et que le socket de `atoll-claude` tient une ligne de plusieurs Mo.
- Comptes Claude multiples : jamais essayés avec le vrai `claude`. À vérifier : que `CLAUDE_CONFIG_DIR=~/.claude/accounts/<nom>` fait bien écrire les transcripts dans `<nom>/projects` et que `.credentials.json` y est créé par `/login` sous Linux ; que la version installée n'ignore pas cette variable ; que le dossier de compte reste lisible par le conteneur (montage de `~/.claude`). **Connexion depuis Atoll** : le lien est bien affiché par `claude auth login` sans terminal (vérifié sur Windows, v2.1.238), mais l'envoi du code sur l'entrée standard n'est vérifié qu'avec un faux `claude` : à confirmer avec un vrai code. Si le CLI exige un terminal pour lire le code, il faudra lui donner un pty.
- App Claude (version « Desktop ») : jamais essayé avec le vrai `claude -p`. À vérifier : que `set_model` (requête de contrôle en flux JSON) change bien le modèle en cours de route, que `/compact` envoyé comme message en mode `-p` compacte réellement, que les alias `opusplan` / `sonnet[1m]` sont acceptés par la version installée, et que le mode `plan` se choisit au démarrage et en cours de route.

- Santé des disques : `atoll-smart` et le format JSON de `smartctl` ne sont testés qu'avec des fichiers d'exemple. Non vérifié sur le vrai serveur (NVMe Intel) : installation de smartmontools, droits de `/run/atoll/smart`, valeurs lues.

- Relais `frame-proxy` : testé à la main contre le vrai Stirling PDF (en-tête retiré, page servie), mais pas encore déployé via compose ni vu dans une fenêtre d'Atoll. Apps à WebSocket non prises en charge par le relais.

- La connexion protège aussi, depuis la garde administrateur, le terminal, Claude, les actions Docker, le Centre d'apps et Traefik (voir docs/SECURITY.md).
- Le disque de l'hôte est monté `:ro` (`/:/host/root:ro`). Pour écrire : `FILES_HOST_WRITE=1` **et** retirer `:ro`. Le conteneur tourne avec `APP_UID` : les droits Linux de cet utilisateur s'appliquent en plus de ceux de l'app.
- Jamais testé avec un vrai disque Linux, de vrais liens symboliques (test sauté sous Windows) ni un vrai `tailscale serve` (cookie `Secure` déduit de `X-Forwarded-Proto`).
- Installateur (`install.sh`, commande `atoll`) et workflow de publication : jamais exécutés pour de vrai (seulement `--dry-run`, et un `docker build` local). Voir la fin de [docs/INSTALL.md](docs/INSTALL.md).
- Sauvegardes, corbeille et liens de partage : testés avec de faux fichiers seulement. À vérifier sur le serveur : grosses sauvegardes (durée, espace disque, mémoire), corbeille entre deux disques (copie au lieu de renommage), liens publics derrière `tailscale serve` (adresse du client, en-têtes), heure locale du conteneur pour les horaires (`TZ`).
- Les 25 nouvelles apps : images et étiquettes non vérifiées contre les registres (pas d'accès réseau pendant le développement), seul le chargeur du catalogue les valide. Les images qui tournent sans être root (Grafana, etc.) ont été écartées car les dossiers de données sont créés par Docker en root.
- Traefik (centre d'apps) : image `traefik:v3.2`, proxy `docker-socket-proxy-ro` et réseau `atoll-apps` jamais lancés pour de vrai. À vérifier : que Traefik n'a pas besoin d'autres routes Docker que celles ouvertes (conteneurs, événements, réseaux, version, ping), que `atoll update` recrée bien le réseau et le second proxy, et que Traefik joint les conteneurs. Pas encore fait : mettre les apps du catalogue sur `atoll-apps` avec leurs étiquettes `traefik.*` (il faut d'abord choisir un nom de domaine), logo officiel de Traefik.
- Adresses Traefik : jamais vues sur un vrai serveur. À vérifier : que le conteneur Traefik joint `IP-Tailscale:port` (port publié, retour par l'hôte), que le volume `atoll-traefik-dynamic` est bien accessible en écriture par `APP_UID` (chown dans `entrypoint.sh`) et que Traefik recharge le fichier à chaud. Pas de HTTPS ni d'authentification devant les noms.
- Tailnet (API Tailscale) : jamais essayé avec une vraie clé. À vérifier : les chemins de l'API (`/tailnet/-/devices`, `/tailnet/-/dns/split-dns`, `/device/{id}/authorized`), la forme de la réponse, que `PATCH` avec `null` retire bien un domaine, et que dnsmasq (image `4km3/dnsmasq`, option `--address`) tourne sans droit en plus et que le port 53 se publie sur l'IP Tailscale. Non géré : ACL, clés, routes annoncées.
- 10 apps ajoutées (ConvertX, MeTube, AdGuard Home, Vikunja, Trilium Next, draw.io, Gokapi, Komga, Homebox, Wallos) : noms d'images, ports et dossiers écrits de mémoire, jamais tirés ni lancés. Points précis à vérifier : MeTube (variables `PUID`/`PGID`/`UID`/`GID` à 0 pour écrire dans un dossier créé par Docker en root), Vikunja (tourne-t-il en root ?), Homebox (image `sysadminsmedia`), AdGuard Home (assistant : garder le port 3000), Trilium (démarre en root puis change les droits : prévu par sa doc). Aucun logo officiel.
- Piles d'apps / Authentik : jamais lancées pour de vrai. À vérifier : tag `ghcr.io/goauthentik/server:2026.8.3` (sources contradictoires sur la dernière version), variables `AUTHENTIK_POSTGRESQL__*` et absence de Redis (supprimé en 2025.10), que Docker résout `authentik-db` par son nom sur le réseau créé, démarrage de la base avant le serveur (le serveur réessaie tout seul), que `atoll update` applique `NETWORKS: 1`, mémoire (~1 Go). Pas encore : brancher Authentik devant les apps (Traefik forward-auth), Immich et Paperless-ngx sur le même mécanisme.
- RustDesk : image `rustdesk-server-s6` (hbbs + hbbr dans un conteneur). Ports 21115-21119 imposés, 21116 aussi en UDP.

## Réseau local et HTTPS : points non vérifiés
- `atoll-net` jamais lancé sur le vrai serveur : sortie réelle de `ss -H -tulpn`, `ip -j neigh` (rarement tous les appareils : seuls ceux contactés récemment), `ufw status numbered` (IPv6 `(v6)`, règles `LIMIT`), `speedtest-cli --json --secure` (à installer), `ufw` (à installer, `apt install ufw`), Wake-on-LAN en diffusion `255.255.255.255` (une seule interface, celle de la route par défaut ; l'appareil doit l'accepter), paquet `ieee-data` pour les fabricants (absent : colonne vide). Numéros de règles ufw lus dans le dernier relevé.
- HTTPS : jamais lancé avec un vrai Traefik. À vérifier : lecture de `atoll-cert.pem` / `atoll-key.pem` par Traefik (droits 0644 dans le volume), rechargement à chaud du bloc `tls`, installation de l'autorité sur Windows, macOS, iOS (réglage de confiance totale à activer) et Android, port 443 de Traefik publié sur l'IP Tailscale. Let's Encrypt n'est pas pris en charge (domaine privé).

## Modifier une app installée : points non vérifiés
- Testé avec un faux Docker seulement. À vérifier : `PrivatePort` présent dans la liste des conteneurs (sinon le formulaire retombe sur l'ordre des ports), retour aux anciens réglages quand le port est pris par un service hors Docker, étiquette `homelab-ui.env` relue après `atoll update`. Une app qui démarre puis plante n'est pas détectée.

## Mises à jour du système : points non vérifiés

- Sur un vrai serveur : `atoll-apt.path` / `.service` installés par `install.sh`, sortie réelle de `apt list --upgradable` (paquets retenus, ESM, suites `-security`), `apt-get upgrade` non interactif (`needrestart`, fichiers de configuration modifiés), reprise de l'état après un redémarrage de Docker en cours d'opération, verrou apt déjà pris (mise à jour automatique d'Ubuntu).

## Processus, tâches, journaux, 2FA : points non vérifiés
- Sur le vrai serveur : sortie de `ps -eo … user:20=` (colonnes), lecture de `journalctl` par l'utilisateur (groupes adm / systemd-journal), signaux envoyés aux processus Unity, planificateur après un redémarrage d'`atoll-services`, test du lien symbolique de `atoll-apt` / `atoll-perf` sous Linux, écriture dans `/sys` par `atoll-perf`, saisie de la clé TOTP dans une vraie application (Aegis, Google Authenticator).
- Pas fait : utilisateurs multiples et droits par dossier (demande de refonte du modèle « un administrateur + invités » de `files.py` : à concevoir à part).

## Services de l'hôte : points non vérifiés

- Installation par `install.sh` du service `atoll-services` sur un serveur réel (socket dans `/run/atoll`, `XDG_RUNTIME_DIR` / bus `--user` vus d'un service système, linger), noms de la sortie de `systemctl --user show` pour plusieurs unités, unité absente ou en échec.

## App Unity : points non vérifiés

- Arrêt après inactivité et build (`hostunity.py`) : jamais lancés sur le vrai serveur. À vérifier : que websockify garde bien une connexion établie sur 6080 tant qu'un onglet regarde (et aucune sinon), le chemin réel de l'exécutable Unity (Hub), qu'un build `-batchmode` sans écran passe (sinon ajouter `DISPLAY=:1` ou `-nographics`), la durée et la place disque d'un vrai build, l'annulation (SIGTERM au groupe de Unity), l'arrêt automatique n'est pas inscrit au journal d'audit d'Atoll (seulement au journal du service).

- noVNC encadré dans une fenêtre d'Atoll sur le vrai serveur : mot de passe VNC demandé dans le cadre, clavier et souris (focus, raccourcis du navigateur), presse-papiers, ajustement à la taille de la fenêtre (écran 1920×1080), reconnexion après arrêt / démarrage d'Unity, ouverture depuis une page https (contenu mixte), unités `openbox`, `x11vnc`, `novnc` dans la liste blanche.

## Sécurité et Stockage : points non vérifiés
- Garde administrateur : refus de la WebSocket du terminal dans un vrai navigateur (code 4403 affiché « refusé »), apps installées toujours visibles des invités.
- `atoll-storage` jamais lancé : sortie réelle de `lsblk -J -b` (clés `rm`/`hotplug` booléennes ou chaînes selon la version), montage exFAT/NTFS (`ntfs3` ou `ntfs-3g`), `rslave` sur `/` (le montage apparaît-il dans Atoll sans redémarrage ?), `zpool`/`zfs` absents, durée d'analyse d'un vrai disque (1 To, des millions de fichiers) et mémoire du conteneur pendant l'analyse. `atoll update` ne crée pas l'unité : relancer l'installation.

## Catalogue (lot 1) : points non vérifiés
- Les 8 nouvelles apps (Immich, Paperless-ngx, Grafana, Gitea, n8n, Bazarr, Wiki.js, Mosquitto) : images vérifiées sur les registres, jamais lancées. À surveiller : mémoire d'Immich, noms d'hôte des conteneurs d'accompagnement (`immich-db`…), `PAPERLESS_SOCIALACCOUNT_PROVIDERS` (OIDC), Wiki.js et n8n en root, Mosquitto (`sh -c` + fichier de configuration dans `/tmp`), compte `admin` / `admin` de Paperless.

## Connexion unique Authentik : points non vérifiés
- API v3 d'Authentik jamais appelée pour de vrai : slugs des flux (`default-provider-authorization-implicit-consent`, `default-provider-invalidation-flow`), portées `goauthentik.io/providers/oauth2/scope-*`, `redirect_uris` en `regex`, clé de signature, démarrage d'Authentik (l'API peut ne pas répondre tout de suite après l'installation). Variables `SECURITY_*` de Stirling déduites de son `settings.yml` (3.5), redirection directe (`SECURITY_SSOAUTOLOGIN`). Jeton `AUTHENTIK_BOOTSTRAP_TOKEN` seul (sans mot de passe d'amorçage) : sa création au premier démarrage n'est pas vérifiée.
- D'autres apps à raccorder : Grafana, Open WebUI, Paperless, etc. (clé `sso` du catalogue) ; les apps sans connexion propre demanderaient un proxy d'authentification (Traefik + Authentik).

## Apps perso, Internet, batterie : points non vérifiés
- Copie hors site : `restic` sur le vrai serveur (installation, `restic init` sur un vrai dépôt, parsing de `backup --json`, code de retour 3), minuteur de nuit, republication de l'état au démarrage ; test de restauration à faire à la main (`restic restore latest`).
- Connexion Authentik d'Atoll : flux complet jamais joué contre un vrai Authentik (création du fournisseur « atoll », découverte `.well-known`, claim `groups` dans `userinfo`, adresse de retour via `tailscale serve`).
- Limite de charge : portable réel (BAT1) dont le noyau expose `charge_control_end_threshold` (sinon les boutons n'apparaissent pas) ; seuil réappliqué au démarrage par `atoll-battery.service` ; unité créée par `atoll update` (`--units-only`).
- Wi-Fi : portable réel avec radio rfkill (`/sys/class/rfkill/*/type` = `wlan`) ; écriture de `soft` par le service root, état conservé au redémarrage par systemd-rfkill ; détection du câble (`device` sans `wireless`, `operstate` = `up`) sur le vrai matériel.
- Funnel : syntaxe de `tailscale funnel` avec cible `http://<ip-tailscale>:port`, forme de `tailscale serve status --json`, ports 8443/10000 seulement (443 pris par Atoll), prérequis (HTTPS activé, attribut Funnel dans les ACL). `atoll-expose` jamais lancé : relancer l'installation pour créer l'unité.
- Batterie : sysfs et NUT (`upsc`) jamais lus sur du vrai matériel.
- Apps perso : image réelle, droits des dossiers de données créés par Docker en root.

## Partages réseau : points non vérifiés

- Variables de l'image `ghcr.io/servercontainers/samba:smbd-only-latest` (`ACCOUNT_*`, `UID_*`, `SAMBA_VOLUME_CONFIG_*`), propriétaire des fichiers créés (`force user`), `veto files`, connexion réelle depuis Windows, macOS et téléphone, port 445 déjà pris par un Samba de l'hôte.

## Notifications push (PWA) : points non vérifiés

- Testé seulement avec un faux envoi (`test_push.py`) et le chiffrement local de `pywebpush`. Jamais reçu sur un vrai appareil. À vérifier : abonnement depuis l'iPhone (PWA ajoutée à l'écran d'accueil) et Android, acceptation du `sub` VAPID `https://github.com` par Apple, accès sortant du conteneur vers les services de push, cookie de session (`SameSite=Strict`) envoyé par le service worker pour les boutons Autoriser / Refuser, ouverture de la bonne app au clic (fenêtre déjà ouverte ou non).
