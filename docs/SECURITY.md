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

## Terminal et Claude Code

- Attache seulement aux sessions tmux déjà existantes ; aucun shell libre. `READ_ONLY=1` : lecture seule.
- Écrire dans tmux = agir avec les droits de `APP_UID` sur l'hôte. Attache et détache sont journalisées ; la saisie ne l'est pas.
- Hook de permission : jeton `HOOK_TOKEN` (en-tête `x-hook-token`). Le script ne décide jamais « allow » ou « deny » en cas de doute.

## Surfaces encore ouvertes (à savoir)

- La connexion ne protège que les **Fichiers**. Actions Docker, terminal et centre d'apps restent accessibles à quiconque atteint l'app par Tailscale.
- Cookie `Secure` derrière `tailscale serve` : non vérifié.
- Les logos officiels restent la propriété de leurs projets (voir `LOGOS.md`).
