<script>
  let { value = null, color = 'var(--accent)', label, sub = '', text = null, max = 100 } = $props()
  const C = 2 * Math.PI * 26
  const ratio = $derived(value == null ? 0 : Math.min(Math.max(value / max, 0), 1))
</script>

<div class="ring">
  <div class="g">
    <svg width="72" height="72" viewBox="0 0 64 64" aria-hidden="true">
      <circle cx="32" cy="32" r="26" fill="none" stroke="rgba(0,0,0,.08)" stroke-width="7" />
      <circle cx="32" cy="32" r="26" fill="none" stroke={color} stroke-width="7" stroke-linecap="round"
              stroke-dasharray="{ratio * C} {C}" transform="rotate(-90 32 32)" />
    </svg>
    <span class="v">{text ?? (value == null ? '—' : Math.round(value) + ' %')}</span>
  </div>
  <div class="label">{label}</div>
  {#if sub}<div class="sub">{sub}</div>{/if}
</div>

<style>
  .ring { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 8px;
          background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); text-align: center; }
  .g { position: relative; width: 72px; height: 72px; }
  .v { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 700; }
  .label { font-weight: 600; }
  .sub { font-size: 12px; color: var(--muted); max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  @media (max-width: 767px) { .g, svg { width: 64px; height: 64px; } }
</style>
