# Icônes

- `logo-<id>.svg` : logos officiels des apps du catalogue, récupérés le 2026-12-03 depuis le dépôt
  [homarr-labs/dashboard-icons](https://github.com/homarr-labs/dashboard-icons) (via jsDelivr). Chaque logo reste la
  propriété de son projet et sert ici uniquement à reconnaître l'app. Les fichiers ont été relus : aucun script, aucune
  image externe ; seul un bloc de métadonnées Adobe Illustrator (`foreignObject`) a été retiré de `logo-gotify.svg`.
- Ajoutés le 2026-12-04, même source : `logo-{metube,adguard-home,vikunja,trilium,drawio,komga,homebox,traefik}.svg` et, faute de SVG dans ce dépôt, `logo-convertx.png` et `logo-wallos.png` (PNG 512 px). Relus : aucun script ni image externe ; `drawio`, `komga` et `vikunja` contiennent seulement un bloc `<style>` de couleurs/polices.
- `cat-<id>.svg` : dessins maison, utilisés quand aucun logo officiel n'a été trouvé (Dashy, PairDrop, Gokapi, DNS du tailnet : dnsmasq n'a pas de logo).
- `unity.svg` : logo officiel d'Unity récupéré le 2026-12-05 depuis dashboard-icons (jsDelivr, `svg/unity.svg`), relu (un seul tracé, aucun script ni image externe), repeint en blanc sur une tuile sombre.
- Les autres fichiers (`accueil`, `services`, `moniteur`, `fichiers`, `sauvegardes`, `terminal`, `claude`, `partages`, `stockage`, `journaux`, `store`, `reglages`, `logs`, `apercu`) sont les icônes des apps du bureau, dessinées pour ce projet. **Règle : toute nouvelle app du bureau reçoit son icône ici (logo officiel si possible), jamais la tuile générique.**

- `logo-immich`, `logo-paperless-ngx`, `logo-grafana`, `logo-gitea`, `logo-n8n`, `logo-bazarr`, `logo-wikijs`, `logo-mosquitto` : logos officiels récupérés le 2026-12-06 depuis dashboard-icons (jsDelivr, `svg/<nom>.svg`), relus (aucun script, aucune image externe).

- Logo d'Atoll (A à barre en vague), dessiné pour ce projet le 2026-12-06 : `frontend/public/favicon.svg` (transparent, bleu `#0E5E7A`, turquoise `#2BB3A8` en thème sombre), `icon.svg` (tuile, source des PNG) et le glyphe de la barre de menus (`MenuBar.svelte`). Les PNG (`icon-192`, `icon-512`, `apple-touch-icon` 180 px, tuile pleine car iOS arrondit lui-même) se régénèrent avec Edge sans interface : `msedge --headless --window-size=512,512 --force-device-scale-factor=<taille/512> --screenshot=<png> <svg>` (Edge impose une fenêtre d'au moins ~500 px).

Pour changer un logo : déposer `logo-<id>.svg` (l'identifiant est celui de `catalog.json`).
