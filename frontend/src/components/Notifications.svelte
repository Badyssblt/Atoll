<script>
  import Icon from './Icon.svelte'
  import { permissions as p } from '../lib/permissions.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { baseName, TOOL_LABELS } from '../lib/claude.js'

  $effect(() => {
    const base = document.title.replace(/^\(\d+\) /, '')
    document.title = p.pending.length ? `(${p.pending.length}) ${base}` : base
    return () => (document.title = base)
  })
</script>

<!-- Bulles de notification, en bas à droite comme celles de Plasma. -->
<section class="stack" aria-label="Notifications" aria-live="polite">
  {#each store.toasts as t (t.id)}
    <div class="note" class:err={t.tone === 'err'} role="status">
      <Icon name={t.tone === 'err' ? 'close' : 'layers'} size={14} color={t.tone === 'err' ? '#da4453' : '#2f7de1'} />
      <span>{t.text}</span>
    </div>
  {/each}
  {#if p.error}<div class="note err" role="status"><Icon name="shield" size={14} color="#da4453" /><span>{p.error}</span></div>{/if}
  {#each p.pending as r (r.id)}
    <article class="ask" role="alert">
      <header>
        <Icon name="shield" size={15} color="#c25a12" />
        <b>Claude demande l'autorisation</b>
        <button class="link" onclick={() => wm.open('claude')}>{baseName(r.cwd) || 'session'}</button>
      </header>
      <p class="what"><span>{TOOL_LABELS[r.category] ?? r.tool}</span><code>{r.target || r.tool}</code></p>
      {#if r.detail}<p class="detail">{r.detail}</p>{/if}
      {#if p.readOnly}
        <p class="detail">Mode lecture seule : réponds dans le terminal.</p>
      {:else}
        <footer>
          <button class="btn" disabled={p.busy[r.id]} onclick={() => p.decide(r.id, 'deny')}>Refuser</button>
          <button class="btn primary" disabled={p.busy[r.id]} onclick={() => p.decide(r.id, 'allow')}>Autoriser</button>
        </footer>
      {/if}
    </article>
  {/each}
</section>

<style>
  .stack { position: fixed; z-index: 850; right: 12px; bottom: 64px; width: 380px; max-width: calc(100vw - 16px);
           display: flex; flex-direction: column; gap: 8px; pointer-events: none; }
  .stack > * { pointer-events: auto; }
  .note, .ask { background: var(--win); border-radius: var(--radius); box-shadow: 0 0 0 1px rgba(0,0,0,.22), 0 8px 24px rgba(0,0,0,.25); }
  .note { display: flex; align-items: center; gap: 10px; padding: 10px 12px; }
  .note.err { box-shadow: 0 0 0 1px var(--bad), 0 8px 24px rgba(0,0,0,.25); }
  .ask { padding: 10px 12px 12px; }
  header { display: flex; align-items: center; gap: 8px; }
  .link { margin-left: auto; border: 0; background: transparent; color: var(--accent); padding: 2px 4px; border-radius: 3px; }
  .link:hover { text-decoration: underline; }
  .what { display: flex; gap: 8px; align-items: baseline; margin: 8px 0 0; }
  .what span { flex: none; color: var(--muted); }
  code { font-family: 'JetBrains Mono', 'Hack', ui-monospace, monospace; font-size: 12px; background: var(--view); border: 1px solid var(--line);
         padding: 2px 6px; border-radius: 3px; overflow-wrap: anywhere; max-height: 100px; overflow-y: auto; }
  .detail { margin: 6px 0 0; color: var(--muted); font-size: 12.5px; }
  footer { display: flex; justify-content: flex-end; gap: 6px; margin-top: 10px; }
  @media (max-width: 767px) { .stack { right: 8px; left: 8px; width: auto; bottom: 64px; } }
</style>
