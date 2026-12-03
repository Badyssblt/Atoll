# Installation

## En une commande

```bash
cd atoll && sudo bash install.sh
```

Le script se lance **depuis le dossier d'Atoll** (celui qui contient `Dockerfile` et `docker-compose.yml`) : il construit Atoll sur place.
Il ne clone rien, ne télécharge pas Atoll et ne copie pas les fichiers ailleurs.
Prérequis : Ubuntu Server ou Debian avec accès à Internet, et un compte [Tailscale](https://tailscale.com). Lancer le script avec
`sudo` **depuis ton compte habituel** : c'est l'utilisateur dont Atoll montre les sessions tmux et Claude Code (`--user NOM` pour en choisir un autre).

## Ce que fait `install.sh`

1. Installe Docker (`get.docker.com`) et Tailscale s'ils manquent ; `tailscale up` si la machine n'est pas encore sur ton réseau (un lien à ouvrir s'affiche).
2. Crée le dossier partagé (`/srv/partage`), `~/.claude` si absent, et une règle `tmpfiles.d` qui recrée `/tmp/tmux-UID` à chaque démarrage (sinon Docker le créerait en root).
3. Détecte le GPU Nvidia (`docker-compose.gpu.yml` ajouté seulement s'il est utilisable).
4. Essaie `tailscale serve` (HTTPS sur `https://<machine>.<tailnet>.ts.net`, Atoll n'écoute alors que sur `127.0.0.1`) ; sinon Atoll écoute en http sur l'IP Tailscale.
5. Écrit `.env` (dans le dossier d'Atoll) (droits 600) : secrets tirés au hasard, code d'installation, fuseau de la machine. **Relancer le script conserve ces valeurs.**
6. Installe la commande `atoll`, construit l'image (`docker compose up -d --build`), démarre, attend que l'app réponde, affiche l'adresse et le code.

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

## Commande `atoll`

| Commande | Effet |
|---|---|
| `atoll status` / `url` / `code` | état, adresse, code d'installation |
| `atoll logs [service]` | journaux en direct |
| `atoll start` / `stop` / `restart` | cycle de vie |
| `atoll update` | reconstruit et relance à partir des fichiers du dossier d'Atoll (remplace-les d'abord par la nouvelle version) |
| `atoll reconfigure --disk-write` / `--no-disk-write` / `--share DIR` / `--gpu` / `--no-gpu` | change la configuration de l'hôte et relance |
| `atoll uninstall [--purge]` | arrête ; `--purge` supprime aussi base, corbeille et historique (les fichiers d'Atoll et le dossier partagé ne sont jamais touchés) |

## Essayer sans rien installer

`sudo bash install.sh --dry-run` affiche la configuration qui serait écrite.

## Non vérifié sur une vraie machine

Le script n'a été exécuté qu'en `--dry-run` : l'installation de Docker et de Tailscale, `tailscale serve` (syntaxe selon la version, HTTPS à activer dans la console),
la règle `tmpfiles.d`, la détection du GPU, le cookie `Secure` derrière `tailscale serve`, et `atoll update` / `uninstall`.
