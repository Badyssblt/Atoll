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

<dialog bind:this={dlg} oncancel={oncancel} aria-labelledby="cd-title">
  {#if ask}
    <h3 id="cd-title">{verb.title} {ask.service.name} ?</h3>
    <p>
      {#if ask.action === 'stop'}Le service sera coupé, et ses connexions en cours aussi.
      {:else}Le service sera coupé quelques secondes, puis relancé.{/if}
      Cette action sera inscrite au journal d'audit.
    </p>
    <div class="btns">
      <button class="ghost" onclick={oncancel} autofocus>Annuler</button>
      <button class="danger" onclick={onconfirm}>{verb.title}</button>
    </div>
  {/if}
</dialog>

<style>
  dialog { border: 0; border-radius: 14px; padding: 20px 22px; width: min(400px, calc(100vw - 32px));
           box-shadow: 0 0 0 1px rgba(0,0,0,.1), 0 24px 60px rgba(16,40,80,.35); color: var(--text); }
  dialog::backdrop { background: rgba(20,30,50,.35); }
  h3 { margin: 0 0 8px; font-size: 16px; }
  p { margin: 0 0 18px; color: var(--muted); line-height: 1.45; }
  .btns { display: flex; justify-content: flex-end; gap: 8px; }
  button { height: 36px; padding: 0 18px; border: 0; border-radius: 8px; font-weight: 600; }
  .ghost { background: rgba(0,0,0,.07); font-weight: 500; }
  .danger { background: #c01c28; color: #fff; }
  @media (max-width: 767px) { button { height: 44px; } }
</style>
