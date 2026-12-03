<script>
  let { toasts } = $props()
</script>

<div class="wrap" role="status" aria-live="polite">
  {#each toasts as t (t.id)}<div class="toast {t.tone}">{t.text}</div>{/each}
</div>

<style>
  .wrap { position: fixed; left: 50%; bottom: 84px; transform: translateX(-50%); display: flex; flex-direction: column;
          gap: 8px; z-index: 20; width: max-content; max-width: calc(100vw - 24px); }
  .toast { background: #26292e; color: #fff; padding: 10px 16px; border-radius: 10px; box-shadow: 0 8px 24px rgba(0,0,0,.3); }
  .err { background: #a3161f; }
  @media (max-width: 767px) { .wrap { bottom: 88px; } }
</style>
