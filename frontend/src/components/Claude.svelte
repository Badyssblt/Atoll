<script>
  import Icon from './Icon.svelte'
  import { ago, baseName, mergeEvents, modeTone, summarize, TOOL_LABELS } from '../lib/claude.js'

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

<div class="head">
  <div class="grow"><h1>Claude</h1><p>Sessions Claude Code du serveur</p></div>
</div>

{#if loadError}
  <p class="empty">L'API ne répond pas.</p>
{:else if info && !info.configured}
  <div class="note" role="status">Page désactivée. Monte <code>~/.claude</code> de l'hôte en lecture seule dans le conteneur et définis <code>CLAUDE_HOME</code> (voir le README).</div>
{:else if info}
  <div class="split" class:detail={selected}>
    <ul class="list card" aria-label="Sessions">
      {#each info.sessions as s (s.id)}
        <li>
          <button class="item" class:on={s.id === selected} onclick={() => open(s)}>
            <span class="dot" class:live={s.active} title={s.active ? 'Active' : 'Inactive'}></span>
            <span class="grow">
              <b>{s.title}</b>
              <small>{baseName(s.cwd)}{s.branch ? ` · ${s.branch}` : ''} · {ago(s.last_activity)}</small>
              <small class="prev">{s.preview}</small>
            </span>
            {#if s.mode_label}<span class="badge {modeTone(s.mode)}">{s.mode_label}</span>{/if}
          </button>
        </li>
      {:else}
        <li class="empty">Aucune session récente (3 derniers jours).</li>
      {/each}
    </ul>

    {#if selected && meta}
      <section class="conv" aria-label="Conversation">
        <header>
          <button class="back" onclick={close} aria-label="Retour aux sessions"><Icon name="chevron" size={16} /></button>
          <div class="grow"><b>{meta.title}</b><small>{baseName(meta.cwd)}{meta.branch ? ` · ${meta.branch}` : ''}</small></div>
          {#if meta.mode_label}<span class="badge {modeTone(meta.mode)}">{meta.mode_label}</span>{/if}
          <button class="ghost" onclick={nextMode} disabled={!sendable}
                  title={sendable ? 'Envoie Maj+Tab à Claude Code (change de mode). Non vérifié selon ta version.' : whyNot}>Changer de mode</button>
        </header>

        <div class="chips" aria-label="Résumé">
          <span><b>{sum.read.length}</b> lus</span>
          <span><b>{sum.changed.length}</b> modifiés</span>
          <span><b>{sum.commands}</b> commandes</span>
          <span class:bad={sum.tests.failed} class:good={sum.tests.last === true}>
            {#if !sum.tests.runs}aucun test{:else if sum.tests.last === false}tests en échec{:else if sum.tests.last}tests réussis{:else}tests en cours{/if}
          </span>
        </div>

        <div class="feed" bind:this={feed} role="log" aria-live="off">
          {#each events as e (e.id)}
            {#if e.kind === 'user' || e.kind === 'assistant'}
              <div class="msg {e.kind}"><p>{e.text}</p></div>
            {:else if e.kind === 'tool'}
              <div class="tool {e.category}" class:test={e.test}>
                <span>{TOOL_LABELS[e.category] ?? e.tool}</span><code>{e.target || e.tool}</code>
              </div>
            {:else if e.kind === 'result' && (!e.ok || e.text)}
              <div class="res" class:bad={!e.ok}>{e.ok ? '' : 'Échec : '}{e.text}</div>
            {/if}
          {:else}
            <p class="empty">Aucun message pour l'instant.</p>
          {/each}
        </div>

        <form class="send" onsubmit={(ev) => { ev.preventDefault(); send() }}>
          <textarea bind:value={text} onkeydown={onKey} rows="2" disabled={!sendable} aria-label="Message pour Claude"
                    placeholder={sendable ? 'Écrire à Claude… (Ctrl+Entrée pour envoyer)' : whyNot}></textarea>
          <button class="primary" disabled={!sendable || sending || !text.trim()}>Envoyer</button>
        </form>
        {#if note}<p class="hint" role="status">{note}</p>{/if}
      </section>
    {:else}
      <div class="placeholder">Choisis une session pour suivre sa conversation.</div>
    {/if}
  </div>
{:else}
  <p class="empty">Chargement…</p>
{/if}

<style>
  .head { margin-bottom: 14px; } .grow { flex: 1; min-width: 0; }
  h1 { margin: 0; font-size: 22px; letter-spacing: -.2px; } .head p { margin: 2px 0 0; color: var(--muted); }
  .split { display: flex; gap: 14px; align-items: stretch; height: calc(100vh - 250px); min-height: 360px; }
  .card { background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); }
  .list { list-style: none; margin: 0; padding: 0; width: 300px; flex: none; overflow-y: auto; }
  .item { width: 100%; display: flex; align-items: center; gap: 10px; text-align: left; padding: 10px 12px; border: 0;
          background: transparent; border-bottom: 1px solid var(--line); min-height: 64px; }
  .item.on { background: rgba(47,125,225,.1); }
  .item b { display: block; font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  small { display: block; color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: #c3c8ce; } .dot.live { background: #33d17a; }
  .badge { flex: none; font-size: 11.5px; font-weight: 600; padding: 3px 9px; border-radius: 999px; background: rgba(0,0,0,.07); color: var(--muted); }
  .badge.ok { background: rgba(51,209,122,.16); color: #1a7f4b; } .badge.info { background: rgba(47,125,225,.14); color: #1b5cb0; }
  .badge.warn { background: rgba(255,120,0,.15); color: #a33b00; } .badge.danger { background: rgba(192,28,40,.14); color: #8f1620; }
  .conv { flex: 1; min-width: 0; display: flex; flex-direction: column; background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); overflow: hidden; }
  .conv header { flex: none; display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-bottom: 1px solid var(--line); }
  .conv header b { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .back { display: none; width: 40px; height: 40px; border: 0; background: transparent; transform: rotate(180deg); }
  .ghost { height: 32px; padding: 0 12px; border: 0; border-radius: 8px; background: rgba(0,0,0,.07); }
  .chips { flex: none; display: flex; gap: 14px; flex-wrap: wrap; padding: 8px 14px; font-size: 12.5px; color: var(--muted); border-bottom: 1px solid var(--line); }
  .chips b { color: var(--text); } .chips .bad { color: #8f1620; font-weight: 600; } .chips .good { color: #1a7f4b; font-weight: 600; }
  .feed { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; }
  .msg { max-width: 88%; padding: 8px 12px; border-radius: 12px; line-height: 1.45; } .msg p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
  .msg.user { align-self: flex-end; background: var(--accent); color: #fff; } .msg.assistant { align-self: flex-start; background: rgba(0,0,0,.06); }
  .tool { display: flex; gap: 8px; align-items: baseline; font-size: 12px; color: var(--muted); min-width: 0; }
  .tool span { flex: none; font-weight: 600; } .tool.edit span, .tool.write span { color: #a33b00; } .tool.test span { color: #1b5cb0; }
  .tool code { font-family: ui-monospace, 'JetBrains Mono', monospace; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .res { font-size: 12px; color: var(--muted); padding-left: 16px; overflow-wrap: anywhere; } .res.bad { color: #8f1620; }
  .send { flex: none; display: flex; gap: 8px; padding: 10px 12px; border-top: 1px solid var(--line); }
  textarea { flex: 1; resize: none; border: 0; border-radius: 9px; padding: 8px 10px; font: inherit; background: rgba(0,0,0,.05); }
  textarea:disabled { color: var(--muted); }
  .primary { flex: none; padding: 0 16px; border: 0; border-radius: 9px; background: var(--accent); color: #fff; font-weight: 600; }
  button:disabled { opacity: .5; }
  .hint { margin: 0; padding: 0 14px 10px; font-size: 12.5px; color: var(--muted); }
  .placeholder, .empty { color: var(--muted); text-align: center; padding: 40px 0; flex: 1; }
  .note { background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); padding: 18px; color: var(--muted); line-height: 1.5; }
  code { background: rgba(0,0,0,.06); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
  @media (max-width: 767px) {
    .split { height: calc(100vh - 230px); }
    .list { width: 100%; } .conv, .placeholder { display: none; }
    .split.detail .list { display: none; } .split.detail .conv { display: flex; }
    .back { display: flex; align-items: center; justify-content: center; }
    .ghost { height: 40px; } .primary { min-width: 80px; min-height: 44px; } .msg { max-width: 94%; }
  }
</style>
