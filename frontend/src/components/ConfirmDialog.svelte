<script>
  import { VERBS } from '../lib/api.js'
  let { ask, onconfirm, oncancel } = $props() // ask = { service, action } | null
  let dlg
  $effect(() => {
    if (ask && !dlg.open) dlg.showModal()
    if (!ask && dlg.open) dlg.close()
  })
  const verb = $derived(ask ? VERBS[ask.action] : null)
</script>

<!-- Alerte façon macOS : icône centrée, titre en gras, boutons en bas, le bouton d'action à droite. -->
<dialog bind:this={dlg} oncancel={oncancel} aria-labelledby="cd-title">
  {#if ask}
    <div class="msg">
      <svg width="56" height="56" viewBox="0 0 56 56" aria-hidden="true"><rect x="4" y="4" width="48" height="48" rx="12" fill="#ff9f0a"/><path d="M28 16v16M28 38v2" stroke="#fff" stroke-width="4.5" stroke-linecap="round"/></svg>
      <p id="cd-title"><b>{verb.title} « {ask.service.name} » ?</b></p>
      <p class="sub">
        {#if ask.action === 'stop'}Le service sera coupé, ses connexions en cours aussi.
        {:else}Le service sera coupé quelques secondes puis relancé.{/if}
        L'action est inscrite au journal d'audit.
      </p>
    </div>
    <footer>
      <button class="btn" onclick={oncancel}>Annuler</button>
      <button class="btn primary" onclick={onconfirm}>{verb.title}</button>
    </footer>
  {/if}
</dialog>

<style>
  dialog { border: 0; padding: 0; border-radius: var(--radius-panel); width: min(280px, calc(100vw - 24px)); background: var(--glass-solid); color: var(--text);
           box-shadow: var(--glass-rim), 0 30px 70px rgba(0,0,0,.35); }
  @supports (backdrop-filter: blur(1px)) { dialog { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  dialog::backdrop { background: rgba(0,0,0,.15); }
  .msg { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 22px 22px 6px; gap: 4px; }
  p { margin: 0; line-height: 1.35; }
  .sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
  footer { display: flex; gap: 8px; padding: 14px 18px 18px; }
  footer .btn { flex: 1; height: 32px; }
</style>
