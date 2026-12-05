# TODO — pour rapprocher Atoll d'un NAS comme Synology DSM

Complète la [feuille de route](ROADMAP.md) (phases 6 et 7 déjà prévues : revue Forgejo, centre de notifications).
Classé par valeur pour un homelab. `[x]` = fait, `[ ]` = à faire. Règles du projet inchangées (liste blanche, audit, confirmation du destructif,
tests avant commit) : voir [CLAUDE.md](CLAUDE.md).

## En cours / priorité 1

- [x] **Sauvegardes** : tâches planifiées (quotidien / hebdomadaire / manuel) vers un dossier de destination, historique, rétention,
      restauration sans écrasement. *(moteur intégré : archives .zip complètes ; pas d'incrémental pour l'instant)*
- [x] **Corbeille** : suppression récupérable depuis Fichiers, restauration, vidage, purge automatique après 30 jours.
- [x] **Liens de partage** : lien public (Tailscale) vers un fichier ou un dossier, mot de passe optionnel, expiration, limite de téléchargements, révocation.

Suite directe : rétention par ancienneté, sauvegarde vers un autre disque ou un serveur distant, notification
d'une sauvegarde échouée (recoupe les alertes ci-dessous), modification d'un lien existant (durée, mot de passe).

- [x] **Installation en une commande** + assistant de première connexion + Réglages (voir [docs/INSTALL.md](docs/INSTALL.md)).
- [x] Image publique sur ghcr.io + workflow de publication (à lancer : `git tag v1.0.0 && git push origin v1.0.0`, puis rendre le paquet public).
- [ ] Image d'installation autonome (autoinstall Ubuntu sur clé USB).

## Priorité 2 — sécurité et exploitation

- [ ] **Utilisateurs et droits** : plusieurs comptes, groupes, droits par dossier (lecture / écriture), journal d'audit par utilisateur.
      Aujourd'hui : un seul compte admin + session invitée.
- [x] **Alertes** (version minimale) : disque presque plein, conteneur arrêté ou en erreur, sauvegarde échouée → une notification ntfy
      (`NTFY_URL` dans `.env`, seuil `DISK_ALERT_PERCENT`). *(pas d'écran de réglage ; un conteneur arrêté exprès alerte aussi)*
- [ ] **Santé** : température haute, santé des disques (SMART), état RAID / ZFS si présent ; centre de notifications (recoupe la phase 7).
- [ ] **Planificateur de tâches** : cron avec interface, scripts avec journal, mise à jour des conteneurs avec retour en arrière.
- [ ] **Centre de journaux unifié** : audit, Docker, système et connexions au même endroit, avec filtres.

## Priorité 3 — confort

- [ ] **Tableau de bord d'accueil** : widgets (stockage, services, derniers événements, sessions Claude).
- [ ] **Réglages réseau** : statut Tailscale, ports ouverts, reverse proxy HTTPS (Caddy), DNS local.
- [x] **Mises à jour et système** : version d'Atoll, mises à jour de l'OS, redémarrer / éteindre le serveur, thème clair / sombre.
- [ ] **Lecteur multimédia** intégré (musique, vidéo, photos du dossier partagé).

## Idées pour l'explorateur de fichiers

- [ ] Aperçu rapide flottant (barre d'espace), colonnes / galerie, étiquettes de couleur, favoris.
- [ ] Sauvegardes incrémentielles (déduplication) ; chiffrement des archives.
- [ ] Quotas par utilisateur, recherche par contenu, historique des versions d'un fichier.

## Vision : un bureau multifonction selon l'usage du homelab

Le socle est commun ; Atoll s'adapte à ce que l'on veut faire (stockage, média, domotique, jeux, développement, réseau).

**Socle commun**
- [x] Services Docker, Moniteur, Terminal, Fichiers, Corbeille, Sauvegardes, liens de partage, Centre d'apps, alertes ntfy, Claude Code, services de l'hôte (Unity…).
- [ ] **Profils d'usage** : à la première connexion on coche ce que l'on veut faire ; Atoll installe les apps conseillées, épingle les bonnes apps dans le Dock et propose les widgets.
- [x] **Mises à jour du système (apt) et redémarrage depuis l'interface** (Réglages › Mises à jour du système).
- [x] Gestionnaire de processus (voir, tuer) ; planificateur de tâches (cron avec journal).
- [x] Centre de journaux unifié ; centre de notifications.
- [ ] Utilisateurs et droits par dossier (fait : 2FA, sessions actives).
- [x] Mode silencieux (turbo / fréquence du processeur) et courbe de température.
- [ ] Unity qui s'arrête après inactivité.

**Stockage / NAS**
- [x] Partages réseau SMB, sauvegardes zip, corbeille.
- [ ] État des disques détaillé (SMART lisible, espace par dossier), montage des disques USB.
- [ ] RAID / ZFS : état et snapshots ; sauvegarde incrémentale, vers un serveur distant ou le cloud (rclone).
- [ ] Synchronisation type Drive (Syncthing), accès WebDAV.
- [ ] Recherche dans les fichiers, galerie photos, visionneuse de documents.

**Réseau et accès**
- [x] Tailscale, routes Traefik.
- [ ] Panneau DNS / AdGuard, pare-feu (ufw), Wake-on-LAN, test de débit.
- [ ] Appareils et ACL Tailscale, certificats et domaines, DDNS.

**Média**
- [ ] Pack Jellyfin + Sonarr / Radarr + qBittorrent avec un tableau de bord commun (téléchargements, bibliothèque).
- [ ] Transcodage GPU (après correction du pilote Nvidia).

**Domotique et caméras**
- [ ] Widgets Home Assistant (états, scènes), MQTT, caméras (Frigate), consommation d'énergie, onduleur (NUT).

**Jeux**
- [x] Unity dans une fenêtre.
- [ ] Serveur de jeu (Minecraft…) : démarrer / arrêter, console, joueurs, whitelist, sauvegarde du monde, mods.

**Développement**
- [x] Terminal, Claude, Unity.
- [ ] App Forgejo : dépôts, tickets, builds ; déploiements en un clic, variables d'environnement et secrets, mise à jour des conteneurs avec retour en arrière.

**Sécurité**
- [ ] Coffre de mots de passe (Vaultwarden en un clic), fail2ban, audit par utilisateur.

## Non vérifié sur un vrai serveur

Tout ce qui précède est testé avec de fausses données (voir ROADMAP.md, « points non vérifiés »). À valider sur l'Ubuntu Server :
sauvegardes de gros volumes, corbeille entre disques différents, liens de partage derrière `tailscale serve`.
