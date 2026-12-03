<script>
  let { label, value, unit = '', tone = '' } = $props()
</script>

<div class="stat">
  <div class="label">{label}</div>
  <div class="v"><span class="n {tone}">{value}</span><span class="u">{unit}</span></div>
</div>

<style>
  .stat { flex: 1; min-width: 0; background: #fff; border-radius: 12px; padding: 12px 14px;
          box-shadow: 0 0 0 1px var(--line); }
  .label { font-size: 12px; color: var(--muted); }
  .v { display: flex; align-items: baseline; gap: 8px; margin-top: 2px; }
  .n { font-size: 22px; font-weight: 700; }
  .ok { color: #26a269; } .warn { color: #a33b00; }
  .u { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
