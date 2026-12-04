<script>
  import AppIcon from './AppIcon.svelte'
  import { APPS } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'

  const BASE = 52, MAX = 1.55, REACH = 120
  let dock = $state()
  let menu = $state(null) // { id, app, x }
  let dragged = $state(null)
  let tip = $state(null)

  const pinned = $derived(wm.pinned.map((k) => ({ id: k, app: k, pinned: true })))
  // Fenêtres ouvertes hors Dock fixe, puis fenêtres réduites à droite du séparateur (comme macOS).
  const extra = $derived(wm.windows.filter((w) => !wm.pinned.includes(w.id) && !w.min).map((w) => ({ id: w.id, app: w.app })))
  const parked = $derived(wm.windows.filter((w) => w.min && !(wm.pinned.includes(w.id) && false)).map((w) => ({ id: w.id, app: w.app })))
  const asks = $derived(permissions.pending.length)
  const titleOf = (t) => wm.get(t.id)?.props?.title ?? APPS[t.app].title

  // Effet de loupe : chaque icône grossit selon sa distance horizontale au pointeur.
  function magnify(e) {
    if (e.pointerType === 'touch') return
    for (const el of dock.querySelectorAll('[data-i]')) {
      const r = el.getBoundingClientRect()
      const d = Math.abs(e.clientX - (r.left + r.width / 2))
      const s = 1 + (MAX - 1) * Math.max(0, 1 - d / REACH) ** 1.6
      el.style.setProperty('--s', s.toFixed(3))
    }
  }
  const rest = () => dock.querySelectorAll('[data-i]').forEach((el) => el.style.setProperty('--s', 1))

  function click(t) {
    menu = null
    if (APPS[t.app].hidden) wm.focus(t.id)
    else wm.activate(t.app)
  }
  function ctx(e, t) {
    e.preventDefault()
    const r = e.currentTarget.getBoundingClientRect()
    menu = { ...t, x: r.left + r.width / 2 }
  }
  const drop = (e, t) => {
    e.preventDefault()
    if (dragged && t.pinned && dragged !== t.app) wm.movePin(dragged, wm.pinned.indexOf(t.app))
    dragged = null
  }
</script>

<nav class="dock" bind:this={dock} aria-label="Dock" onpointermove={magnify} onpointerleave={rest}>
  <div class="shelf" role="toolbar" aria-label="Applications">
    <button class="it" data-i style:--s="1" onclick={() => { menu = null; shell.spotlight = false; shell.launchpad = !shell.launchpad }}
            aria-label="Launchpad" onpointerenter={() => (tip = 'Launchpad')} onpointerleave={() => (tip = null)}>
      <span class="lp" aria-hidden="true">
        {#each Array(9) as _, i}<i></i>{/each}
      </span>
      {#if tip === 'Launchpad'}<span class="tip">Launchpad</span>{/if}
    </button>
    <span class="sep"></span>

    {#each [...pinned, ...extra] as t (t.id)}
      {@const w = wm.get(t.id)}
      <button class="it" data-win={t.id} class:drop={dragged && t.pinned && dragged !== t.app} data-i style:--s="1"
              draggable={t.pinned} ondragstart={() => (dragged = t.pinned ? t.app : null)} ondragover={(e) => t.pinned && e.preventDefault()}
              ondrop={(e) => drop(e, t)} ondragend={() => (dragged = null)}
              onclick={() => click(t)} oncontextmenu={(e) => ctx(e, t)} onauxclick={(e) => e.button === 1 && w && wm.close(t.id)}
              onpointerenter={() => (tip = t.id)} onpointerleave={() => (tip = null)}
              aria-label="{titleOf(t)}{w ? (w.min ? ', dans le Dock' : ', ouverte') : ''}" aria-haspopup="menu">
        <AppIcon app={t.app} size={BASE} />
        {#if w && !w.min}<span class="run"></span>{/if}
        {#if t.app === 'claude' && asks}<b class="badge">{asks}</b>{/if}
        {#if tip === t.id}<span class="tip">{titleOf(t)}</span>{/if}
      </button>
    {/each}

    {#if parked.length}
      <span class="sep"></span>
      {#each parked as t (t.id)}
        <button class="it mini" data-win={t.id} data-i style:--s="1" onclick={() => click(t)} oncontextmenu={(e) => ctx(e, t)}
                onpointerenter={() => (tip = 'p' + t.id)} onpointerleave={() => (tip = null)} aria-label="{titleOf(t)}, dans le Dock">
          <AppIcon app={t.app} size={BASE - 6} />
          {#if tip === 'p' + t.id}<span class="tip">{titleOf(t)}</span>{/if}
        </button>
      {/each}
    {/if}
  </div>
</nav>

{#if menu}
  {@const w = wm.get(menu.id)}
  {@const pin = wm.pinned.includes(menu.id)}
  <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
  <div class="catch" onclick={() => (menu = null)} oncontextmenu={(e) => { e.preventDefault(); menu = null }}></div>
  <div class="cmenu" style:left="{Math.min(Math.max(menu.x - 100, 8), wm.vw - 208)}px" role="menu" aria-label={APPS[menu.app].title}>
    <p>{w?.props?.title ?? APPS[menu.app].title}</p>
    {#if !w}
      <button role="menuitem" onclick={() => { wm.open(menu.app); menu = null }}>Ouvrir</button>
    {:else}
      <button role="menuitem" onclick={() => { wm.focus(menu.id); menu = null }}>Afficher</button>
      <button role="menuitem" disabled={w.min} onclick={() => { wm.minimize(menu.id); menu = null }}>Placer dans le Dock</button>
      <button role="menuitem" onclick={() => { wm.toggleMax(menu.id); menu = null }}>{w.max ? 'Restaurer la taille' : 'Agrandir'}</button>
    {/if}
    {#if !APPS[menu.app].hidden}
      <hr>
      <button role="menuitem" onclick={() => { wm.togglePin(menu.app); menu = null }}>{pin ? 'Retirer du Dock' : 'Garder dans le Dock'}</button>
    {/if}
    {#if w}
      <hr>
      <button role="menuitem" onclick={() => { wm.close(menu.id); menu = null }}>Quitter</button>
    {/if}
  </div>
{/if}

<style>
  .dock { position: fixed; z-index: 800; left: 0; right: 0; bottom: 6px; display: flex; justify-content: center; pointer-events: none; }
  /* Tahoe : étagère en verre très clair, reflet sur le bord supérieur, grands coins arrondis. */
  .shelf { pointer-events: auto; display: flex; align-items: flex-end; gap: 6px; max-width: calc(100vw - 16px); padding: 7px 9px;
           background: rgba(236,238,244,.8); border-radius: 28px;
           box-shadow: inset 0 1px 1px rgba(255,255,255,.75), inset 0 -1px 1px rgba(255,255,255,.2), inset 0 0 0 .5px rgba(255,255,255,.5),
                       0 0 0 .5px rgba(0,0,0,.14), 0 14px 40px rgba(0,0,0,.25); }
  @supports (backdrop-filter: blur(1px)) { .shelf { background: rgba(255,255,255,.22); backdrop-filter: blur(18px) saturate(2) brightness(1.08); } }
  .it { position: relative; flex: none; width: 52px; height: 52px; padding: 0; border: 0; background: transparent; cursor: default;
        transform: scale(var(--s)); transform-origin: 50% 100%; transition: transform .09s ease-out; }
  .it.mini { width: 46px; height: 46px; }
  .it.drop { box-shadow: -3px 0 0 var(--accent); }
  .it:active :global(.ai) { filter: brightness(.8); }
  .it:focus-visible { outline-offset: 2px; }
  .sep { align-self: stretch; width: 1px; margin: 6px 4px; background: rgba(255,255,255,.45); box-shadow: 1px 0 0 rgba(0,0,0,.08); }
  .run { position: absolute; left: 50%; bottom: -6px; width: 4px; height: 4px; margin-left: -2px; border-radius: 50%; background: rgba(255,255,255,.95);
         box-shadow: 0 0 2px rgba(0,0,0,.4); }
  .badge { position: absolute; top: -4px; right: -4px; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: #ff3b30; color: #fff;
           font-size: 11px; line-height: 18px; text-align: center; box-shadow: 0 0 0 1.5px rgba(255,255,255,.8); }
  .tip { position: absolute; left: 50%; bottom: calc(100% + 12px); transform: translateX(-50%) scale(calc(1 / var(--s))); transform-origin: 50% 100%;
         padding: 4px 12px; border-radius: 999px; background: rgba(246,246,248,.95); color: var(--text); font-size: 12.5px; white-space: nowrap; pointer-events: none;
         box-shadow: var(--glass-rim), 0 4px 14px rgba(0,0,0,.18); }
  @supports (backdrop-filter: blur(1px)) { .tip { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .lp { width: 52px; height: 52px; border-radius: 23%; display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; padding: 9px;
        background: rgba(255,255,255,.85); box-shadow: 0 2px 5px rgba(0,0,0,.22), inset 0 1px 0 #fff, inset 0 0 0 .5px rgba(0,0,0,.1); }
  .lp i { border-radius: 3px; background: #8e8e93; }
  .lp i:nth-child(3n+1) { background: #2f7de1; } .lp i:nth-child(4) { background: #28c840; } .lp i:nth-child(8) { background: #ff9f0a; } .lp i:nth-child(2) { background: #ff5f57; }

  .catch { position: fixed; inset: 0; z-index: 880; }
  .cmenu { position: fixed; z-index: 890; bottom: 96px; width: 210px; padding: 6px; display: flex; flex-direction: column;
           background: var(--glass-solid); border-radius: var(--radius-pop); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .cmenu { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .cmenu p { margin: 0; padding: 3px 10px 4px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cmenu button { height: 24px; padding: 0 10px; border: 0; border-radius: var(--radius-item); background: transparent; text-align: left; cursor: default; }
  .cmenu button:hover:not(:disabled), .cmenu button:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .cmenu button:disabled { color: #b0b0b5; }
  hr { border: 0; border-top: .5px solid rgba(0,0,0,.12); margin: 5px 10px; }
  @media (prefers-reduced-motion: reduce) { .it { transition: none; } }
</style>
