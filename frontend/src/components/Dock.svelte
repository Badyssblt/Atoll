<script>
  import AppIcon from './AppIcon.svelte'
  import { APPS } from '../lib/wm.js'
  import { wm } from '../lib/wm.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { manageApp } from '../lib/apps.svelte.js'
  import { flip } from 'svelte/animate'
  import { untrack } from 'svelte'
  import { permissions } from '../lib/permissions.svelte.js'

  import { prefs } from '../lib/prefs.svelte.js'
  const BASE = $derived(prefs.dock)
  const REACH = $derived(BASE * 2.3)               // portée de la loupe : environ deux icônes de chaque côté
  const MAX = $derived(prefs.magnify ? 1.75 : 1)   // comme macOS : la bosse est lisse et l'étagère s'élargit
  let resting = $state(true)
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

  // Effet de loupe façon macOS : bosse en cosinus (lisse, sans angle), les voisins s'écartent (la largeur suit l'échelle) et
  // les icônes grandissent vers le haut. Pendant le survol on suit le pointeur presque sans délai ; au départ tout revient en douceur.
  function magnify(e) {
    if (e.pointerType === 'touch' || MAX === 1) return
    resting = false
    for (const el of dock.querySelectorAll('[data-i]')) {
      const r = el.getBoundingClientRect()
      const d = Math.min(Math.abs(e.clientX - (r.left + r.width / 2)) / REACH, 1)
      el.style.setProperty('--s', (1 + (MAX - 1) * (0.5 + 0.5 * Math.cos(Math.PI * d))).toFixed(3))
    }
  }
  function rest() {
    resting = true
    dock.querySelectorAll('[data-i]').forEach((el) => el.style.setProperty('--s', 1))
  }

  // Rebond au lancement : une app dont la fenêtre vient de s'ouvrir saute deux fois dans le Dock, comme sur macOS.
  let known = new Set(untrack(() => wm.windows.map((w) => w.id)))
  let bouncing = $state({})
  $effect(() => {
    const ids = wm.windows.map((w) => w.id)
    for (const id of ids) {
      if (known.has(id)) continue
      const key = wm.get(id)?.app ?? id
      bouncing[key] = true
      setTimeout(() => delete bouncing[key], 1500)
    }
    known = new Set(ids)
  })
  // Une icône qui apparaît ou disparaît se déploie ou se referme au lieu de surgir.
  const grow = (node, { duration = 260 } = {}) => ({
    duration: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : duration,
    css: (t) => { const e = 1 - (1 - t) ** 3; return `width: calc(var(--b) * ${e}); opacity: ${Math.min(1, t * 1.5)}; transform: scale(${0.6 + 0.4 * e})` },
  })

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

<nav class="dock" class:resting bind:this={dock} aria-label="Dock" onpointermove={magnify} onpointerleave={rest}>
  <div class="shelf" role="toolbar" aria-label="Applications">
    <button class="it" data-i style:--s="1" onclick={() => { menu = null; shell.spotlight = false; shell.launchpad = !shell.launchpad }}
            aria-label="Launchpad" onpointerenter={() => (tip = 'Launchpad')} onpointerleave={() => (tip = null)}>
      <span class="ic"><span class="lp" aria-hidden="true">
        {#each Array(9) as _, i}<i></i>{/each}
      </span></span>
      {#if tip === 'Launchpad'}<span class="tip">Launchpad</span>{/if}
    </button>
    <span class="sep"></span>

    {#each [...pinned, ...extra] as t (t.id)}
      {@const w = wm.get(t.id)}
      <button class="it" class:bounce={bouncing[t.app]} animate:flip={{ duration: 260 }} in:grow out:grow data-win={t.id} class:drop={dragged && t.pinned && dragged !== t.app} data-i style:--s="1"
              draggable={t.pinned} ondragstart={() => (dragged = t.pinned ? t.app : null)} ondragover={(e) => t.pinned && e.preventDefault()}
              ondrop={(e) => drop(e, t)} ondragend={() => (dragged = null)}
              onclick={() => click(t)} oncontextmenu={(e) => ctx(e, t)} onauxclick={(e) => e.button === 1 && w && wm.close(t.id)}
              onpointerenter={() => (tip = t.id)} onpointerleave={() => (tip = null)}
              aria-label="{titleOf(t)}{w ? (w.min ? ', dans le Dock' : ', ouverte') : ''}" aria-haspopup="menu">
        <span class="ic"><AppIcon app={t.app} size={BASE} /></span>
        {#if w && !w.min}<span class="run" class:front={wm.focused?.id === t.id}></span>{/if}
        {#if t.app === 'claude' && asks}<b class="badge">{asks}</b>{/if}
        {#if tip === t.id}<span class="tip">{titleOf(t)}</span>{/if}
      </button>
    {/each}

    {#if parked.length}
      <span class="sep"></span>
      {#each parked as t (t.id)}
        <button class="it mini" animate:flip={{ duration: 260 }} in:grow out:grow data-win={t.id} data-i style:--s="1" onclick={() => click(t)} oncontextmenu={(e) => ctx(e, t)}
                onpointerenter={() => (tip = 'p' + t.id)} onpointerleave={() => (tip = null)} aria-label="{titleOf(t)}, dans le Dock">
          <span class="ic"><AppIcon app={t.app} size={BASE - 6} /></span>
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
    {#if menu.app === 'webapp'}
      <button role="menuitem" onclick={() => { manageApp(menu.id.replace(/^webapp:/, '')); menu = null }}>Gérer…</button>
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
  .dock { position: fixed; z-index: 800; left: 0; right: 0; bottom: 8px; display: flex; justify-content: center; pointer-events: none; }
  /* Étagère en verre (couche flottante), coins plus carrés que la capsule macOS : un socle, pas une bulle. */
  .shelf { pointer-events: auto; display: flex; align-items: flex-end; gap: 8px; max-width: calc(100vw - 16px); padding: 8px 10px 14px;
           background: rgba(236,238,244,.86); border-radius: 20px;
           box-shadow: inset 0 1px 1px rgba(255,255,255,.7), 0 0 0 .5px rgba(0,0,0,.16), 0 10px 28px -6px rgba(0,0,0,.32); }
  @supports (backdrop-filter: blur(1px)) { .shelf { background: rgba(255,255,255,.3); backdrop-filter: blur(20px) saturate(1.8); } }
  :global(:root[data-theme='dark']) .shelf { background: rgba(40,40,46,.88); box-shadow: inset 0 1px 1px rgba(255,255,255,.1), 0 0 0 .5px rgba(255,255,255,.14), 0 10px 28px -6px rgba(0,0,0,.6); }
  @supports (backdrop-filter: blur(1px)) { :global(:root[data-theme='dark']) .shelf { background: rgba(34,34,40,.55); } }
  /* La largeur de la case suit l'échelle (les voisins s'écartent) ; l'icône, elle, grandit depuis le bas dans sa case. */
  .it { --b: var(--dock-icon, 48px); position: relative; flex: none; width: calc(var(--b) * var(--s, 1)); height: var(--b); padding: 0; border: 0; background: transparent; cursor: var(--cur-arrow);
        transition: width .06s linear; }
  .it.mini { --b: calc(var(--dock-icon, 48px) - 6px); }
  .ic { position: absolute; left: 50%; bottom: 0; display: block; translate: -50% 0; transform: scale(var(--s, 1)); transform-origin: 50% 100%; transition: transform .06s linear; }
  .resting .it { transition: width .3s var(--ease-out); }
  .resting .ic { transition: transform .3s var(--ease-out); }
  /* Rebond : deux sauts, chaque montée ralentit (gravité) et chaque retombée accélère, avec un petit tassement à l'arrivée. */
  .it.bounce .ic { animation: hop 1.2s infinite; animation-iteration-count: 1; }
  @keyframes hop {
    0%, 100% { translate: -50% 0; animation-timing-function: cubic-bezier(.2, .7, .4, 1); }
    18% { translate: -50% calc(var(--b) * -0.75); animation-timing-function: cubic-bezier(.6, 0, .9, .4); }
    36% { translate: -50% 0; }
    46% { translate: -50% calc(var(--b) * -0.18); animation-timing-function: cubic-bezier(.6, 0, .9, .4); }
    54% { translate: -50% 0; }
    62% { translate: -50% calc(var(--b) * -0.5); animation-timing-function: cubic-bezier(.6, 0, .9, .4); }
    80% { translate: -50% 0; }
    88% { translate: -50% calc(var(--b) * -0.08); }
  }
  .it.drop { box-shadow: -3px 0 0 var(--accent); }
  .it:active :global(.ai) { filter: brightness(.78); }
  .it:focus-visible { outline-offset: 2px; }
  .sep { align-self: stretch; width: 1px; margin: 4px 2px 0; background: rgba(0,0,0,.16); }
  :global(:root[data-theme='dark']) .sep { background: rgba(255,255,255,.2); }
  /* App ouverte : petite barre sous l'icône ; l'app au premier plan a une barre plus longue, en accent. */
  .run { position: absolute; left: 50%; bottom: -9px; width: 8px; height: 3px; margin-left: -4px; border-radius: 2px; background: rgba(60,60,67,.55); transition: width .15s, margin-left .15s, background .15s; }
  .run.front { width: 18px; margin-left: -9px; background: var(--accent); }
  :global(:root[data-theme='dark']) .run { background: rgba(235,235,245,.5); }
  :global(:root[data-theme='dark']) .run.front { background: var(--accent); }
  .badge { position: absolute; top: -5px; right: -6px; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 6px; background: #e5484d; color: #fff;
           font-family: var(--display); font-size: 12px; font-weight: 800; line-height: 20px; text-align: center; box-shadow: 0 0 0 2px var(--win); }
  .tip { position: absolute; left: 50%; bottom: calc(var(--b) * var(--s, 1) + 14px); transform: translateX(-50%); transform-origin: 50% 100%; animation: tip-in .12s var(--ease-out);
         padding: 4px 11px; border-radius: 8px; background: rgba(246,246,248,.95); color: var(--text); font-size: 12.5px; font-weight: 600; white-space: nowrap; pointer-events: none;
         box-shadow: var(--glass-rim), 0 4px 14px rgba(0,0,0,.18); }
  @supports (backdrop-filter: blur(1px)) { .tip { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  /* Launchpad : grille monochrome, sans les points multicolores. */
  .lp { width: var(--dock-icon, 48px); height: var(--dock-icon, 48px); border-radius: 23%; display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; padding: 11px;
        background: var(--soft); box-shadow: 0 1px 3px rgba(0,0,0,.2), inset 0 0 0 .5px rgba(0,0,0,.12); }
  .lp i { border-radius: 50%; background: var(--text); opacity: .75; }
  .lp i:nth-child(5) { background: var(--accent); opacity: 1; }

  .catch { position: fixed; inset: 0; z-index: 880; }
  .cmenu { position: fixed; z-index: 890; bottom: 96px; width: 210px; padding: 6px; display: flex; flex-direction: column;
           background: var(--glass-solid); border-radius: var(--radius-pop); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .cmenu { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .cmenu p { margin: 0; padding: 3px 10px 4px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .cmenu button { height: 24px; padding: 0 10px; border: 0; border-radius: var(--radius-item); background: transparent; text-align: left; cursor: var(--cur-arrow); }
  .cmenu button:hover:not(:disabled), .cmenu button:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .cmenu button:disabled { color: #b0b0b5; }
  @keyframes tip-in { from { opacity: 0; transform: translateX(-50%) translateY(3px); } }
  hr { border: 0; border-top: .5px solid rgba(0,0,0,.12); margin: 5px 10px; }
  @media (prefers-reduced-motion: reduce) { .it, .ic, .run, .resting .it, .resting .ic { transition: none; } .it.bounce .ic { animation: none; } }
</style>
