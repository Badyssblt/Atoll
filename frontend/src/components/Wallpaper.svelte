<script>
  import { prefs } from '../lib/prefs.svelte.js'
</script>

<!-- Fond d'écran : seul endroit où les dégradés libres sont autorisés. Dunes bleues sous un ciel clair, dessin original
     (dans l'esprit de macOS Tahoe, sans reprendre son image). Le haut reste sombre pour la barre de menus en texte blanc. -->
{#if prefs.custom}
  <img class="wp" src={prefs.customUrl} alt="" draggable="false">
{:else}
<svg class="wp" style:filter={prefs.wallpaperFilter} viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#0f3a7a"/><stop offset=".4" stop-color="#2f74c8"/><stop offset=".72" stop-color="#7fb8ec"/><stop offset="1" stop-color="#cfe6fa"/>
    </linearGradient>
    <radialGradient id="glow" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#e8f4ff" stop-opacity=".85"/><stop offset="1" stop-color="#e8f4ff" stop-opacity="0"/></radialGradient>
    <linearGradient id="d1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5aa0e6"/><stop offset="1" stop-color="#2d6fc0"/></linearGradient>
    <linearGradient id="d2" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a66b8"/><stop offset="1" stop-color="#174a92"/></linearGradient>
    <linearGradient id="d3" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16437f"/><stop offset="1" stop-color="#0b2a5a"/></linearGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  </defs>
  <rect width="1600" height="1000" fill="url(#sky)"/>
  <ellipse cx="980" cy="600" rx="520" ry="300" fill="url(#glow)"/>
  <path d="M0 610C220 540 420 560 640 620S1040 700 1260 600 1500 540 1600 560V1000H0z" fill="url(#d1)"/>
  <path d="M0 610C220 540 420 560 640 620S1040 700 1260 600 1500 540 1600 560" fill="none" stroke="url(#rim)" stroke-width="3"/>
  <path d="M0 740C260 670 500 690 760 760S1180 840 1400 740 1560 690 1600 700V1000H0z" fill="url(#d2)"/>
  <path d="M0 740C260 670 500 690 760 760S1180 840 1400 740 1560 690 1600 700" fill="none" stroke="url(#rim)" stroke-width="2.5" opacity=".7"/>
  <path d="M0 870C300 810 560 820 820 880S1300 950 1600 850V1000H0z" fill="url(#d3)"/>
  <path d="M0 870C300 810 560 820 820 880S1300 950 1600 850" fill="none" stroke="url(#rim)" stroke-width="2" opacity=".5"/>
</svg>
{/if}

<style>.wp { position: fixed; inset: 0; width: 100%; height: 100%; z-index: -1; } img.wp { object-fit: cover; }</style>
