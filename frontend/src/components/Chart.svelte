<script>
  import { sparkPath } from '../lib/format.js'
  // Graphique de capteur à la manière du Moniteur système de Plasma : grille, courbe et aire pleine (sans dégradé).
  let { values, color, label, now, sub = '', max = 100 } = $props()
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
</script>

<figure>
  <figcaption><span class="lbl"><i style:background={color}></i>{label}</span><b>{now}</b></figcaption>
  <svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" aria-label="{label} : {now}">
    {#each [0.25, 0.5, 0.75] as f}<line x1="0" x2={W} y1={H * f} y2={H * f} stroke="#e3e5e8" vector-effect="non-scaling-stroke" />{/each}
    {#if area}<path d={area} fill={color} fill-opacity=".18" />{/if}
    {#if line}<path d={line} fill="none" stroke={color} stroke-width="1.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" />{/if}
  </svg>
  {#if sub}<small>{sub}</small>{/if}
</figure>

<style>
  figure { margin: 0; min-width: 0; padding: 10px 12px; background: var(--view); border: 1px solid var(--line); border-radius: var(--radius-card); }
  figcaption { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; }
  .lbl { display: flex; align-items: center; gap: 6px; color: var(--muted); }
  i { width: 10px; height: 3px; border-radius: 1px; }
  b { font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
  svg { display: block; width: 100%; height: 90px; border-bottom: 1px solid var(--frame); }
  small { display: block; margin-top: 6px; color: var(--muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
