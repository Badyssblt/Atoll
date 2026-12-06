# Installation

## En une commande

```bash
docker pull ghcr.io/badyssblt/atoll:latest && docker run --rm ghcr.io/badyssblt/atoll:latest cat /dist/install.sh | sudo bash
```

`docker run` ne retélécharge pas une étiquette déjà présente : sans le `docker pull`, une vieille copie locale de `latest` installerait une ancienne version.
Si l'installation semble bloquée sur le HTTPS, active-le dans la console Tailscale (DNS → HTTPS Certificates) ou ajoute `--no-tailscale-serve` (Atoll écoutera alors en http sur l'IP Tailscale).

Aucun code source sur le serveur : l'image publiée sur ghcr.io contient Atoll **et** ses fichiers d'installation (`/dist` : `install.sh`,
`docker-compose.yml`, `docker-compose.gpu.yml`, commande `atoll`, hook Claude Code). Prérequis : Ubuntu Server ou Debian avec Internet, Docker
(`curl -fsSL https://get.docker.com | sudo sh` sinon) et un compte [Tailscale](https://tailscale.com). Lancer le script avec `sudo`
**depuis ton compte habituel** : c'est l'utilisateur dont Atoll montre les sessions tmux et Claude Code (`--user NOM` pour un autre).

Pour une version précise : `docker run --rm ghcr.io/badyssblt/atoll:1.2.0 cat /dist/install.sh | sudo bash` (le script de cette version installe cette version).
Si tu as déjà téléchargé le script : `sudo bash install.sh --help` (options `--image`, `--dir`, `--share`, `--user`, `--disk-write`, `--gpu`, `--dry-run`…).

## Ce que fait `install.sh`

1. Installe Tailscale s'il manque ; `tailscale up` si la machine n'est pas encore sur ton réseau (un lien à ouvrir s'affiche). Docker est installé s'il manque.
2. Télécharge l'image et extrait ses fichiers d'installation dans `/opt/atoll` (sans toucher à un `.env` existant).
3. Crée le dossier partagé (`/srv/partage`), `~/.claude` si absent, et une règle `tmpfiles.d` qui recrée `/tmp/tmux-UID` à chaque démarrage (sinon Docker le créerait en root).
4. Détecte le GPU Nvidia (`docker-compose.gpu.yml` ajouté seulement s'il est utilisable).
5. Essaie `tailscale serve` (HTTPS sur `https://<machine>.<tailnet>.ts.net`, Atoll n'écoute alors que sur `127.0.0.1`) ; sinon Atoll écoute en http sur l'IP Tailscale.
6. Écrit `/opt/atoll/.env` (droits 600) : secrets tirés au hasard, code d'installation, fuseau de la machine, image installée. **Relancer le script conserve ces valeurs.**
7. Installe la commande `atoll`, fait `docker compose pull` puis `up -d`, attend que l'app réponde, affiche l'adresse et le code.

Lancé depuis une **copie des sources** (le dossier contient `Dockerfile`), le script construit l'image sur place au lieu de la télécharger
(`docker-compose.build.yml`) : pratique pour tester une modification.

## Publier l'image (côté développeur)

Le workflow [`.github/workflows/image.yml`](../.github/workflows/image.yml) construit et publie (les tests ne tournent pas dans la CI : les lancer en local avant de tagger) : construction
`linux/amd64` seulement (plus rapide ; remettre `linux/arm64` dans `image.yml` pour un serveur ARM), puis publication sur `ghcr.io/badyssblt/atoll`.

```bash
git tag v1.0.0 && git push origin v1.0.0     # publie 1.0.0 et latest (« latest » seulement pour une version sans suffixe : pas v1.0.0-rc1)
```

Lancement manuel (onglet Actions → Image → Run workflow) : publie le tag `dev`, jamais `latest`.
**Une seule fois, après la première publication** : rendre le paquet public (GitHub → ton profil → Packages → `atoll` → Package settings → Change visibility → Public),
sans quoi les serveurs devront faire `docker login ghcr.io`. L'image ne contient aucun secret (ils sont dans le `.env` de chaque machine).

## Version de tmux

Le client tmux de l'image et le serveur tmux de l'hôte doivent avoir **la même version** (`tmux -V`), sinon le terminal affiche « server exited unexpectedly ». L'image embarque tmux 3.6 ; pour une autre version de l'hôte, reconstruire avec `--build-arg TMUX_VERSION=…` (ou installer depuis les sources avec `docker-compose.build.yml`).

## Première connexion (dans l'app)

Tant qu'aucun administrateur n'existe, un assistant plein écran demande : le code d'installation, l'identifiant et le mot de passe
(10 caractères minimum), puis le fuseau horaire, la durée de la corbeille et (si le disque est monté en écriture) l'écriture sur le disque.
Il se termine par les lignes à copier pour brancher Claude Code. Le code a 12 caractères, 5 essais ratés bloquent 5 minutes, il disparaît une fois le compte créé.
Code oublié : `atoll code`.

## Ce qui se règle où

| Dans l'app (Réglages) | Sur le serveur (`atoll`, `.env`) |
|---|---|
| mot de passe, fuseau horaire, durée de la corbeille, interrupteur d'écriture sur le disque, sauvegardes, partages | montages (disque en lecture-écriture), dossier partagé, GPU, ports, accès à Docker, mises à jour |

Atoll ne modifie jamais sa propre configuration Docker : il ne peut donc pas élargir ses propres droits.

## Des noms au lieu des ports (Traefik + DNS du tailnet)

But : ouvrir `jellyfin.maison.lan:8088` au lieu de `100.x.y.z:8096`, depuis tous les appareils Tailscale. Rien à acheter.

Comment ça marche : le **DNS du tailnet** (une app du centre d'apps) répond « c'est l'IP Tailscale du serveur » à tout nom finissant par ton domaine ;
**Traefik** lit ensuite le nom dans la requête et l'envoie vers le bon service. Tailscale ne fait que dire à tes appareils d'interroger ce DNS pour ce domaine.

1. **Choisir un domaine privé**, qui n'existe pas sur Internet : `maison.lan` ou `home.arpa`. Pas `.local` (réservé à mDNS), pas un domaine public que tu utilises
   (si tu en as un, prends un sous-domaine comme `maison.monsite.fr`). Il n'est créé nulle part : tu le saisis dans Atoll.
2. **Installer Traefik** (Centre d'apps), puis dans sa fiche › **Adresses** : saisir le domaine et enregistrer.
3. **Installer « DNS du tailnet »** (Centre d'apps). Refusé tant que le domaine n'est pas choisi ; si tu le changes plus tard, réinstalle l'app.
4. **Dire à Tailscale d'interroger ce DNS pour ton domaine**, de l'une de ces deux façons :
   - *À la main* : https://login.tailscale.com/admin/dns › Nameservers › Add nameserver › Custom › IP Tailscale du serveur (`100.x.y.z`) ›
     cocher **Restrict to domain** (sans ça, *toutes* les requêtes DNS de tes appareils iraient à ce serveur, qui ne sait répondre qu'à ton domaine) › saisir le domaine › Save.
   - *Depuis Atoll* : Réglages › **Tailnet** › activer l'accès (clé d'API créée dans la console, Settings › Keys ; lire l'avertissement : elle agit sur tout le tailnet),
     puis « Configurer le DNS du tailnet ». Tu peux désactiver l'accès ensuite : la clé est effacée d'Atoll, le DNS reste configuré chez Tailscale.
5. **Tester** : depuis un autre appareil Tailscale, `nslookup test.maison.lan` doit répondre l'IP Tailscale du serveur (ou Réglages › Tailnet › Tester).
6. **Nommer les services** : Traefik › Adresses : cocher les services et ajuster les noms. À l'installation d'une nouvelle app web, la case « Lui donner une adresse avec Traefik » le fait directement.

Ouvrir une adresse : `http://jellyfin.maison.lan:8088` (8088 = port d'entrée HTTP de Traefik, affiché dans le panneau Adresses). HTTP seulement, sans HTTPS ;
les ports des services restent ouverts sur l'adresse Tailscale (les noms s'ajoutent, ils ne les remplacent pas). Cela demande `atoll update` sur un serveur installé avant cette fonction
(nouveau `docker-compose.yml` : réseau `atoll-apps`, second proxy Docker en lecture seule, volume partagé de Traefik). Détails de sécurité : [SECURITY.md](SECURITY.md).

## Commande `atoll`

| Commande | Effet |
|---|---|
| `atoll status` / `url` / `code` | état, adresse, code d'installation |
| `atoll logs [service]` | journaux en direct |
| `atoll start` / `stop` / `restart` | cycle de vie |
| `atoll offsite` | configure la copie chiffrée hors site en terminal (restic ; `sudo apt install restic` d'abord), même formulaire que Sauvegardes › Hors site : dépôt, mot de passe, dossiers. Une copie part ensuite chaque nuit ; « Copier maintenant » est dans Sauvegardes |
| `atoll update [--version X.Y.Z]` | (aussi proposé par une carte de notification dans l'app quand une version sort : voir ci-dessous) télécharge la dernière image (ou celle indiquée), met à jour les fichiers d'installation et relance (quelques secondes) ; revenir en arrière = `atoll update --version <ancienne>` |
| `atoll reconfigure --disk-write` / `--no-disk-write` / `--share DIR` / `--gpu` / `--no-gpu` | change la configuration de l'hôte et relance |
| `atoll uninstall [--purge]` | arrête ; `--purge` supprime aussi base, corbeille et historique (le dossier partagé n'est jamais touché) |

## Mettre à jour depuis l'app

Quand une nouvelle version est publiée (tag `vX.Y.Z` sur GitHub), une carte apparaît en direct dans Atoll : « Plus tard » ou « Mettre à jour… ».
La mise à jour passe par le service root `atoll-update` (installé par `install.sh`, comme `atoll-power`) qui lance `atoll update --version X.Y.Z` ;
Atoll redémarre quelques secondes et la page se recharge seule. Journal : `/run/atoll/update.log`. Sur un serveur installé avant cette fonction, relancer
la commande d'installation une fois ; sinon la carte rappelle `atoll update`. Une installation construite depuis les sources (`docker-compose.build.yml`)
reconstruit l'image à partir du dossier : l'interface ne peut pas y récupérer de nouvelles sources, utiliser `atoll update` après les avoir remplacées.

## Essayer sans rien installer

`bash install.sh --dry-run` affiche la configuration qui serait écrite.

## Non vérifié sur une vraie machine

Le script n'a été exécuté qu'en `--dry-run`, et le workflow n'a jamais tourné sur GitHub : le téléchargement de l'image et l'extraction de `/dist`, l'installation de Docker et de Tailscale, `tailscale serve` (syntaxe selon la version, HTTPS à activer dans la console),
la règle `tmpfiles.d`, la détection du GPU, le cookie `Secure` derrière `tailscale serve`, et `atoll update` / `uninstall`.
