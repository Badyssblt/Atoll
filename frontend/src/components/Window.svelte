<script>
  import { wm } from '../lib/wm.svelte.js'
  import { APPS, TITLE_H, MENU_H, DOCK_H, snapZone, snapRect } from '../lib/wm.js'

  import { setContext, untrack } from 'svelte'
  let { win, title = '', children } = $props()
  setContext('winId', untrack(() => win.id))
  const app = $derived(APPS[win.app])
  const active = $derived(wm.focused?.id === win.id)
  const label = $derived(title || app.title)
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  let el = $state()

  // Ouverture : la fenêtre grandit depuis son centre en ralentissant (ease-out), le fondu est plus rapide que le zoom.
  // Fermeture : elle rétrécit à peine et s'efface vite (ease-in). Réglages relevés sur macOS : ≈ 0,25 s et ≈ 0,15 s.
  const pop = (node, { duration = 250, from = 0.9, close = false }) => ({
    duration: reduced ? 0 : duration,
    easing: close ? (t) => t * t : (t) => 1 - (1 - t) ** 4,
    css: (t, u) => `transform: scale(${from + (1 - from) * t}); opacity: ${Math.min(1, t * (close ? 1 : 2.2))}`,
  })

  // Réduction « génie » : le bas de la fenêtre se resserre en entonnoir et glisse dans son icône du Dock, le haut suit ; la
  // restauration joue la même animation à l'envers. Le resserrement est un clip-path en rangées (le bas part le premier),
  // le trajet un translate + une compression verticale ancrée en bas. Les décalages utilisent les mesures de mise en page
  // (offsetLeft…), insensibles au transform.
  const ROWS = 12
  const ease = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2)
  function genie(p, dx, dy) {
    const e = ease(p), pts = []
    const amount = (y) => ease(Math.min(1, Math.max(0, p * 1.55 - (1 - y) * 0.55)))
    for (let i = 0; i <= ROWS; i++) { const y = i / ROWS, a = amount(y); pts.push(`${(a * 50).toFixed(2)}% ${(y * 100).toFixed(1)}%`) }
    for (let i = ROWS; i >= 0; i--) { const y = i / ROWS, a = amount(y); pts.push(`${(100 - a * 50).toFixed(2)}% ${(y * 100).toFixed(1)}%`) }
    return { clipPath: `polygon(${pts.join(',')})`, opacity: p > 0.9 ? 1 - (p - 0.9) * 6 : 1,
             transform: `translate(${(dx * e).toFixed(1)}px, ${(dy * e).toFixed(1)}px) scale(${(1 - 0.45 * e).toFixed(3)}, ${(1 - 0.94 * e).toFixed(3)})` }
  }
  let hidden = $state(untrack(() => win.min))   // masquée une fois l'animation finie
  let ready = false
  let anim
  $effect(() => {
    const min = win.min
    if (!el) return
    if (!ready) { ready = true; return }
    anim?.cancel()
    const t = document.querySelector(`.dock [data-win="${CSS.escape(win.id)}"]`) ?? document.querySelector(`.dock [data-win="${CSS.escape(win.app)}"]`)
    const r = t?.getBoundingClientRect()
    const dx = (r ? r.left + r.width / 2 : innerWidth / 2) - (el.offsetLeft + el.offsetWidth / 2)
    const dy = (r ? r.top + r.height * 0.7 : innerHeight) - (el.offsetTop + el.offsetHeight)
    const n = 34
    const frames = Array.from({ length: n + 1 }, (_, i) => genie(min ? i / n : 1 - i / n, dx, dy))
    if (reduced) { hidden = min; return }
    hidden = false
    el.style.visibility = ''
    el.style.transformOrigin = '50% 100%'
    anim = el.animate(frames, { duration: 520, easing: 'linear', fill: 'both' })
    anim.onfinish = () => { hidden = min; if (min) el.style.visibility = 'hidden'; anim.cancel(); el.style.transformOrigin = '' }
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
<div class="win" bind:this={el} in:pop|global out:pop|global={{ duration: 150, from: 0.95, close: true }} class:active class:max={win.max} class:min={hidden} class:anim={win.anim} class:away={win.desk !== wm.desk && !wm.mobile}
     style:--rel={wm.mobile ? 0 : win.desk - wm.desk} role="dialog" aria-label={label} tabindex="-1"
     style:left="{win.x}px" style:top="{win.y}px" style:width="{win.w}px" style:height="{win.h}px" style:z-index={win.z}
     style:--th="{TITLE_H}px" style:--mh="var(--menu-h)" style:--dh="{DOCK_H}px"
     onpointerdown={() => !active && wm.focus(win.id)} onkeydown={keys}>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <header class="title" class:over={app.unified} onpointerdown={(e) => start(e, 'move')} onpointermove={move} onpointerup={end}
          ondblclick={(e) => !e.target.closest('button') && wm.toggleMax(win.id)}>
    <span class="lights">
      <button class="l close" onclick={() => wm.close(win.id)} aria-label="Fermer" title="Fermer">
        <svg viewBox="0 0 10 10" aria-hidden="true"><path d="m2.9 2.9 4.2 4.2M7.1 2.9 2.9 7.1"/></svg>
      </button>
      <button class="l min" onclick={() => wm.minimize(win.id)} aria-label="Placer dans le Dock" title="Placer dans le Dock">
        <svg viewBox="0 0 10 10" aria-hidden="true"><path d="M2.4 5h5.2"/></svg>
      </button>
      <button class="l zoom" onclick={() => wm.toggleMax(win.id)} aria-label={win.max ? 'Restaurer' : 'Agrandir'} title={win.max ? 'Restaurer' : 'Agrandir'}>
        <!-- deux triangles : vers les coins pour agrandir, vers le centre pour restaurer -->
        <svg viewBox="0 0 10 10" aria-hidden="true"><path class="fill" d={win.max ? 'M6.3 2.2v3.5H2.8zM3.7 7.8V4.3h3.5z' : 'M3.4 2.2h4.4v4.4zM6.6 7.8H2.2V3.4z'}/></svg>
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
  /* Bureaux virtuels : tout le bureau glisse d'un bloc (--rel = écart de bureau), comme les Spaces de macOS. */
  .win { translate: calc(var(--rel, 0) * 100vw) 0; transition: translate .5s var(--ease-spaces), box-shadow .25s; }
  .win.away { visibility: hidden; pointer-events: none; transition: translate .5s var(--ease-spaces), visibility 0s .5s; }
  .win.max { left: 6px !important; top: calc(var(--mh) + 4px) !important; width: calc(100% - 12px) !important;
             height: calc(100% - var(--mh) - var(--dh) - 4px) !important; }
  .win.anim { transition: left .35s var(--ease-out), top .35s var(--ease-out), width .35s var(--ease-out), height .35s var(--ease-out),
                          translate .5s var(--ease-spaces), box-shadow .25s; }
  .win.min { visibility: hidden; pointer-events: none; }
  @media (prefers-reduced-motion: reduce) { .win, .win.anim, .win.away { transition: none; } }
  .title { position: relative; flex: none; height: var(--th); display: flex; align-items: center; padding: 0 16px; user-select: none; touch-action: none;
           background: var(--win); border-radius: var(--radius) var(--radius) 0 0; }
  /* Feux de la fenêtre : pastilles de 14 px à reflet, symbole visible au survol du groupe, gris quand la fenêtre n'est pas au premier plan. */
  .lights { display: flex; gap: 8px; z-index: 1; }
  .l { position: relative; width: 14px; height: 14px; padding: 0; border: 0; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: var(--cur-arrow);
       background: linear-gradient(180deg, var(--l-hi), var(--l-lo)); box-shadow: inset 0 0 0 .5px var(--l-rim), inset 0 .5px .5px rgba(255,255,255,.55), 0 .5px 1px rgba(0,0,0,.12);
       transition: filter .12s; }
  .l::after { content: ''; position: absolute; inset: -4px -2px; } /* zone de clic plus large que la pastille */
  .l:active { filter: brightness(.82) saturate(1.1); }
  .l svg { width: 10px; height: 10px; fill: none; stroke: var(--l-ink); stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; opacity: 0; transition: opacity .1s; }
  .l svg .fill { fill: var(--l-ink); stroke: var(--l-ink); stroke-width: .6; }
  .lights:hover svg, .l:focus-visible svg { opacity: 1; }
  .close { --l-hi: #ff7a70; --l-lo: #ff453a; --l-rim: rgba(160, 20, 15, .55); --l-ink: #5b0603; }
  .min   { --l-hi: #ffd04d; --l-lo: #ffb300; --l-rim: rgba(160, 100, 0, .5);  --l-ink: #6b4300; }
  .zoom  { --l-hi: #4fdc67; --l-lo: #20c13c; --l-rim: rgba(15, 110, 30, .5);  --l-ink: #07440f; }
  .win:not(.active) .lights:not(:hover) .l { --l-hi: #dcdce0; --l-lo: #cfcfd4; --l-rim: rgba(0,0,0,.14); box-shadow: inset 0 0 0 .5px var(--l-rim); }
  :global(:root[data-theme='dark']) .win:not(.active) .lights:not(:hover) .l { --l-hi: #5a5a60; --l-lo: #4c4c52; --l-rim: rgba(255,255,255,.12); }
  .label { position: absolute; left: 90px; right: 90px; text-align: center; font-weight: 600; font-size: 13px; color: var(--text);
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; }
  .win:not(.active) .label { color: var(--faint); }
  .body { flex: 1; min-height: 0; overflow: hidden; border-radius: 0 0 var(--radius) var(--radius); }
  .body.full { border-radius: var(--radius); }
  /* Unifiée : les feux flottent en haut à gauche, dans la barre latérale de l'app (décalée de 8 px du bord). */
  .title.over { position: absolute; z-index: 2; top: 8px; left: 8px; height: 44px; padding: 0 12px; background: transparent; border-radius: 0; }
  .rz { position: absolute; touch-action: none; }
  .rz.e { top: var(--th); right: -4px; bottom: 10px; width: 8px; cursor: var(--cur-ew); }
  .rz.s { left: 10px; right: 10px; bottom: -4px; height: 8px; cursor: var(--cur-ns); }
  .rz.se { right: -4px; bottom: -4px; width: 14px; height: 14px; cursor: var(--cur-nwse); }
</style>
