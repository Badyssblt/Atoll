<script>
  import { wm } from '../lib/wm.svelte.js'
  import { APPS, TITLE_H, MENU_H, DOCK_H, snapZone, snapRect } from '../lib/wm.js'

  let { win, title = '', children } = $props()
  const app = $derived(APPS[win.app])
  const active = $derived(wm.focused?.id === win.id)
  const label = $derived(title || app.title)
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  let el = $state()

  // Ouverture / fermeture : léger zoom + fondu, comme macOS.
  const pop = (node, { duration = 200, from = 0.9 }) => ({
    duration: reduced ? 0 : duration,
    css: (t) => { const e = 1 - (1 - t) ** 3; return `transform: scale(${from + (1 - from) * e}); opacity: ${Math.min(1, t * 1.6)}` },
  })

  // Réduction : la fenêtre se replie vers son icône dans le Dock. On calcule le trajet quand elle est réduite
  // (l'onglet « dans le Dock » existe alors) ; les décalages utilisent les mesures de mise en page, insensibles au transform.
  $effect(() => {
    if (!win.min || !el) return
    const t = document.querySelector(`.dock [data-win="${CSS.escape(win.id)}"]`) ?? document.querySelector(`.dock [data-win="${CSS.escape(win.app)}"]`)
    const r = t?.getBoundingClientRect()
    const tx = r ? r.left + r.width / 2 : innerWidth / 2
    const ty = r ? r.top + r.height / 2 : innerHeight
    el.style.setProperty('--dx', `${tx - (el.offsetLeft + el.offsetWidth / 2)}px`)
    el.style.setProperty('--dy', `${ty - (el.offsetTop + el.offsetHeight / 2)}px`)
  })

  // Déplacement et redimensionnement à la souris ou au doigt (pointer events).
  let drag = null
  function start(e, mode) {
    if (e.button !== 0 || (mode === 'move' && e.target.closest('button'))) return
    wm.focus(win.id)
    if (win.max && mode === 'move') {
      // On « décroche » une fenêtre agrandie en gardant le curseur à la même place relative.
      const ratio = e.clientX / wm.vw
      win.max = false
      win.x = Math.round(e.clientX - win.w * ratio)
      win.y = MENU_H
    }
    if (win.snap) { if (mode === 'move') wm.unsnap(win, e.clientX); else win.snap = null }
    drag = { mode, sx: e.clientX, sy: e.clientY, x: win.x, y: win.y, w: win.w, h: win.h }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  function move(e) {
    if (!drag) return
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy
    if (drag.mode === 'move') {
      wm.setRect(win.id, { x: drag.x + dx, y: drag.y + dy })
      wm.preview = snapRect(snapZone(e.clientX, e.clientY, wm.vw, wm.vh), wm.vw, wm.vh)
    }
    else wm.setRect(win.id, {
      w: drag.mode.includes('e') ? drag.w + dx : drag.w,
      h: drag.mode.includes('s') ? drag.h + dy : drag.h,
    })
  }
  function end(e) {
    if (!drag) return
    wm.preview = null
    const zone = drag.mode === 'move' ? snapZone(e.clientX, e.clientY, wm.vw, wm.vh) : null
    if (zone) wm.snap(win.id, zone) // contre un bord : moitié, coin : quart, haut : agrandir
    drag = null
    wm.save()
  }
  // Fenêtre unifiée (Tahoe) : pas de barre de titre, on déplace la fenêtre par les zones marquées data-drag (barre d'outils).
  const INTERACTIVE = 'button, input, select, textarea, a, [role=tree], [contenteditable]'
  const dragZone = (e) => app.unified && e.target.closest('[data-drag]') && !e.target.closest(INTERACTIVE)
  const bodyDown = (e) => { if (dragZone(e)) start(e, 'move') }
  const bodyDbl = (e) => { if (dragZone(e)) wm.toggleMax(win.id) }
  const keys = (e) => {
    const mod = e.metaKey || e.ctrlKey
    if ((e.altKey && e.key === 'F4') || (mod && e.key.toLowerCase() === 'w' && e.shiftKey)) { e.preventDefault(); wm.close(win.id) }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="win" bind:this={el} in:pop|global out:pop|global={{ duration: 160, from: 0.94 }} class:active class:max={win.max} class:min={win.min} class:anim={win.anim} class:away={win.desk !== wm.desk && !wm.mobile} role="dialog" aria-label={label} tabindex="-1"
     style:left="{win.x}px" style:top="{win.y}px" style:width="{win.w}px" style:height="{win.h}px" style:z-index={win.z}
     style:--th="{TITLE_H}px" style:--mh="{MENU_H}px" style:--dh="{DOCK_H}px"
     onpointerdown={() => !active && wm.focus(win.id)} onkeydown={keys}>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <header class="title" class:over={app.unified} onpointerdown={(e) => start(e, 'move')} onpointermove={move} onpointerup={end}
          ondblclick={(e) => !e.target.closest('button') && wm.toggleMax(win.id)}>
    <span class="lights">
      <button class="l close" onclick={() => wm.close(win.id)} aria-label="Fermer" title="Fermer">
        <svg viewBox="0 0 10 10" aria-hidden="true"><path d="m3 3 4 4M7 3 3 7"/></svg>
      </button>
      <button class="l min" onclick={() => wm.minimize(win.id)} aria-label="Placer dans le Dock" title="Placer dans le Dock">
        <svg viewBox="0 0 10 10" aria-hidden="true"><path d="M2.5 5h5"/></svg>
      </button>
      <button class="l zoom" onclick={() => wm.toggleMax(win.id)} aria-label={win.max ? 'Restaurer' : 'Agrandir'} title={win.max ? 'Restaurer' : 'Agrandir'}>
        <svg viewBox="0 0 10 10" aria-hidden="true"><path d="M3 2.6h4.4V7zM7 7.4H2.6V3z" class="fill"/></svg>
      </button>
    </span>
    {#if !app.unified}<span class="label">{label}</span>{/if}
  </header>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="body" class:full={app.unified} onpointerdown={bodyDown} onpointermove={move} onpointerup={end} ondblclick={bodyDbl}>{@render children()}</div>
  {#if !win.max}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="rz e" onpointerdown={(e) => start(e, 'e')} onpointermove={move} onpointerup={end}></div>
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="rz s" onpointerdown={(e) => start(e, 's')} onpointermove={move} onpointerup={end}></div>
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="rz se" onpointerdown={(e) => start(e, 'se')} onpointermove={move} onpointerup={end}></div>
  {/if}
</div>

<style>
  .win { position: absolute; display: flex; flex-direction: column; background: var(--win); border-radius: var(--radius); outline: 0;
         box-shadow: 0 0 0 .5px rgba(0,0,0,.18), inset 0 1px 0 rgba(255,255,255,.9), 0 10px 30px rgba(0,0,0,.12); }
  .win.active { box-shadow: 0 0 0 .5px rgba(0,0,0,.22), inset 0 1px 0 rgba(255,255,255,.9), 0 30px 80px rgba(0,0,0,.28), 0 6px 18px rgba(0,0,0,.1); }
  .win.away { display: none; }
  .win.max { left: 6px !important; top: calc(var(--mh) + 4px) !important; width: calc(100% - 12px) !important;
             height: calc(100% - var(--mh) - var(--dh) - 4px) !important; }
  .win { transition: transform .4s cubic-bezier(.3,.7,.2,1), opacity .3s ease-out, box-shadow .2s, visibility 0s; will-change: transform; }
  .win.anim { transition: left .3s cubic-bezier(.32,.72,0,1), top .3s cubic-bezier(.32,.72,0,1), width .3s cubic-bezier(.32,.72,0,1), height .3s cubic-bezier(.32,.72,0,1),
                          transform .4s cubic-bezier(.3,.7,.2,1), opacity .3s ease-out, box-shadow .2s; }
  .win.min { transform: translate(var(--dx, 0px), var(--dy, 40vh)) scale(.08); opacity: 0; visibility: hidden; pointer-events: none;
             transition: transform .42s cubic-bezier(.5,0,.75,0), opacity .34s ease-in .08s, visibility 0s .42s; }
  @media (prefers-reduced-motion: reduce) { .win, .win.anim, .win.min { transition: none; } .win.min { transform: none; } }
  .title { position: relative; flex: none; height: var(--th); display: flex; align-items: center; padding: 0 16px; user-select: none; touch-action: none;
           background: var(--win); border-radius: var(--radius) var(--radius) 0 0; }
  .lights { display: flex; gap: 9px; z-index: 1; }
  .l { width: 13px; height: 13px; padding: 0; border: 0; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: default;
       box-shadow: inset 0 0 0 .5px rgba(0,0,0,.14), inset 0 1px 1px rgba(255,255,255,.35); }
  .l svg { width: 8px; height: 8px; fill: none; stroke: rgba(0,0,0,.55); stroke-width: 1.3; stroke-linecap: round; opacity: 0; }
  .l svg .fill { fill: rgba(0,0,0,.55); stroke: none; }
  .lights:hover svg, .l:focus-visible svg { opacity: 1; }
  .close { background: #ff5f57; } .min { background: #febc2e; } .zoom { background: #28c840; }
  .win:not(.active) .lights:not(:hover) .l { background: #e3e3e6; box-shadow: inset 0 0 0 .5px rgba(0,0,0,.1); }
  .label { position: absolute; left: 90px; right: 90px; text-align: center; font-weight: 600; font-size: 13px; color: var(--text);
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; }
  .win:not(.active) .label { color: var(--faint); }
  .body { flex: 1; min-height: 0; overflow: hidden; border-radius: 0 0 var(--radius) var(--radius); }
  .body.full { border-radius: var(--radius); }
  /* Unifiée : les feux flottent en haut à gauche, dans la barre latérale de l'app (décalée de 8 px du bord). */
  .title.over { position: absolute; z-index: 2; top: 8px; left: 8px; height: 44px; padding: 0 12px; background: transparent; border-radius: 0; }
  .rz { position: absolute; touch-action: none; }
  .rz.e { top: var(--th); right: -4px; bottom: 10px; width: 8px; cursor: ew-resize; }
  .rz.s { left: 10px; right: 10px; bottom: -4px; height: 8px; cursor: ns-resize; }
  .rz.se { right: -4px; bottom: -4px; width: 14px; height: 14px; cursor: nwse-resize; }
</style>
