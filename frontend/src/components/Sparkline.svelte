<script>
  import { sparkPath } from '../lib/format.js'
  let { values, color, label, now = '', w = 240, h = 48 } = $props()
  const d = $derived(sparkPath(values, w, h))
</script>

<figure>
  <figcaption><span>{label}</span><b>{now}</b></figcaption>
  <svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" aria-label="{label} : {now}">
    <line x1="0" y1={h / 2} x2={w} y2={h / 2} stroke="rgba(0,0,0,.07)" stroke-dasharray="3 4" />
    {#if d}<path {d} fill="none" stroke={color} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke" />{/if}
  </svg>
</figure>

<style>
  figure { margin: 0; min-width: 0; }
  figcaption { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
  figcaption b { color: var(--text); font-weight: 600; }
  svg { width: 100%; height: 48px; display: block; }
</style>
