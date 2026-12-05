# Développement

## Installation

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend install
```

(Sous Linux : `.venv/bin/python`.)

## Tests

```powershell
.venv/Scripts/python -m pytest -q backend     # 250 passés, 3 ignorés
npm --prefix frontend test                    # 62 tests
npm --prefix frontend run build               # affiche « JS au démarrage » (limite 300 Ko)
```

Les tests backend utilisent un faux Docker (respx) et `TestClient`. `test_terminal::test_too_many_clients` peut échouer
si les serveurs de dev tournent : les arrêter puis relancer.

## Lancer en local (sans Docker ni Linux)

Terminal 1 : faux proxy Docker.

```powershell
.venv/Scripts/python -m uvicorn dev.fake_docker:app --port 2375
```

Terminal 2 : l'app (après `npm --prefix frontend run build`). Sous Git Bash :

```bash
MSYS_NO_PATHCONV=1 PYTHONPATH=backend DOCKER_PROXY_URL=http://127.0.0.1:2375 STATIC_DIR=frontend/dist \
  STORE_DATA_ROOT=/srv/partage/apps STORE_BIND_IP=100.101.102.103 .venv/Scripts/python dev/run_dev.py
```

Ouvrir `http://localhost:8000`. Connexion admin : utilisateur `admin`, mot de passe `dev`.
`dev/run_dev.py` crée un faux partage (`dev/share/`), un faux disque (`dev/host/`), un faux tmux et un transcript Claude d'exemple.
`dev/fake_host.py` fait vivre un faux /proc et /sys pour le moniteur. Ces dossiers sont ignorés par git.

Arrêter un serveur : `netstat -ano | findstr :8000` puis `taskkill /PID <pid> /F`.

## Ajouter une app au centre d'apps

1. Entrée dans `backend/app/catalog.json` (voir le schéma dans ARCHITECTURE.md). Image Docker précise, ports par défaut, volumes.
2. Logo : télécharger le SVG officiel (dépôt homarr-labs/dashboard-icons via jsDelivr), le vérifier, l'enregistrer en
   `frontend/src/assets/icons/logo-<id>.svg` (ou `.png` si seul un PNG existe ; `lib/logos.js` prend les deux), le noter dans `LOGOS.md`. Sans logo : icône dessinée `cat-<id>.svg`, sinon tuile colorée.
3. `pytest backend/tests/test_store.py`, puis build du front.
4. Noter dans ROADMAP.md que l'image/tag n'est pas vérifiée sur un vrai serveur.

## Ajouter une app de bureau

Composant dans `frontend/src/apps/`, entrée dans `lib/wm.js` (`APPS`, `LAUNCHABLE`), cas dans le snippet `body` d'`App.svelte`,
icône dans `assets/icons/<id>.svg` (obligatoire, `AppIcon.svelte` la trouve par l'identifiant ; logo officiel s'il existe, sinon dessin dans le style macOS : tuile 128×128 `rx=27`, dégradé, reflet `sheen`, liseré, symbole blanc avec ombre douce ; à noter dans `LOGOS.md`). Ajouter un test de `wm.js` si le placement change.
Fenêtre façon Finder de Tahoe (barre latérale pleine hauteur, feux dedans, barre d'outils dans la ligne de titre) : `unified: true` dans `APPS`,
puis dans l'app une barre latérale avec `margin: 8px; padding-top: 48px` et une barre d'outils `data-drag` (zone pour déplacer la fenêtre) ;
regrouper les boutons voisins dans `<div class="tgroup">`. Exemple : `apps/Files.svelte`.

## Tester l'assistant de première connexion et l'installateur

Deuxième serveur sans mot de passe (l'assistant s'affiche ; code `ABCD-EFGH-JKLM`), sur le port 8001 avec sa propre base :
`DEV_PASSWORD= DEV_DB=dev/setup-test.db DEV_PORT=8001` devant la commande `run_dev.py` ci-dessus (supprimer `dev/setup-test.db` pour recommencer).
Installateur : `bash install.sh --dry-run --user $(id -un)` n'écrit rien (depuis les sources : mode « construction sur place »). Construire l'image : `docker build -t atoll:test .`. Valider le compose : `docker compose --env-file X -f docker-compose.yml -f docker-compose.gpu.yml config`.

## Pièges de l'environnement Windows

- Les heredocs Python de l'outil Bash transforment `\n` en vrais retours à la ligne : utiliser Write/Edit pour ces fichiers.
- Écrire avec `encoding='utf-8', newline='\n'`.
- `MSYS_NO_PATHCONV=1` devant toute commande dont un argument ou une variable est un chemin `/srv/...`.
- `/tmp` de Git Bash n'est pas vu par Python Windows : utiliser le dossier temporaire de la session.
- Tests de liens symboliques ignorés sous Windows.
- Navigateur intégré : un seul onglet sur `localhost:8000`, rechargement en dur après build ; captures parfois rognées.
