# Sécurité

Principe : l'app n'est joignable que par Tailscale ; chaque action passe par une liste blanche, est journalisée,
et les actions destructives demandent une confirmation.

## Docker

- Accès uniquement via docker-socket-proxy (`POST`, `IMAGES`, `CONTAINERS` activés).
- `docker_client.py` ajoute une liste blanche de (méthode, chemin). Toute requête hors liste est refusée avant d'atteindre le proxy.
- Arrêt et redémarrage d'un service : `confirm: true` requis. Désinstallation d'une app du catalogue : idem.

## Centre d'apps

- Conteneurs jamais privilégiés, pas de capacités supplémentaires, pas de réseau hôte, pas de `docker.sock`.
- Ports liés à l'IP Tailscale (`STORE_BIND_IP`). Étiquette `homelab-ui.store` sur chaque conteneur créé.
- Désinstallation seulement des conteneurs portant l'étiquette ; les données sont conservées.
- Le catalogue est validé au chargement ; une entrée invalide empêche le démarrage.
- **Accès au tailnet (API Tailscale)** : désactivé par défaut. La clé d'API agit sur tout le tailnet ; elle est stockée **en clair dans la base d'Atoll** (volume `homelab-ui-data`) : qui lit ce volume ou devient administrateur d'Atoll peut s'en servir. Garde-fous : activation par l'administrateur seulement et refusée sans compte administrateur (sinon tout le tailnet y aurait accès), avertissement explicite, clé jamais renvoyée ni journalisée, liste blanche de 5 requêtes (appareils, split DNS, autoriser, retirer), confirmation pour retirer un appareil, audit de chaque action. Conseil : clé qui expire (90 jours), à révoquer dans la console Tailscale après désactivation.
- Mises à jour des apps du Centre d'apps : la liste blanche gagne `GET /images/{nom}/json` (lecture de l'identifiant d'une image, noms sans `..`). La mise à jour ne touche que les conteneurs portant l'étiquette `homelab-ui.store`, demande une confirmation, est refusée en lecture seule et inscrite à l'audit ; les conteneurs sont recréés depuis le catalogue (jamais depuis une configuration lue ailleurs) et les dossiers de données ne sont pas touchés. Si la recréation échoue après le retrait, l'app est absente jusqu'à une réinstallation avec le même dossier.
- Piles d'apps (Authentik…) : un réseau privé par pile (`atoll-<id>`), créé et supprimé par Atoll ; le proxy Docker en écriture a donc `NETWORKS: 1`, mais la liste blanche d'Atoll n'autorise que `POST /networks/create` et `DELETE /networks/{nom}` (jamais connecter un conteneur existant). Seul le conteneur principal publie des ports (IP Tailscale). Les mots de passe de la pile sont tirés au hasard et gardés **en clair** dans la base d'Atoll, aussi visibles dans les variables d'environnement des conteneurs (que le proxy en lecture seule de Traefik peut lire) ; ils ne sont jamais renvoyés par l'API ni écrits dans l'audit.
- Adresses Traefik : Atoll n'écrit que `atoll.yml` dans un volume dédié (`TRAEFIK_DIR`), lu en lecture seule par Traefik. Domaine et noms sont validés (`^[a-z0-9-]` et domaine DNS) puis sérialisés en JSON : aucune injection de configuration. Seuls les ports publiés par Docker sur l'IP Tailscale ou sur toutes les interfaces peuvent recevoir un nom ; les actions sont dans le journal d'audit. Traefik n'ajoute pas d'authentification : un nom est aussi ouvert que le port derrière.
- Réseau dédié `atoll-apps` (`STORE_NETWORK`) : seules les apps marquées `network: true` y entrent (aujourd'hui Traefik). Il contient le proxy Docker **en lecture seule** (`docker-socket-proxy-ro` : conteneurs, événements, réseaux ; `POST: 0`), jamais Atoll ni le proxy en écriture. Traefik ne monte pas `docker.sock` ; il ne publie que les conteneurs portant `traefik.enable=true`. Limite : un conteneur de ce réseau peut lire la liste des conteneurs, variables d'environnement comprises. Ne pas y mettre une app qui n'est pas de confiance.

## Authentification

- Un compte admin issu de `ADMIN_USER` / `ADMIN_PASSWORD`. Mot de passe haché avec scrypt.
- Jeton de session en cookie `hl_session` (HttpOnly, SameSite=Strict, Secure en HTTPS). Seul son SHA-256 est stocké. Durée 12 h.
- Verrouillage : 5 échecs en 300 s par clé (en-tête `tailscale-user-login` ou IP cliente).
- Sans mot de passe défini : connexion désactivée, tout le monde est invité.

## Fichiers

- Invité : racine du partage seulement, en lecture seule dès que la connexion est activée.
- Admin : disque de l'hôte monté en lecture seule ; écriture si `FILES_HOST_WRITE=1` et volume en lecture-écriture.
- Chemins résolus (liens symboliques compris) ; impossible de sortir de la racine de la portée.
- **Invisibles et inaccessibles** : `/proc /sys /dev /run /var/run /var/lib/docker /var/lib/containerd`, dossiers
  `.ssh .gnupg .aws .kube .docker .password-store`, fichiers secrets (`.env`, `.env.*`, `id_rsa*`, `id_ed25519*`, `*.pem`, `*.key`,
  `*.kdbx`, `shadow*`, `ssh_host_*`, `authorized_keys`, `homelab.db*`…), plus `FILES_DENY`.
- **Protégés en écriture** : `/etc /boot /usr /bin /sbin /lib* /var /root /snap /opt`.
- Suppression et renommage refusés à profondeur < 3 (ex. `/home`, `/srv/partage`). Suppression : `confirm`, et `recursive` pour un dossier.
- Déplacer, copier, compresser, extraire, créer : réservés à l'admin (zones inscriptibles), jamais d'écrasement, inscrits à l'audit.
  Les archives créées et les copies **écartent les secrets** et les liens symboliques ; l'extraction refuse `../`, les chemins absolus,
  les liens symboliques et les noms de secrets, et plafonne à 4 Go / 50 000 fichiers (taille réelle comptée à l'écriture, dossier supprimé si dépassement).
  La recherche et le zip d'un dossier respectent la portée (les secrets n'apparaissent pas).
- Envoi : ne remplace jamais un fichier (`a.png` devient `a (1).png`). Aperçus : images raster et texte ; SVG et HTML en téléchargement seulement.

## Corbeille, liens de partage, sauvegardes

- **Corbeille** : réservée à l'administrateur ; mêmes interdits que la suppression (secrets, zones protégées, profondeur < 3). Rien n'est écrasé à la restauration. Purger un élément ou vider la corbeille demande `confirm`. Tout est inscrit à l'audit (`trash`, `restore`, `purge`, `trash-empty`).
- **Liens de partage** : seule surface publique ajoutée (`/s/{jeton}`, atteignable par quiconque joint le serveur via Tailscale). Jeton aléatoire de 192 bits, création et révocation réservées à l'admin, mot de passe stocké en scrypt, blocage après 5 échecs en 10 min par (jeton, adresse), page avec `Content-Security-Policy` stricte, jamais d'aperçu HTML/SVG (téléchargement forcé), un dossier est servi en .zip sans secrets ni liens symboliques. Un lien dont la cible disparaît ou sort de la portée répond 404. Audit : `share`, `unshare`, `share-download` (acteur `public:<adresse>`).
- **Sauvegardes** : réservées à l'admin ; sources et destination passent par `resolve` (secrets et zones protégées refusés, destination inscriptible). Les archives écartent secrets et liens symboliques et **ne contiennent pas** leur dossier de destination. La restauration crée toujours un nouveau dossier. Supprimer une tâche ou une archive demande `confirm`. Audit : `backup-create`, `backup`, `backup-restore`, `backup-purge`, `backup-delete`.

## Installation et réglages

- **Code d'installation** : 12 caractères (alphabet sans O/0/I/1), imposé par `SETUP_CODE` ou tiré au hasard ; comparaison en temps constant, 5 essais ratés = blocage 5 min par adresse, supprimé de la mémoire dès le compte créé, route `setup` en 404 ensuite. Tant que le compte n'existe pas, l'app reste ouverte comme avant (comportement historique sans mot de passe) : n'installer que sur un réseau Tailscale.
- **Mot de passe** : 10 caractères minimum ; le changer déconnecte les autres appareils ; refusé si `ADMIN_PASSWORD` est défini.
- **Réglages** (`/api/settings`) : administrateur seulement, audités (`settings`). Seuls trois réglages « sûrs » sont modifiables ; montages, ports et accès à Docker restent hors de portée de l'app (fichier `.env`, commande `atoll`), pour qu'elle ne puisse pas élargir ses propres droits. L'interrupteur « écriture sur le disque » n'agit que si l'hôte a monté le disque en lecture-écriture (`atoll reconfigure --disk-write`).
- **Image** : publique, sans secret (les secrets sont dans le `.env` 600 de chaque machine). Le conteneur démarre en root uniquement le temps de `chown /data`, puis `setpriv` passe à l'UID de l'hôte. Le workflow n'utilise que le `GITHUB_TOKEN` du dépôt (droit `packages: write`).
- **Installateur** : exécuté en root ; installe Docker et Tailscale depuis leurs scripts officiels, écrit `.env` en 600, n'ouvre aucun port hors Tailscale (écoute sur `127.0.0.1` derrière `tailscale serve`, ou sur l'IP Tailscale).

## Redémarrer / éteindre

- `POST /api/system/update` : mêmes garde-fous (administrateur, `confirm: true`, lecture seule refusée, audit `system-update` avant l'envoi). Atoll n'envoie **que** la dernière version publiée qu'il a lui-même relevée (jamais une valeur fournie par le client) dans `/run/atoll/update` ; le service root `atoll-update` n'accepte que `X.Y.Z` (regex stricte) et exécute `atoll update --version X.Y.Z`. Quiconque écrit dans ce dossier peut donc faire (re)télécharger une version d'Atoll de `ghcr.io/badyssblt/atoll`, rien de plus. Les tags viennent de l'API GitHub : un tag publié par erreur serait installé sur demande de l'administrateur.
- `POST /api/system/power` : administrateur seulement (si la connexion existe), `confirm: true`, mode lecture seule refusé, journalisé avant l'envoi. Atoll ne reçoit aucun droit : il écrit `reboot` ou `poweroff` dans `/run/atoll/power` (dossier 0700 de `APP_UID`). Le service root `atoll-power` de l'hôte ne reconnaît que ces deux mots. Quiconque peut écrire dans ce dossier (l'utilisateur `APP_UID` de l'hôte, et Atoll) peut donc redémarrer ou éteindre le serveur, rien de plus.
- Santé des disques : le service root `atoll-smart` de l'hôte lance `smartctl --json` (commande fixe, aucun argument venant d'Atoll) et écrit des fichiers lisibles dans `/run/atoll/smart`. Atoll les lit seulement ; un fichier forgé par `APP_UID` ne peut que fausser l'affichage et les alertes.

## Partages réseau (SMB)

Réservés à l'administrateur, refusés en lecture seule, écrits au journal (`netshare-*`). Atoll gère un seul conteneur Samba (`atoll-samba`), jamais privilégié, qu'il recrée à chaque changement. Un dossier doit exister sur le disque de l'hôte vu par Fichiers ; `/etc`, `/var`, `/root`, `/opt`, `/boot`, `/usr`, `/proc`… et les dossiers de secrets (`.ssh`, `.gnupg`…) sont refusés ; dans un partage, secrets, clés et fichiers cachés sont invisibles (`veto files`). Le port 445 n'est publié que sur l'IP Tailscale ; « réseau local » est une case à cocher. Un partage invité est toujours en lecture seule. **Les mots de passe des comptes sont gardés en clair dans la base d'Atoll** (Samba les reçoit dans l'environnement du conteneur à sa création) : jamais renvoyés par l'API ni écrits dans le journal, mais lisibles par quiconque lit la base ou inspecte le conteneur via Docker.

## Services de l'hôte (Unity, serveur de jeu…)

Réservés à l'administrateur, refusés en lecture seule, écrits au journal (`hostsvc-start|stop|restart`, arrêt et redémarrage avec `confirm: true`). Atoll n'exécute rien : il écrit un nom et une action fixe (`start`, `stop`, `restart`) sur un socket Unix (`/run/atoll/services.sock`, 0600, propriétaire = utilisateur de l'hôte). Le service `atoll-services` tourne sous cet utilisateur, **jamais en root**, ne lance que `systemctl --user`, et refuse tout nom absent de `~/.config/atoll/host-services`. Ce fichier est écrit par l'utilisateur seul : Atoll ne peut ni l'allonger ni le lire. Les unités système (root) ne sont pas gérables. Risque résiduel : démarrer ou arrêter une unité listée (une unité qui lance un programme, comme un éditeur, le fait au nom de l'utilisateur) ; ne liste que des unités dont tu acceptes qu'Atoll puisse commander l'état.

**Unity (build, arrêt après inactivité)** : Atoll n'envoie que `unity_status`, `unity_build` (avec `stop_editor`) et `unity_cancel`. L'exécutable, le projet, le dossier de sortie et la cible sont lus dans `~/.config/atoll/unity`, écrit par l'utilisateur seul : Atoll ne choisit ni la commande ni les chemins. Fermer l'éditeur pour compiler demande `confirm: true`. Audit `unity-build`, `unity-build-cancel`. L'arrêt après inactivité est décidé par `atoll-services` lui-même (aucun ordre d'Atoll).

## Mises à jour du système (apt)

Réservées à l'administrateur, refusées en lecture seule, écrites au journal (`apt-check`, `apt-upgrade` ; l'installation demande `confirm: true`). Atoll n'exécute rien : il dépose un seul mot, `check` ou `upgrade`, dans `/run/atoll/apt`. Le service `atoll-apt` tourne en **root** (c'est apt) mais ne comprend que ces deux mots (tout autre contenu est ignoré), lance des commandes fixes (`apt-get update`, `apt-get -y upgrade` avec `--force-confold`, jamais `dist-upgrade` ni `remove` : rien n'est supprimé, les paquets retenus restent retenus) et ouvre les fichiers de la boîte aux lettres sans suivre de lien symbolique (`O_NOFOLLOW`, création exclusive puis remplacement). Le script est lu dans `/opt/atoll`, propriété de root. Risque résiduel : une mise à jour de paquets installe du code du dépôt Ubuntu en root, comme `apt upgrade` à la main ; elle peut redémarrer Docker ou Tailscale (Atoll peut être brièvement indisponible).

## Processus, tâches planifiées, journaux, double authentification
- **Arrêt de processus** : `atoll-services` n'envoie un signal (TERM ou KILL seulement) qu'à un processus de **son** utilisateur, après avoir recontrôlé son propriétaire et son instant de démarrage (anti-réutilisation de numéro) ; noms protégés (systemd, sshd, dockerd, containerd, tailscaled, tmux…) et processus d'Atoll refusés. Administrateur, confirmation, audit `proc-kill`.
- **Tâches planifiées = l'équivalent d'un `crontab -e` donné à l'administrateur d'Atoll** (commande libre sous l'utilisateur du serveur, jamais root). C'est pourquoi la fonction est **éteinte** tant que l'utilisateur n'a pas créé lui-même `~/.config/atoll/allow-tasks` ; Atoll ne peut pas créer ce fichier. Audit `task-save` (avec la commande), `task-run`, `task-delete`.
- **Journal du système** : filtres validés (unité, gravité, période, texte), jamais de commande libre ; lecture seule.
- **Double authentification (TOTP)** : facultative. Le secret est gardé en clair dans la base SQLite d'Atoll (il faut le recalculer) : qui lit la base lit aussi le secret, mais il a alors déjà les empreintes de mot de passe. Chaque code n'est accepté qu'une fois ; un mauvais code compte comme un échec de connexion (5 par 5 minutes). Pas de codes de secours : si le téléphone est perdu, supprimer la ligne `totp` de la table `users` sur le serveur.
- **Sessions** : la liste montre l'adresse et le navigateur ; seul le début de l'empreinte sert d'identifiant. Changer le mot de passe déconnecte déjà les autres appareils.

## Stockage (espace occupé, disques)
- **Espace occupé** (`/api/usage`) : lecture seule, même portée que Fichiers (invité : dossier partagé), zones cachées jamais parcourues, liens jamais suivis ; un secret compte dans les totaux mais n'est jamais nommé. Un parcours à la fois, plafonné (2 M entrées, 90 s).
- **Disques** (`/api/storage`) : administrateur, refusé en lecture seule, audit `storage-mount|unmount|snapshot`. Atoll dépose une ligne dans `/run/atoll/storage` ; le service **root** `atoll-storage` revérifie l'argument contre `lsblk` (disques USB / amovibles seulement) ou `zfs list`, monte sous `/media/atoll` en `nosuid,nodev,noexec` (FAT/exFAT/NTFS donnés à l'utilisateur de l'hôte), ne démonte que ce qu'il a monté et ne supprime jamais d'instantané. Risque résiduel : quiconque écrit dans `/run/atoll` peut monter ou éjecter une clé USB, ou créer des instantanés (place disque).
- Le disque de l'hôte est monté dans Atoll en `rslave` : les montages faits après le démarrage d'Atoll y apparaissent (lecture seule si `HOST_MOUNT_MODE=ro`).

- Mode « Tout autoriser » (Claude) : aucune permission demandée, Claude agit sans confirmation dans le dossier choisi ; administrateur seulement, choisi explicitement à la création.

## Apps du catalogue qui tournent en root

- Grafana, n8n, Wiki.js et Mosquitto déclarent `user: "0"` : sinon Docker crée leur dossier de données en root et l'app ne peut pas y écrire. Elles restent sans privilèges (`no-new-privileges`, aucune capacité ajoutée, pas de socket Docker), seulement root *dans* leur conteneur. Mosquitto accepte les connexions anonymes (réseau Tailscale seulement).

## Connexion unique (Authentik)

- Atoll lit `AUTHENTIK_BOOTSTRAP_TOKEN` dans l'environnement du conteneur Authentik (via `docker inspect`) : c'est un jeton d'**administrateur** d'Authentik, qu'Atoll n'utilise que pour créer le fournisseur et l'application d'une app du catalogue. Il est gardé par Atoll (secret du catalogue) et jamais renvoyé par l'API.
- Adresse de retour du fournisseur : expression régulière limitée à l'IP Tailscale du serveur et au domaine choisi dans Traefik, avec le seul chemin de rappel de l'app.
- Avec `loginMethod: oauth2`, Stirling n'accepte plus de mot de passe local : si Authentik tombe, l'app est inaccessible jusqu'à son retour.

## Apps perso et exposition sur Internet

- Une app perso lance **n'importe quelle image**, non relue par Atoll : conteneur sans privilèges, `no-new-privileges`, ports liés à l'IP Tailscale, volumes confinés sous `STORE_DATA_ROOT/<dossier>/<sous-dossier>`, ni commande, ni secrets, ni réseau, ni conteneurs annexes. Administrateur seulement.
- **Funnel rend l'app publique, sans aucune authentification d'Atoll.** Ports 8443 et 10000 seulement, cible limitée aux ports publiés par un conteneur `homelab-ui.store`. Risque résiduel : qui écrit dans `/run/atoll` peut publier un tel port.
- Onduleur : NUT lu par `atoll-services` (lecture seule).

## Mode silencieux (processeur)
Administrateur, refusé en lecture seule, audit `perf-mode`. Atoll dépose un seul mot (`quiet`, `balanced` ou `full`) dans `/run/atoll/perf` ; le service `atoll-perf` (root) n'écrit que `no_turbo` et `max_perf_pct` (ou `boost` et `scaling_max_freq` hors Intel) avec des valeurs fixes, sans suivre de lien symbolique. Pas de risque pour les données ; le plein régime peut faire chauffer le serveur.

## Terminal et Claude Code

- Attache seulement aux sessions tmux listées par le serveur tmux de l'hôte. `POST /api/terminal/sessions` ouvre un nouveau shell (`tmux new-session -d -s NOM`, nom limité à `[A-Za-z0-9_-]{1,32}`, jamais de commande libre) ; il refuse si aucun serveur tmux ne tourne sur l'hôte, pour ne jamais lancer de shell *dans le conteneur*. `READ_ONLY=1` : ni création ni saisie.
- Écrire dans tmux ou créer un shell = agir avec les droits de `APP_UID` sur l'hôte, pour quiconque atteint l'app par Tailscale (voir « Surfaces encore ouvertes »). Création, attache et détache sont journalisées ; la saisie ne l'est pas.
- Hook de permission : jeton `HOOK_TOKEN` (en-tête `x-hook-token`). Le script ne décide jamais « allow » ou « deny » en cas de doute.
- **Notifications push** (`push.py`, `public/sw.js`) : abonnement réservé à l'administrateur, audité (`push-subscribe`). Le texte de chaque alerte et de chaque demande de Claude (outil + cible, ex. la commande) passe **chiffré** par le service de push du navigateur (Apple, Google, Mozilla) et s'affiche sur l'écran verrouillé selon les réglages du téléphone. Les boutons Autoriser / Refuser de la notification appellent la route habituelle `POST /api/claude/permissions/{id}` avec le cookie de session (audit, lecture seule respectés) ; session expirée : Atoll s'ouvre à la place. Clé privée VAPID en base (`push_keys`).

- **Conversations Claude Code depuis l'app** (`agent.py`, `scripts/claude-runner.py`) : c'est le seul endroit où Atoll peut faire agir un programme sur l'hôte, donc le plus sensible. Atoll n'exécute rien : il écrit des ordres JSON fixes (démarrer, message, interruption, réponse à une permission) sur un socket Unix (`/run/atoll/claude.sock`, 0600, propriétaire = utilisateur de l'hôte). Le service `atoll-claude` tourne sous cet utilisateur, **jamais en root**, et lance `claude -p` avec des arguments **imposés** : mode de permission « default » (jamais `bypassPermissions`), `--permission-prompt-tool stdio`, dossier absolu existant, identifiant UUID. Chaque outil que Claude veut utiliser (écrire un fichier, lancer une commande) passe par une demande dans Atoll (`PermissionBroker`, boutons Autoriser / Refuser, audit) ; sans réponse avant le délai, c'est refusé. Mode lecture seule : tous les ordres sont refusés. Risque résiduel : quiconque peut écrire dans le socket (l'utilisateur de l'hôte, Atoll) peut démarrer une session dans n'importe quel dossier de cet utilisateur ; ce qu'elle fait reste soumis aux permissions ci-dessus et à celles de `~/.claude/settings.json`. Si tu autorises « toujours » un outil dans Claude Code, ce choix vaut aussi ici.

## Surfaces encore ouvertes (à savoir)

- Réseau (`netctl.py`, `atoll-net.py`) : administrateur seulement, refusé en lecture seule, audit de chaque action. Le service root ne comprend que `scan`, `wake MAC`, `speedtest`, `allow|deny PORT/proto [source]`, `delete N`, `enable`, `disable` (arguments revérifiés, commandes sans shell). Le pare-feu ne se coupe pas l'accès : `enable` autorise Tailscale et SSH d'abord, la règle `tailscale0` ne se retire pas. Les ports publiés par Docker contournent ufw. HTTPS Traefik : autorité locale limitée au domaine, clé de l'autorité jamais écrite dans le volume de Traefik ; le certificat de l'autorité (public) se télécharge, le client doit l'installer lui-même.
- Tant qu'aucun compte administrateur n'existe, tout reste ouvert (comportement historique). Ensuite, terminal, Claude Code, actions Docker, Centre d'apps et Traefik sont réservés à l'administrateur (`need_admin` dans `main.py` ; exceptions : `GET /api/store` pour le lanceur — sans les variables d'environnement choisies dans « Gérer », lues par `GET /api/store/{id}/config` réservé à l'administrateur —, `POST /api/hook/permission` authentifié par jeton). La liste des services Docker, le Moniteur et le dossier partagé restent visibles des invités.
- Cookie `Secure` derrière `tailscale serve` : non vérifié.
- Les logos officiels restent la propriété de leurs projets (voir `LOGOS.md`).

## Connexion avec Authentik (OpenID Connect)

- Activée par l'administrateur (Réglages › Sécurité) ; il faut qu'un administrateur local existe. Flux « code » avec PKCE ; l'état est à usage unique (10 min) et lié à un cookie `hl_oidc` (SameSite=Lax, limité à `/api/auth/oidc`).
- Le code est échangé côté serveur, puis `userinfo` lu directement chez Authentik : aucune signature de jeton à valider côté navigateur.
- Seuls les comptes du groupe Authentik choisi deviennent administrateurs ; tout autre compte est refusé et inscrit au journal. Sessions « sso:<nom> » : le préfixe est interdit pour les comptes locaux.
- Le secret du client est gardé en clair en base (comme le secret de la double authentification : il faut pouvoir l'envoyer à Authentik). L'adresse de retour est limitée à l'adresse d'Atoll utilisée au moment de l'activation.
- Si Authentik tombe, la connexion locale (mot de passe) reste disponible : ne supprime pas le compte administrateur local.

## Wi-Fi

- Atoll dépose seulement `on` ou `off` dans `/run/atoll/wifi` (administrateur, mode lecture seule refusé, audit). Le service root `atoll-wifi` n'écrit que `soft` des radios rfkill de type `wlan`.
- Éteindre est refusé sans connexion filaire établie (vérifié par Atoll pour le message, par le service root pour la sécurité) : on ne peut pas se couper soi-même. Allumer reste toujours permis.

## Copie hors site (restic)

- Mot de passe du dépôt et clés du fournisseur : uniquement dans `/etc/atoll/offsite.json` (root, 0600), écrit par `sudo atoll offsite` ou par le formulaire Sauvegardes › Hors site. Atoll ne les relit jamais : le formulaire les dépose une fois dans `/run/atoll/offsite-config` (fichier 0600, tmpfs), le service root les teste, les enregistre et supprime le fichier ; mot de passe vide = on garde l'ancien.
- Administrateur seulement, mode lecture seule refusé, audit (sans aucun secret) : le mot « run » dans `/run/atoll/offsite`, et la configuration (`POST /api/offsite/config`, noms de variables et chemins absolus contrôlés côté Atoll puis par le service root). Un compte administrateur d'Atoll peut donc changer la destination des copies.
- L'état publié (`/run/atoll/offsite.json`, lisible par tous) ne contient ni mot de passe ni identifiants d'URL.
- Sans le mot de passe du dépôt, les copies sont illisibles : le garder ailleurs que sur ce serveur.
