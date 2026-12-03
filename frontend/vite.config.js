import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

export default defineConfig({
  plugins: [svelte()],
  build: { assetsInlineLimit: 0 }, // les icônes SVG restent des fichiers : chargées à l'affichage, pas comptées dans le JS
  server: { proxy: { '/api': 'http://localhost:8000' } },
  test: { environment: 'node' },
})
