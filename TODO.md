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
- [ ] **Mises à jour et système** : version d'Atoll, mises à jour de l'OS, redémarrer / éteindre le serveur, thème clair / sombre.
- [ ] **Lecteur multimédia** intégré (musique, vidéo, photos du dossier partagé).

## Idées pour l'explorateur de fichiers

- [ ] Aperçu rapide flottant (barre d'espace), colonnes / galerie, étiquettes de couleur, favoris.
- [ ] Sauvegardes incrémentielles (déduplication) ; chiffrement des archives.
- [ ] Quotas par utilisateur, recherche par contenu, historique des versions d'un fichier.

## Non vérifié sur un vrai serveur

Tout ce qui précède est testé avec de fausses données (voir ROADMAP.md, « points non vérifiés »). À valider sur l'Ubuntu Server :
sauvegardes de gros volumes, corbeille entre disques différents, liens de partage derrière `tailscale serve`.
