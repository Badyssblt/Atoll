<script>
  import Icon from '../components/Icon.svelte'
  import { ago, baseName, mergeEvents, modeTone, summarize, TOOL_LABELS } from '../lib/claude.js'
  const TONE = { ok: 'ok', info: '', off: '', warn: 'warn', danger: 'bad' }

  let info = $state(null)
  let loadError = $state(false)
  let selected = $state(null)
  let meta = $state(null)
  let events = $state([])
  let panes = $state(null)
  let text = $state('')
  let sending = $state(false)
  let note = $state('')
  let feed = $state()
  let es

  async function refresh() {
    try {
      info = await (await fetch('/api/claude/sessions')).json()
    } catch { loadError = true }
  }
  $effect(() => {
    refresh()
    const t = setInterval(refresh, 15000)
    return () => { clearInterval(t); es?.close() }
  })

  function open(s) {
    es?.close()
    selected = s.id
    meta = s
    events = []
    panes = null
    note = ''
    es = new EventSource(`/api/claude/sessions/${s.id}/stream`)
    es.addEventListener('history', (e) => {
      const d = JSON.parse(e.data)
      events = d.events
      meta = d.meta
      scroll()
    })
    es.onmessage = (e) => {
      const d = JSON.parse(e.data)
      events = mergeEvents(events, d.events)
      meta = d.meta
      scroll()
    }
    loadPanes(s.id)
  }

  function close() {
    es?.close()
    selected = meta = null
  }

  async function loadPanes(id) {
    try {
      const r = await fetch(`/api/claude/sessions/${id}/panes`)
      if (r.ok && selected === id) panes = await r.json()
    } catch { /* l'envoi restera indisponible */ }
  }

  async function scroll() {
    const el = feed
    if (!el) return
    const stick = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    await Promise.resolve()
    if (stick) requestAnimationFrame(() => (el.scrollTop = el.scrollHeight))
  }

  async function post(path, body) {
    const r = await fetch(`/api/claude/sessions/${selected}/${path}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    })
    if (!r.ok) throw new Error(r.status === 409 ? 'Terminal tmux introuvable ou ambigu pour cette session.'
      : r.status === 403 ? 'Mode lecture seule.' : "tmux n'a pas accepté la commande.")
  }

  async function send() {
    const msg = text.trim()
    if (!msg || sending) return
    sending = true
    note = ''
    try {
      await post('send', { text: msg })
      text = ''
    } catch (e) { note = e.message } finally { sending = false }
  }

  async function nextMode() {
    note = ''
    try {
      await post('mode/next')
      note = 'Touche Maj+Tab envoyée : le nouveau mode apparaîtra dès que Claude écrira dans la session.'
    } catch (e) { note = e.message }
  }

  const onKey = (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send() } }

  const sum = $derived(summarize(events))
  const sendable = $derived(panes?.sendable ?? false)
  const whyNot = $derived(
    info?.read_only ? 'Mode lecture seule'
      : !panes ? 'Recherche du terminal…'
      : !panes.panes.length ? 'Aucun terminal tmux ne correspond à cette session (lance Claude Code dans tmux).'
      : panes.panes.length > 1 ? 'Plusieurs terminaux tmux correspondent : envoi désactivé pour éviter de se tromper.' : '',
  )
</script>

<div class="app">
  {#if loadError}
    <p class="hint">Le serveur Atoll ne répond pas.</p>
  {:else if info && !info.configured}
    <p class="hint">Application désactivée. Monte <code>~/.claude</code> de l'hôte en lecture seule dans le conteneur et définis <code>CLAUDE_HOME</code> (voir le README).</p>
  {:else if info}
    <div class="split" class:detail={selected}>
      <nav class="list" aria-label="Sessions">
        <h3>Sessions des 3 derniers jours</h3>
        {#each info.sessions as s (s.id)}
          <button class="item" class:on={s.id === selected} onclick={() => open(s)} aria-current={s.id === selected ? 'true' : undefined}>
            <span class="row1"><b>{s.title}</b><time>{ago(s.last_activity)}</time></span>
            <span class="row2">
              <span class="state {s.active ? 'ok' : ''}">{baseName(s.cwd)}</span>
              {#if s.branch}<span class="br">{s.branch}</span>{/if}
            </span>
            <span class="prev">{s.preview}</span>
          </button>
        {:else}
          <p class="hint">Aucune session ces 3 derniers jours.</p>
        {/each}
      </nav>

      {#if selected && meta}
        <section class="conv" aria-label="Conversation">
          <div class="toolbar" data-drag>
            <button class="tool back" onclick={close} aria-label="Retour aux sessions">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
            <span class="where"><b>{meta.title}</b><small>{meta.cwd}{meta.branch ? ` sur ${meta.branch}` : ''}</small></span>
            <span class="mode">Mode <span class="state {TONE[modeTone(meta.mode)]}">{meta.mode_label ?? 'inconnu'}</span></span>
            <button class="tool" onclick={nextMode} disabled={!sendable}
                    title={sendable ? 'Envoie Maj+Tab à Claude Code (dépend de ta version : non vérifié)' : whyNot}>Changer de mode</button>
          </div>

          <div class="feed view" bind:this={feed} role="log" aria-live="off">
            {#each events as e (e.id)}
              {#if e.kind === 'user'}
                <div class="msg user"><span class="who">Toi</span><p>{e.text}</p></div>
              {:else if e.kind === 'assistant'}
                <div class="msg"><span class="who">Claude</span><p>{e.text}</p></div>
              {:else if e.kind === 'tool'}
                <div class="op {e.category}" class:test={e.test}><span>{TOOL_LABELS[e.category] ?? e.tool}</span><code>{e.target || e.tool}</code></div>
              {:else if e.kind === 'result' && !e.ok}
                <div class="op fail"><span>Échec</span><code>{e.text}</code></div>
              {/if}
            {:else}
              <p class="hint">Aucun message pour l'instant.</p>
            {/each}
          </div>

          <form class="send" onsubmit={(ev) => { ev.preventDefault(); send() }}>
            <textarea class="field" bind:value={text} onkeydown={onKey} rows="2" disabled={!sendable} aria-label="Message pour Claude"
                      placeholder={sendable ? 'Écrire à Claude (Ctrl+Entrée pour envoyer)' : whyNot}></textarea>
            <button class="btn primary" disabled={!sendable || sending || !text.trim()}>Envoyer</button>
          </form>
          {#if note}<p class="note" role="status">{note}</p>{/if}

          <footer class="statusbar">
            <span>{sum.read.length} fichier{sum.read.length > 1 ? 's' : ''} lu{sum.read.length > 1 ? 's' : ''}</span>
            <span title={sum.changed.join('\n')}>{sum.changed.length} modifié{sum.changed.length > 1 ? 's' : ''}</span>
            <span>{sum.commands} commande{sum.commands > 1 ? 's' : ''}</span>
            <span class="state" class:bad={sum.tests.last === false} class:ok={sum.tests.last === true}>
              {#if !sum.tests.runs}Aucun test lancé{:else if sum.tests.last === false}Tests en échec{:else if sum.tests.last}Tests réussis{:else}Tests en cours{/if}
            </span>
          </footer>
        </section>
      {:else}
        <p class="hint pick">Choisis une session à gauche pour suivre sa conversation.</p>
      {/if}
    </div>
  {:else}
    <p class="hint">Lecture des sessions…</p>
  {/if}
</div>

<style>
  .split { flex: 1; min-height: 0; display: flex; }
  .list { width: 290px; flex: none; overflow-y: auto; padding: 48px 6px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); }
  h3 { margin: 4px 6px 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
  .item { width: 100%; display: flex; flex-direction: column; gap: 2px; padding: 7px 8px; margin-bottom: 2px; border: 1px solid transparent;
          border-radius: 6px; background: transparent; text-align: left; cursor: default; }
  .item:hover { background: rgba(0,0,0,.05); }
  .item.on { background: rgba(0,0,0,.1); border-color: transparent; }
  .row1 { display: flex; gap: 8px; align-items: baseline; }
  .row1 b { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  time, .br, .prev { color: var(--muted); font-size: 12px; }
  .row2 { display: flex; gap: 10px; font-size: 12px; min-width: 0; }
  .br { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .prev { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .conv { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .conv .toolbar { padding-top: 0; gap: 10px; }
  .back { display: none; }
  .where { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; }
  .where b, .where small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .where small { color: var(--muted); font-size: 12px; }
  .mode { color: var(--muted); display: flex; gap: 6px; white-space: nowrap; } .mode .state { color: var(--text); }
  .feed { padding: 12px 16px; display: flex; flex-direction: column; gap: 6px; }
  .msg { padding: 2px 0 6px; max-width: 72ch; }
  .msg + .msg, .op + .msg { margin-top: 6px; }
  .who { font-size: 12px; font-weight: 600; color: #c25a12; }
  .msg.user .who { color: var(--accent); }
  .msg p { margin: 2px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.5; }
  .op { display: flex; gap: 8px; align-items: baseline; min-width: 0; padding-left: 12px; border-left: 2px solid var(--line); font-size: 12.5px; }
  .op span { flex: none; width: 64px; color: var(--muted); }
  .op code { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .op.edit, .op.write { border-left-color: var(--warn); } .op.edit span, .op.write span { color: #a34d00; }
  .op.test { border-left-color: var(--accent); }
  .op.fail { border-left-color: var(--bad); } .op.fail span, .op.fail code { color: #d1343b; }
  .send { flex: none; display: flex; gap: 6px; align-items: stretch; padding: 8px; background: var(--win); border-top: 1px solid var(--line); }
  textarea.field { flex: 1; height: auto; padding: 6px 8px; resize: none; }
  .send .btn { height: auto; }
  .note { margin: 0; padding: 0 10px 6px; background: var(--win); color: var(--muted); font-size: 12.5px; }
  .pick { flex: 1; text-align: center; padding-top: 80px; background: var(--view); }
  @media (max-width: 767px) {
    .list { width: 100%; border-right: 0; }
    .conv, .pick { display: none; }
    .split.detail .list { display: none; } .split.detail .conv { display: flex; }
    .back { display: inline-flex; } .where small { display: none; }
  }
  .app > .hint { padding-top: 60px; } /* sous les feux de la fenêtre unifiée */
</style>
