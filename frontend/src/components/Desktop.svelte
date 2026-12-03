<script>
  import AppIcon from './AppIcon.svelte'
  import { APPS, LAUNCHABLE } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  let selected = $state(null)
</script>

<!-- Icônes du bureau : un clic ouvre (comportement par défaut de Plasma). -->
<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div class="desk" onclick={(e) => e.target === e.currentTarget && (selected = null)}>
  <ul class="icons" aria-label="Bureau">
    {#each LAUNCHABLE as k (k)}
      <li>
        <button class:sel={selected === k} onclick={() => { selected = k; wm.activate(k, false) }} onfocus={() => (selected = k)}>
          <AppIcon app={k} size={44} />
          <span>{APPS[k].short ?? APPS[k].title}</span>
        </button>
      </li>
    {/each}
  </ul>
</div>

<style>
  .desk { position: fixed; inset: 0 0 60px 0; }
  .icons { list-style: none; margin: 0; padding: 12px 8px; display: grid; grid-auto-flow: column; grid-template-rows: repeat(auto-fill, 92px);
           grid-auto-columns: 92px; height: 100%; gap: 4px; width: max-content; }
  button { width: 88px; height: 88px; display: flex; flex-direction: column; align-items: center; justify-content: flex-start; gap: 6px;
           padding: 8px 4px 4px; border: 1px solid transparent; border-radius: 4px; background: transparent; cursor: default; }
  button:hover { background: rgba(255,255,255,.2); border-color: rgba(255,255,255,.3); }
  button.sel { background: rgba(47,125,225,.35); border-color: rgba(47,125,225,.75); }
  span { color: #fff; font-size: 12.5px; text-align: center; line-height: 1.2; text-shadow: 0 0 3px rgba(0,0,0,.85), 0 1px 2px rgba(0,0,0,.9); }
</style>
