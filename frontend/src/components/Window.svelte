<script>
  import Icon from './Icon.svelte'
  import { wm } from '../lib/wm.svelte.js'
  import { APPS, TITLE_H } from '../lib/wm.js'

  let { win, title = '', children } = $props()
  const app = $derived(APPS[win.app])
  const active = $derived(wm.focused?.id === win.id)
  const label = $derived(title || app.title)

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
      win.y = 0
    }
    drag = { mode, sx: e.clientX, sy: e.clientY, x: win.x, y: win.y, w: win.w, h: win.h }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  function move(e) {
    if (!drag) return
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy
    if (drag.mode === 'move') wm.setRect(win.id, { x: drag.x + dx, y: drag.y + dy })
    else wm.setRect(win.id, {
      w: drag.mode.includes('e') ? drag.w + dx : drag.w,
      h: drag.mode.includes('s') ? drag.h + dy : drag.h,
    })
  }
  function end(e) {
    if (!drag) return
    if (drag.mode === 'move' && e.clientY <= 2) win.max = true // glisser contre le haut de l'écran : agrandir
    drag = null
    wm.save()
  }
  const keys = (e) => {
    if (e.altKey && e.key === 'F4') { e.preventDefault(); wm.close(win.id) }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="win" class:active class:max={win.max} class:min={win.min} role="dialog" aria-label={label} tabindex="-1"
         style:left="{win.x}px" style:top="{win.y}px" style:width="{win.w}px" style:height="{win.h}px" style:z-index={win.z}
         style:--th="{TITLE_H}px" onpointerdown={() => !active && wm.focus(win.id)} onkeydown={keys}>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <header class="title" onpointerdown={(e) => start(e, 'move')} onpointermove={move} onpointerup={end}
          ondblclick={(e) => !e.target.closest('button') && wm.toggleMax(win.id)}>
    <span class="icon" style:background={app.tint}><Icon name={app.icon} size={12} color="#fff" /></span>
    <span class="label">{label}</span>
    <span class="ctl">
      <button onclick={() => wm.minimize(win.id)} aria-label="Réduire" title="Réduire">
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 6.5 8 10l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>
      </button>
      <button onclick={() => wm.toggleMax(win.id)} aria-label={win.max ? 'Restaurer' : 'Agrandir'} title={win.max ? 'Restaurer' : 'Agrandir'}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d={win.max ? 'M5 9.5 8 6.5l3 3' : 'M4.5 9.5 8 6l3.5 3.5'} fill="none" stroke="currentColor" stroke-width="1.3"/></svg>
      </button>
      <button class="close" onclick={() => wm.close(win.id)} aria-label="Fermer" title="Fermer (Alt+F4)">
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="m5 5 6 6M11 5l-6 6" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>
      </button>
    </span>
  </header>
  <div class="body">{@render children()}</div>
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
  .win { position: absolute; display: flex; flex-direction: column; background: var(--win); border-radius: var(--radius);
         box-shadow: 0 0 0 1px rgba(0,0,0,.22), 0 6px 18px rgba(0,0,0,.16); outline: 0; }
  .win.active { box-shadow: 0 0 0 1px rgba(0,0,0,.28), 0 14px 38px rgba(0,0,0,.3); }
  .win.max { left: 0 !important; top: 0 !important; width: 100% !important; height: calc(100% - 60px) !important; border-radius: 0; }
  .win.min { display: none; }
  .title { flex: none; height: var(--th); display: flex; align-items: center; gap: 8px; padding: 0 4px 0 10px; user-select: none; touch-action: none; }
  .icon { flex: none; width: 18px; height: 18px; border-radius: 4px; display: flex; align-items: center; justify-content: center; }
  .label { flex: 1; min-width: 0; text-align: center; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding-right: 30px; }
  .win:not(.active) .label, .win:not(.active) .icon { opacity: .55; }
  .ctl { display: flex; gap: 2px; }
  .ctl button { width: 24px; height: 24px; border: 0; border-radius: 50%; background: transparent; display: flex; align-items: center; justify-content: center; padding: 0; color: #4d5257; }
  .ctl button:hover { background: rgba(0,0,0,.1); }
  .ctl .close:hover { background: var(--bad); color: #fff; }
  .body { flex: 1; min-height: 0; overflow: hidden; border-radius: 0 0 var(--radius) var(--radius); }
  .max .body { border-radius: 0; }
  .rz { position: absolute; touch-action: none; }
  .rz.e { top: var(--th); right: -4px; bottom: 8px; width: 8px; cursor: ew-resize; }
  .rz.s { left: 8px; right: 8px; bottom: -4px; height: 8px; cursor: ns-resize; }
  .rz.se { right: -4px; bottom: -4px; width: 14px; height: 14px; cursor: nwse-resize; }
</style>
