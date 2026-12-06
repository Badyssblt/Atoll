<script>
  import Icon from './Icon.svelte'
  import { permissions as p } from '../lib/permissions.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { update as u } from '../lib/update.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { baseName, TOOL_LABELS } from '../lib/claude.js'

  $effect(() => {
    const base = document.title.replace(/^\(\d+\) /, '')
    document.title = p.pending.length ? `(${p.pending.length}) ${base}` : base
    return () => (document.title = base)
  })
</script>

<!-- Bannières de notification, en haut à droite sous la barre de menus. -->
<section class="stack" aria-label="Notifications" aria-live="polite">
  {#each store.toasts as t (t.id)}
    <div class="note" class:err={t.tone === 'err'} role="status">
      <Icon name={t.tone === 'err' ? 'close' : 'layers'} size={14} color={t.tone === 'err' ? '#e5484d' : '#2f7de1'} />
      <span>{t.text}</span>
    </div>
  {/each}
  {#if u.card}
    {@const c = u.card}
    <article class="ask" role={c.kind === 'running' ? 'status' : 'alert'}>
      <header>
        <Icon name="download" size={15} color="#2f7de1" />
        {#if c.kind === 'running'}
          <b>Mise à jour d’Atoll en cours…</b>
        {:else}
          <b>Atoll {c.latest} est disponible</b>
        {/if}
      </header>
      {#if c.kind === 'running'}
        <p class="detail">Atoll va redémarrer quelques secondes, puis la page se rechargera toute seule{c.target ? ` en version ${c.target}` : ''}.</p>
      {:else if c.kind === 'manual'}
        <p class="detail">Tu as la version {c.version}. Lance <code>atoll update</code> sur le serveur (ou relance la commande d’installation pour pouvoir mettre à jour d’ici).</p>
        <footer><button class="btn" onclick={() => u.later()}>Plus tard</button></footer>
      {:else if c.kind === 'ask'}
        <p class="detail">Atoll {c.version} → {c.latest}. Atoll redémarre quelques secondes ; tes services et tes données ne sont pas touchés.</p>
        <footer>
          <button class="btn" disabled={u.busy} onclick={() => u.later()}>Annuler</button>
          <button class="btn primary" disabled={u.busy} onclick={() => u.install()}>Mettre à jour maintenant</button>
        </footer>
      {:else}
        <p class="detail">Tu as la version {c.version}.</p>
        <footer>
          <button class="btn" onclick={() => u.later()}>Plus tard</button>
          <button class="btn primary" onclick={() => u.ask()}>Mettre à jour…</button>
        </footer>
      {/if}
    </article>
  {/if}
  {#if p.error}<div class="note err" role="status"><Icon name="shield" size={14} color="#e5484d" /><span>{p.error}</span></div>{/if}
  {#each p.pending as r (r.id)}
    <article class="ask" role="alert">
      <header>
        <Icon name="shield" size={15} color="#e07b00" />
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
  .stack { position: fixed; z-index: 850; right: 10px; top: calc(var(--menu-h) + 8px); width: 360px; max-width: calc(100vw - 16px);
           display: flex; flex-direction: column; gap: 8px; pointer-events: none; }
  .stack > * { pointer-events: auto; animation: note-in .5s var(--spring); }
  @keyframes note-in { from { opacity: 0; transform: translateX(110%); } }
  @media (prefers-reduced-motion: reduce) { .stack > * { animation: none; } }
  .note, .ask { background: var(--glass-solid); border-radius: var(--radius-panel); box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .note, .ask { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .note { display: flex; align-items: center; gap: 10px; padding: 12px 14px; }
  .note.err { box-shadow: var(--glass-rim), 0 0 0 1px var(--bad), var(--glass-lift); }
  .ask { padding: 12px 14px 14px; }
  header { display: flex; align-items: center; gap: 8px; }
  .link { margin-left: auto; border: 0; background: transparent; color: var(--accent); padding: 2px 6px; border-radius: 999px; }
  .link:hover { background: var(--accent-soft); }
  .what { display: flex; gap: 8px; align-items: baseline; margin: 8px 0 0; }
  .what span { flex: none; color: var(--muted); }
  code { font-family: 'JetBrains Mono', 'Hack', ui-monospace, monospace; font-size: 12px; background: rgba(255,255,255,.7); border: .5px solid var(--line);
         padding: 2px 6px; border-radius: 8px; overflow-wrap: anywhere; max-height: 100px; overflow-y: auto; }
  .detail { margin: 6px 0 0; color: var(--muted); font-size: 12.5px; }
  footer { display: flex; justify-content: flex-end; gap: 6px; margin-top: 10px; }
  @media (max-width: 767px) { .stack { right: 8px; left: 8px; width: auto; top: 40px; } }
</style>
