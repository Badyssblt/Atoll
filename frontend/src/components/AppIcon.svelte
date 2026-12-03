<script>
  import Icon from './Icon.svelte'
  import { APPS } from '../lib/wm.js'
  import { logo } from '../lib/logos.js'
  let { app, size = 32 } = $props()
  const a = $derived(APPS[app])
  const url = $derived(logo(app))
</script>

{#if url}
  <img class="ai" src={url} width={size} height={size} alt="" draggable="false">
{:else}
  <span class="ai fb" style:background={a.tint} style:width="{size}px" style:height="{size}px" style:border-radius="{Math.round(size * 0.225)}px">
    <Icon name={a.icon} size={Math.round(size * 0.55)} color="#fff" />
  </span>
{/if}

<style>
  .ai { flex: none; display: block; filter: drop-shadow(0 1px 1.5px rgba(0,0,0,.3)); }
  .fb { display: inline-flex; align-items: center; justify-content: center; }
</style>
