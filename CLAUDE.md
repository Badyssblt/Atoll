# CLAUDE.md — Atoll

Interface web en français pour piloter un homelab (Ubuntu Server, Docker, Tailscale, ~50 services, Minecraft,
Forgejo, Claude Code). Utilisable sur PC (bureau façon macOS) et sur téléphone (accueil façon iOS).
Joignable uniquement par Tailscale.

**Lis ce fichier en premier, puis le doc qui correspond à ta tâche :**

| Besoin | Fichier |
|---|---|
| Où est quoi, API, SSE, fenêtres, catalogue | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Règles de sécurité, ce qui est protégé ou non | [docs/SECURITY.md](docs/SECURITY.md) |
| Lancer, tester, ajouter une app/un logo, pièges Windows | [docs/DEV.md](docs/DEV.md) |
| Installer sur un serveur, commande `atoll`, assistant de première connexion | [docs/INSTALL.md](docs/INSTALL.md) |
| Historique des changements (un commit = une entrée) | [docs/CHANGELOG.md](docs/CHANGELOG.md) |
| Phases prévues, points non vérifiés | [ROADMAP.md](ROADMAP.md) |
| Origine et licence des logos | [frontend/src/assets/icons/LOGOS.md](frontend/src/assets/icons/LOGOS.md) |

## Règles imposées (ne pas rediscuter)

- **Stack** : FastAPI + SSE + SQLite ; Svelte 5 + CSS maison (aucun framework d'UI) ; JS au démarrage **< 300 Ko**
  (`npm --prefix frontend run build` le vérifie) ; Docker uniquement via docker-socket-proxy ; un conteneur **< 200 Mo** de RAM.
- **Actions** : liste blanche (méthode + chemin) dans `docker_client.py`. Toute action est écrite dans le journal d'audit.
  Confirmation obligatoire pour tout ce qui est destructif (`confirm: true` côté API, boîte de dialogue côté UI).
- **Progression** : lecture seule d'abord, actions ensuite, phase par phase (ROADMAP.md).
- **Git** : tests verts avant chaque commit.
  Pied de commit : `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- **Design** : façon macOS Tahoe (« Liquid Glass »), accent `#2f7de1`, police Inter. Le verre (variables `--glass-*` d'`app.css`)
  est réservé aux couches qui flottent sur le contenu : barre de menus, Dock, menus, barres latérales, commandes de barre d'outils,
  panneaux, dialogues, notifications ; toujours avec un fond de secours opaque. Le contenu reste opaque. Contrôles en capsule,
  rayons concentriques (`--radius`, `--radius-panel`, `--radius-card`…). Dégradés : fond d'écran seulement (la barre de menus est une bande en verre flouté). Thème clair et sombre : toujours des variables (`--view`, `--soft`, `--text`…), jamais de `#fff` en dur pour un fond.
- **Langue** : textes d'interface, messages d'erreur, commentaires et docs en français.
- **Textes d'interface** : courts, utiles, sans ton d'assistant. Pas de phrase qui répète ce qu'on voit déjà (« Accès activé. »), qui rassure
  pour rien (« n'est jamais affiché », « inscrite au journal d'audit », « rien n'est écrasé »), qui explique l'évidence ou fait un mode d'emploi
  sous une liste vide. Un libellé suffit ; un sous-titre seulement s'il change ce que l'utilisateur fait. On garde ce qui dit quoi faire
  (prérequis manquant, service à installer, commande à lancer) et les avertissements de perte de données. Même règle pour les toasts et les notes du catalogue.

## Commandes utiles (depuis la racine du dépôt)

```powershell
.venv/Scripts/python -m pytest -q backend        # 358 passés, 3 ignorés (liens symboliques sous Windows), 1 échec connu : test_monitor::test_system_endpoint (route /api/system masquée)
npm --prefix frontend test                       # 90 tests (Vitest)
npm --prefix frontend run build                  # build + contrôle du poids (≈ 275 Ko au démarrage)
```

Serveurs de développement (faux Docker + faux hôte, connexion `admin` / `dev`) : voir [docs/DEV.md](docs/DEV.md).

## Carte rapide

- `backend/app/` : un module par domaine (`services`, `monitor`, `files`, `trash`, `shares`, `backup`, `terminal`, `claude`, `permissions`, `store`, `auth`, `prefs`, `live`, `audit`).
  `main.py::create_app(...)` assemble tout. `catalog.json` = catalogue du centre d'apps.
- `backend/tests/` : un `test_*.py` par module, avec de faux Docker (respx) ; `conftest.py` fournit les fixtures.
- `frontend/src/apps/*.svelte` : une app de bureau par fichier. `components/` : chrome (barre de menus, Dock, fenêtres…).
  `lib/` : état partagé (`*.svelte.js`), logique pure testée (`wm.js`, `files.js`, `format.js`…), flux SSE (`live.js`).
- `hook/` : hook `PermissionRequest` de Claude Code. `install.sh`, `scripts/` (commande `atoll`, entrypoint), `.github/workflows/` : installation et publication de l'image. `dev/` : faux Docker, faux hôte, lanceur local.

## Où modifier quoi

- **Nouvelle app du centre d'apps** : ajouter l'entrée dans `backend/app/catalog.json` (validée au chargement),
  puis un logo (voir DEV.md). Lancer `test_store.py`.
- **Nouvelle app de bureau** : composant dans `frontend/src/apps/`, entrée dans `lib/wm.js` (`APPS`, `LAUNCHABLE`),
  cas dans `App.svelte` (snippet `body`), icône dans `assets/icons/`. **Icône obligatoire** : chaque app du bureau a SON icône dans `frontend/src/assets/icons/<id>.svg` (même identifiant que dans `APPS`), jamais la tuile générique. Logo officiel de l'app s'il existe (dashboard-icons via jsDelivr, vérifié : aucun script, aucune image externe), posé en blanc sur une tuile ; sinon dessin maison dans le style macOS Tahoe (voir `accueil.svg`, `partages.svg`). Le noter dans `LOGOS.md`.
- **Nouvelle action Docker** : ajouter la règle dans la liste blanche de `docker_client.py` **et** un test ; passer par l'audit.
- **Nouveau flux temps réel** : l'ajouter dans `live.py::merged()` et s'abonner via `lib/live.js` (`subscribe`). Ne pas ouvrir
  un `EventSource` de plus : le navigateur plafonne à 6 connexions par hôte (HTTP/1.1) et l'app gèle avec 2 onglets.
- **Droits des fichiers** : `files.py` (portée invité / admin, refus, protections). Toute nouvelle règle = un test dans `test_files.py` ou `test_auth_files.py`.

## Pièges à connaître

- Hôte de développement = Windows : les heredocs Python de l'outil Bash transforment `\n` en vrais retours à la ligne.
  Pour tout fichier contenant des séquences d'échappement, utiliser les outils Write/Edit.
- Écrire les fichiers en UTF-8 avec `newline='\n'`. Git avertit LF→CRLF : sans importance.
- Bash : préfixer `MSYS_NO_PATHCONV=1` quand une variable contient un chemin `/srv/...`.
- Navigateur intégré : garder **un seul** onglet sur `localhost:8000` et recharger en dur après un build (cache périmé).
  Les captures peuvent être rognées : vérifier aussi par le DOM.
- `test_terminal::test_too_many_clients` est parfois instable quand les serveurs de dev tournent : arrêter les serveurs et relancer.

## Quand tu modifies le projet

1. Écris ou adapte les tests ; lance backend + frontend + build.
2. Mets à jour [docs/CHANGELOG.md](docs/CHANGELOG.md) (une entrée par commit) et, si l'architecture, la sécurité
   ou les commandes changent, le doc concerné. Les points non testés sur le vrai serveur vont dans la section « non vérifiés » de ROADMAP.md.
3. Commit, message en français, pied de commit ci-dessus.

## Ce qui n'est pas vérifié sur un vrai serveur

Docker réel et proxy, tmux, GPU, comportement réel du hook Claude, cycle de modes par Maj+Tab, noms/tags d'images des
25 apps ajoutées au catalogue, disque Linux réel, liens symboliques réels, cookie `Secure` derrière `tailscale serve`.
Détail dans ROADMAP.md.

## Nom du projet

Le projet s'appelle **Atoll** (ancien nom : homelab-ui). Identifiants techniques volontairement conservés pour ne pas casser un
déploiement existant : étiquette Docker `homelab-ui.store`, volume `homelab-ui-data`, cookie `hl_session`, clés `localStorage`
`homelab.*`, fichier `hook/homelab_permission_hook.py`. Le service Docker compose s'appelle `atoll` (`config.protected` accepte les deux noms).
