<script>
  import Icon from './Icon.svelte'
  import { permissions as p } from '../lib/permissions.svelte.js'
  import { baseName, TOOL_LABELS } from '../lib/claude.js'

  $effect(() => {
    const base = document.title.replace(/^\(\d+\) /, '')
    document.title = p.pending.length ? `(${p.pending.length}) ${base}` : base
    return () => (document.title = base)
  })
</script>

{#if p.pending.length || p.error}
  <section class="stack" aria-label="Demandes de permission" aria-live="assertive">
    {#each p.pending as r (r.id)}
      <article class="ask" role="alert">
        <header>
          <Icon name="shield" size={16} color="#e66100" />
          <b>Claude demande l'autorisation</b>
          <small>{baseName(r.cwd)}</small>
        </header>
        <p class="what"><span class="tool">{TOOL_LABELS[r.category] ?? r.tool}</span> <code>{r.target || r.tool}</code></p>
        {#if r.detail}<p class="detail">{r.detail}</p>{/if}
        <footer>
          <button class="deny" disabled={p.readOnly || p.busy[r.id]} onclick={() => p.decide(r.id, 'deny')}>Refuser</button>
          <button class="allow" disabled={p.readOnly || p.busy[r.id]} onclick={() => p.decide(r.id, 'allow')}>Autoriser</button>
        </footer>
        {#if p.readOnly}<small class="ro">Mode lecture seule : réponds dans le terminal.</small>{/if}
      </article>
    {/each}
    {#if p.error}<div class="err" role="status">{p.error}</div>{/if}
  </section>
{/if}

<style>
  .stack { position: fixed; z-index: 40; right: 24px; top: 24px; width: 360px; max-width: calc(100vw - 24px);
           display: flex; flex-direction: column; gap: 10px; }
  .ask { background: #fff; border-radius: 12px; padding: 14px; box-shadow: 0 0 0 1px var(--line), 0 12px 32px rgba(16,40,80,.28);
         border-left: 4px solid #e66100; }
  header { display: flex; align-items: center; gap: 8px; }
  header small { margin-left: auto; color: var(--muted); }
  .what { margin: 10px 0 0; display: flex; gap: 8px; align-items: baseline; min-width: 0; }
  .tool { flex: none; font-size: 12px; font-weight: 600; color: var(--muted); }
  code { font-family: ui-monospace, 'JetBrains Mono', monospace; font-size: 12.5px; background: rgba(0,0,0,.06); padding: 3px 6px;
         border-radius: 6px; overflow-wrap: anywhere; max-height: 110px; overflow-y: auto; }
  .detail { margin: 6px 0 0; font-size: 12.5px; color: var(--muted); }
  footer { display: flex; gap: 8px; margin-top: 12px; }
  footer button { flex: 1; height: 38px; border: 0; border-radius: 9px; font-weight: 600; }
  .deny { background: rgba(0,0,0,.08); }
  .allow { background: var(--accent); color: #fff; }
  button:disabled { opacity: .5; }
  .ro { display: block; margin-top: 8px; color: var(--muted); }
  .err { background: rgba(192,28,40,.1); color: #8f1620; padding: 10px 12px; border-radius: 10px; }
  @media (max-width: 767px) {
    .stack { right: 8px; left: 8px; top: auto; bottom: 80px; width: auto; max-width: none; }
    footer button { height: 48px; }
  }
</style>
