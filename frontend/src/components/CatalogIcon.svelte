<script>
  import Icon from './Icon.svelte'
  import { logo } from '../lib/logos.js'
  // Icône d'une app du catalogue : dessin SVG s'il existe, sinon pastille colorée.
  let { app, size = 36 } = $props()
  const url = $derived(logo('cat-' + app.id))
</script>

{#if url}
  <img class="ci" src={url} width={size} height={size} alt="" draggable="false">
{:else}
  <span class="ci fb" style:background={app.tint} style:width="{size}px" style:height="{size}px" style:border-radius="{Math.round(size * 0.225)}px">
    <Icon name={app.icon} size={Math.round(size * 0.55)} color="#fff" />
  </span>
{/if}

<style>
  .ci { flex: none; display: block; filter: drop-shadow(0 1px 1.5px rgba(0,0,0,.3)); }
  .fb { display: inline-flex; align-items: center; justify-content: center; }
</style>
