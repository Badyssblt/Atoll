# Icônes

- `logo-<id>.svg` : logos officiels des apps du catalogue, récupérés le 2026-12-03 depuis le dépôt
  [homarr-labs/dashboard-icons](https://github.com/homarr-labs/dashboard-icons) (via jsDelivr). Chaque logo reste la
  propriété de son projet et sert ici uniquement à reconnaître l'app. Les fichiers ont été relus : aucun script, aucune
  image externe ; seul un bloc de métadonnées Adobe Illustrator (`foreignObject`) a été retiré de `logo-gotify.svg`.
- Ajoutés le 2026-12-04, même source : `logo-{metube,adguard-home,vikunja,trilium,drawio,komga,homebox,traefik}.svg` et, faute de SVG dans ce dépôt, `logo-convertx.png` et `logo-wallos.png` (PNG 512 px). Relus : aucun script ni image externe ; `drawio`, `komga` et `vikunja` contiennent seulement un bloc `<style>` de couleurs/polices.
- `cat-<id>.svg` : dessins maison, utilisés quand aucun logo officiel n'a été trouvé (Dashy, PairDrop, Gokapi, DNS du tailnet : dnsmasq n'a pas de logo).
- Les autres fichiers (`services`, `moniteur`, `fichiers`, `terminal`, `claude`, `store`, `logs`, `apercu`) sont les icônes des apps du bureau, dessinées pour ce projet.

Pour changer un logo : déposer `logo-<id>.svg` (l'identifiant est celui de `catalog.json`).
