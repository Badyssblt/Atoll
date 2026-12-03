<script>
  import Icon from './Icon.svelte'
  import { APPS } from '../lib/wm.js'
  let { app, size = 32 } = $props()
  const a = $derived(APPS[app])
</script>

<span class="ai" style:background={a.tint} style:width="{size}px" style:height="{size}px" style:border-radius="{Math.round(size * 0.225)}px">
  <Icon name={a.icon} size={Math.round(size * 0.55)} color="#fff" />
</span>

<style>
  .ai { flex: none; display: inline-flex; align-items: center; justify-content: center;
        box-shadow: inset 0 0 0 .5px rgba(0,0,0,.18), inset 0 1px 0 rgba(255,255,255,.25); }
</style>
