// Icônes d'applications dessinées en SVG (src/assets/icons). Les petites sont intégrées au JS, les autres servies en fichiers.
const files = import.meta.glob('../assets/icons/*.{svg,png}', { eager: true, query: '?url', import: 'default' })
export const logo = (key) => files[`../assets/icons/${key}.svg`] ?? files[`../assets/icons/${key}.png`] ?? null
