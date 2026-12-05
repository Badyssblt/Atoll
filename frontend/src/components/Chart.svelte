<script>
  import { sparkPath } from '../lib/format.js'
  // Graphique de capteur : courbe de 2 px, aire à ~10 %, grille en filets, point final, repère et bulle au survol (valeur d'abord).
  // `fmt` met en forme une valeur (survol) ; `xl` = [début, fin] de l'axe du temps ; `tall` = grande version avec axe vertical.
  let { values, color, label, now, sub = '', max = 100, tall = false, fmt = (v) => `${Math.round(v)} %`, xl = null } = $props()
  const W = 300, H = 90
  const line = $derived(sparkPath(values, W, H, max))
  // Aire : on referme chaque morceau de courbe jusqu'à l'axe du bas.
  const area = $derived(
    line.split('M').filter(Boolean).map((seg) => {
      const pts = seg.split('L')
      const first = pts[0].split(' ')[0], last = pts.at(-1).split(' ')[0]
      return `M${first} ${H}L${seg}L${last} ${H}Z`
    }).join(''),
  )
  const at = (i) => ({ i, x: (i / (values.length - 1)) * 100, y: 100 - (Math.min(Math.max(values[i], 0), max) / max) * 100 })
  const end = $derived.by(() => {
    const i = values.findLastIndex((v) => v != null)
    return i < 1 ? null : at(i)
  })

  let hover = $state(null)   // indice du relevé le plus proche du pointeur
  function move(e) {
    if (values.length < 2) return
    const r = e.currentTarget.getBoundingClientRect()
    const f = Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1)
    const i = Math.round(f * (values.length - 1))
    hover = values[i] == null ? null : at(i)
  }
  const ticks = $derived([max, max / 2, 0].map((v) => Math.round(v)))
</script>

<figure class:tall>
  <figcaption>
    <span class="lbl"><i style:background={color}></i>{label}</span>
    <b>{hover ? fmt(values[hover.i]) : now}</b>
  </figcaption>
  <div class="frame">
    {#if tall}<div class="yax" aria-hidden="true">{#each ticks as t}<span>{t}</span>{/each}</div>{/if}
    <div class="plot" role="img" aria-label="{label} : {now}" onpointermove={move} onpointerleave={() => (hover = null)}>
      <svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" aria-hidden="true">
        {#each [0, 0.5] as f}<line x1="0" x2={W} y1={H * f} y2={H * f} stroke="var(--line)" vector-effect="non-scaling-stroke" />{/each}
        {#if area}<path d={area} fill={color} fill-opacity=".1" />{/if}
        {#if line}<path d={line} fill="none" stroke={color} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" />{/if}
      </svg>
      {#if hover}<span class="cross" style:left="{hover.x}%"></span>{/if}
      {#if hover ?? end}{@const p = hover ?? end}<span class="dot" style:left="{p.x}%" style:top="{p.y}%" style:background={color}></span>{/if}
    </div>
  </div>
  {#if tall && xl}<div class="xax" aria-hidden="true"><span>{xl[0]}</span><span>{xl[1]}</span></div>{/if}
  {#if sub}<small>{sub}</small>{/if}
</figure>

<style>
  figure { margin: 0; min-width: 0; padding: 4px 0; }
  figcaption { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; }
  .lbl { display: flex; align-items: center; gap: 6px; color: var(--muted); }
  i { width: 10px; height: 3px; border-radius: 1px; }
  b { font-size: 18px; font-weight: 600; }
  .frame { display: flex; gap: 8px; }
  .yax { display: flex; flex-direction: column; justify-content: space-between; text-align: right; font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; margin: -6px 0; }
  .plot { position: relative; flex: 1; min-width: 0; touch-action: pan-y; }
  svg { display: block; width: 100%; height: 90px; border-bottom: 1px solid var(--frame); }
  /* Point et repère : la bague de 2 px est de la couleur de la surface, pour rester lisibles sur la courbe. */
  .dot { position: absolute; width: 8px; height: 8px; margin: -4px 0 0 -4px; border-radius: 50%; box-shadow: 0 0 0 2px var(--win); pointer-events: none; }
  .cross { position: absolute; top: 0; bottom: 0; width: 0; border-left: 1px solid var(--frame); pointer-events: none; }
  .xax { display: flex; justify-content: space-between; margin: 4px 0 0 28px; font-size: 11px; color: var(--muted); }
  figure.tall { padding: 6px 2px 10px; }
  figure.tall b { font-size: 32px; font-weight: 300; letter-spacing: -.02em; }
  figure.tall svg { height: 220px; }
  small { display: block; margin-top: 6px; color: var(--muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
