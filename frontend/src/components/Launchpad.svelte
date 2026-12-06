<script>
  import AppIcon from './AppIcon.svelte'
  import Icon from './Icon.svelte'
  import CatalogIcon from './CatalogIcon.svelte'
  import { APPS, filterApps } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { appStore } from '../lib/apps.svelte.js'
  import { appUrl } from '../lib/apps.js'
  import { openApp, manageApp } from '../lib/apps.svelte.js'
  import { session } from '../lib/auth.svelte.js'

  let query = $state('')
  let input = $state()
  $effect(() => { input?.focus(); appStore.refresh() })
  const list = $derived(filterApps(query))
  const web = $derived(appStore.installed.filter((a) => appUrl(a) && (!query.trim() || a.name.toLowerCase().includes(query.trim().toLowerCase()))))
  const launch = (k) => { shell.launchpad = false; wm.activate(k) }
  // Clic droit : { x, y, k } pour une app du bureau, { x, y, a } pour une app installée
  let menu = $state(null)
  const ctx = (e, item) => { e.preventDefault(); menu = { x: Math.min(e.clientX, innerWidth - 220), y: Math.min(e.clientY, innerHeight - 160), ...item } }
  const pick = (fn) => { const m = menu; menu = null; shell.launchpad = false; fn(m) }
  function keys(e) {
    if (e.key === 'Escape' && menu) { e.stopPropagation(); menu = null; return }
    if (e.key === 'Escape') shell.launchpad = false
    else if (e.key === 'Enter' && list.length) launch(list[0])
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div class="lp" role="dialog" aria-label="Launchpad" tabindex="-1" onkeydown={keys}
     onclick={(e) => { if (menu) { menu = null; return } if (e.target === e.currentTarget || e.target.classList.contains('grid')) shell.launchpad = false }}
     oncontextmenu={(e) => { if (!e.target.closest('.grid button')) { e.preventDefault(); menu = null } }}>
  <label class="search">
    <Icon name="search" size={14} color="#fff" />
    <input bind:this={input} bind:value={query} placeholder="Rechercher" aria-label="Rechercher une application">
  </label>
  <ul class="grid">
    {#each list as k, i (k)}
      <li style:--i={Math.min(i, 24)}><button onclick={() => launch(k)} oncontextmenu={(e) => ctx(e, { k })}><AppIcon app={k} size={84} /><span>{APPS[k].short ?? APPS[k].title}</span></button></li>
    {/each}
    {#each web as a (a.id)}
      <li><button onclick={() => { shell.launchpad = false; openApp(a) }} oncontextmenu={(e) => ctx(e, { a })}>
        <CatalogIcon app={a} size={84} /><span>{a.name}</span></button></li>
    {/each}
  </ul>
  {#if !list.length && !web.length}<p class="none">Aucune application ne correspond à « {query} ».</p>{/if}
  {#if menu}
    <div class="cmenu" role="menu" style:left="{menu.x}px" style:top="{menu.y}px" aria-label={menu.a?.name ?? APPS[menu.k].title}>
      <p>{menu.a?.name ?? APPS[menu.k].title}</p>
      {#if menu.a}
        <button role="menuitem" onclick={() => pick((m) => openApp(m.a))}>Ouvrir</button>
        {#if session.admin}
          <button role="menuitem" onclick={() => pick((m) => manageApp(m.a.id))}>Gérer…</button>
          <hr>
          <button role="menuitem" onclick={() => pick((m) => manageApp(m.a.id, 'uninstall'))}>Désinstaller…</button>
        {/if}
      {:else}
        <button role="menuitem" onclick={() => pick((m) => wm.activate(m.k))}>Ouvrir</button>
        {#if !APPS[menu.k].hidden}
          <hr>
          <button role="menuitem" onclick={() => pick((m) => { shell.launchpad = true; wm.togglePin(m.k) })}>{wm.pinned.includes(menu.k) ? 'Retirer du Dock' : 'Garder dans le Dock'}</button>
        {/if}
      {/if}
    </div>
  {/if}
</div>

<style>
  /* Tahoe : vue « Apps » en plein écran, fond flouté, recherche en capsule de verre. */
  .lp { position: fixed; z-index: 950; inset: 0; display: flex; flex-direction: column; align-items: center; padding-top: 48px; overflow-y: auto;
        background: rgba(20,40,80,.6); color: #fff; animation: in .38s var(--ease-out); }
  @supports (backdrop-filter: blur(1px)) { .lp { background: rgba(12,32,70,.5); backdrop-filter: blur(48px) saturate(1.6); } }
  @keyframes in { from { opacity: 0; transform: scale(1.12); } }
  .grid li { animation: settle .5s var(--ease-out) backwards; animation-delay: calc(var(--i, 0) * 12ms + 40ms); }
  @keyframes settle { from { opacity: 0; transform: scale(1.18); } }
  @media (prefers-reduced-motion: reduce) { .lp, .grid li { animation: none; } }
  .search { display: flex; align-items: center; gap: 8px; width: 340px; max-width: calc(100vw - 32px); height: 36px; padding: 0 14px; border-radius: 999px;
            background: rgba(255,255,255,.16);
            box-shadow: inset 0 1px 1px rgba(255,255,255,.45), inset 0 0 0 .5px rgba(255,255,255,.35), 0 6px 20px rgba(0,0,0,.15); }
  .search:focus-within { background: rgba(255,255,255,.24); }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: #fff; font-size: 14px; }
  input::placeholder { color: rgba(255,255,255,.7); }
  .grid { list-style: none; margin: 56px 0 40px; padding: 0 5vw; display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
          gap: 40px 12px; width: min(1000px, 100%); align-content: start; flex: 1; }
  .grid button, .grid a { width: 100%; display: flex; flex-direction: column; align-items: center; gap: 10px; border: 0; background: transparent;
                          color: #fff; text-decoration: none; cursor: var(--cur-arrow); border-radius: 18px; padding: 8px 0; }
  .grid button:hover, .grid a:hover { background: rgba(255,255,255,.1); }
  .grid span:last-child { font-size: 13px; text-shadow: 0 1px 3px rgba(0,0,0,.5); text-align: center; }
  .none { color: rgba(255,255,255,.8); }
  .cmenu { position: fixed; z-index: 960; width: 210px; padding: 6px; display: flex; flex-direction: column; color: var(--text);
           background: var(--glass-solid); border-radius: var(--radius-pop); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .cmenu { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .cmenu p { margin: 0; padding: 3px 10px 4px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cmenu button { height: 24px; padding: 0 10px; border: 0; border-radius: var(--radius-item); background: transparent; color: inherit; text-align: left; cursor: var(--cur-arrow); }
  .cmenu button:hover, .cmenu button:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .cmenu hr { border: 0; border-top: .5px solid var(--frame); margin: 5px 10px; }
</style>
