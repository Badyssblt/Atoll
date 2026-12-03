<script>
  import { ICONS } from '../lib/icons.js'
  let { name, size = 16, color = 'currentColor' } = $props()
</script>

<svg width={size} height={size} viewBox="0 0 16 16" fill="none" stroke={color}
     stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d={ICONS[name] ?? ICONS.box} />
</svg>
