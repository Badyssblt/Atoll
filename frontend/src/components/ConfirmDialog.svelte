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

<!-- Boîte de message façon KDE : icône à gauche, texte, boutons alignés à droite. -->
<dialog bind:this={dlg} oncancel={oncancel} aria-labelledby="cd-title">
  {#if ask}
    <header>{verb.title} le service</header>
    <div class="msg">
      <svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true"><path d="M20 4 37 34H3z" fill="#f67400"/><path d="M20 15v9M20 28v1" stroke="#fff" stroke-width="3" stroke-linecap="round"/></svg>
      <div>
        <p id="cd-title"><b>{verb.title} {ask.service.name} ?</b></p>
        <p>
          {#if ask.action === 'stop'}Le service sera coupé, ses connexions en cours aussi.
          {:else}Le service sera coupé quelques secondes puis relancé.{/if}
          L'action est inscrite au journal d'audit.
        </p>
      </div>
    </div>
    <footer>
      <button class="btn" onclick={oncancel}>Annuler</button>
      <button class="btn danger" onclick={onconfirm}>{verb.title}</button>
    </footer>
  {/if}
</dialog>

<style>
  dialog { border: 0; padding: 0; border-radius: var(--radius); width: min(440px, calc(100vw - 24px)); background: var(--win); color: var(--text);
           box-shadow: 0 0 0 1px rgba(0,0,0,.28), 0 18px 48px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.3); }
  header { height: 34px; display: flex; align-items: center; justify-content: center; font-weight: 600; }
  .msg { display: flex; gap: 14px; padding: 8px 18px 4px; }
  .msg svg { flex: none; }
  p { margin: 0 0 8px; line-height: 1.45; }
  footer { display: flex; justify-content: flex-end; gap: 6px; padding: 10px 12px 12px; }
</style>
