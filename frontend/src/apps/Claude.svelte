<script>
  import Icon from '../components/Icon.svelte'
  import { permissions } from '../lib/permissions.svelte.js'
  import { ago, baseName, groupEvents, groupSessions, mergeEvents, prependEvents, modeTone, renderMarkdown, summarize, toolsSummary, TOOL_LABELS } from '../lib/claude.js'
  const TONE = { ok: 'ok', info: '', off: '', warn: 'warn', danger: 'bad' }

  let info = $state(null)
  let loadError = $state(false)
  let selected = $state(null)
  let meta = $state(null)
  let events = $state([])
  let start = $state(0)         // index du premier message chargé : au-dessus, il en reste dans le fichier
  let loadingOlder = $state(false)
  let panes = $state(null)
  let text = $state('')
  let sending = $state(false)
  let starting = $state(false)
  let agent = $state(null)       // service atoll-claude de l'hôte : { available }
  let live = $state(null)        // ce que Claude fait maintenant : texte en cours, sous-agents, état
  let ls
  let newOpen = $state(false)
  let newCwd = $state('')
  let newText = $state('')
  let creating = $state(false)
  let note = $state('')
  let feed = $state()
  let es
  let query = $state('')
  let by = $state(localStorage.getItem('homelab.claude.group') === 'project' ? 'project' : 'date') // regroupement de la barre latérale
  const setBy = (v) => { by = v; localStorage.setItem('homelab.claude.group', v) }

  async function refresh() {
    try {
      info = await (await fetch('/api/claude/sessions')).json()
    } catch { loadError = true }
  }
  $effect(() => {
    refresh()
    const t = setInterval(refresh, 15000)
    return () => { clearInterval(t); es?.close(); ls?.close() }
  })

  function open(s) {
    es?.close()
    selected = s.id
    meta = s
    events = []
    start = 0
    panes = null
    note = ''
    es = new EventSource(`/api/claude/sessions/${s.id}/stream`)
    es.addEventListener('history', (e) => {
      const d = JSON.parse(e.data)
      events = d.events
      start = d.start
      meta = d.meta
      scroll()
    })
    es.onmessage = (e) => {
      const d = JSON.parse(e.data)
      events = mergeEvents(events, d.events)
      meta = d.meta
      scroll()
    }
    watchLive(s.id)
    loadPanes(s.id)
  }

  async function loadOlder() {
    if (loadingOlder || !start) return
    loadingOlder = true
    const id = selected
    try {
      const r = await fetch(`/api/claude/sessions/${id}/events?before=${start}&limit=300`)
      if (!r.ok || selected !== id) throw new Error()
      const d = await r.json()
      const el = feed
      const from = el?.scrollHeight ?? 0
      events = prependEvents(events, d.events)
      start = d.start
      await Promise.resolve()
      requestAnimationFrame(() => { if (el) el.scrollTop += el.scrollHeight - from }) // la vue ne saute pas : on reste sur le même message
    } catch { note = "Les messages précédents n'ont pas pu être chargés." } finally { loadingOlder = false }
  }

  function close() {
    es?.close()
    ls?.close(); live = null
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
    if (!r.ok) throw new Error(r.status === 409 ? 'Terminal tmux introuvable, ambigu ou sans Claude Code pour cette session.'
      : r.status === 403 ? 'Mode lecture seule.' : "tmux n'a pas accepté la commande.")
  }

  async function send() {
    const msg = text.trim()
    if (!msg || sending) return
    sending = true
    note = ''
    try {
      if (agentOn) await agentPost(`${selected}/send`, { text: msg })
      else await post('send', { text: msg })
      text = ''
    } catch (e) { note = e.message } finally { sending = false }
  }

  // Lance `claude --resume` dans tmux sur le serveur, puis attend que Claude Code soit prêt à recevoir des messages.
  async function launchClaude() {
    const id = selected
    starting = true
    note = ''
    try {
      await post('start')
      for (let i = 0; i < 20 && selected === id && !panes?.sendable; i++) {
        await new Promise((ok) => setTimeout(ok, 1000))
        await loadPanes(id)
      }
      if (!panes?.sendable) note = "Claude Code met du temps à démarrer : réessaie dans un instant."
    } catch (e) { note = e.message } finally { starting = false }
  }

  async function loadAgent() {
    try { agent = await (await fetch('/api/agent/status')).json() } catch { agent = null }
  }
  $effect(() => { loadAgent() })

  function watchLive(id) {
    ls?.close()
    live = null
    ls = new EventSource(`/api/agent/sessions/${id}/live`)
    ls.onmessage = (e) => { live = JSON.parse(e.data); scroll() }
  }

  async function agentPost(path, body) {
    const r = await fetch(`/api/agent/sessions/${path}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    })
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'Le service Claude Code ne répond pas.')
  }

  const interrupt = () => agentPost(`${selected}/interrupt`).catch((e) => (note = e.message))

  // Nouvelle conversation : le service de l'hôte lance claude ; le transcript n'existe qu'après le premier échange, on attend qu'il apparaisse.
  async function createConv() {
    if (creating || !newCwd.trim() || !newText.trim()) return
    creating = true
    note = ''
    try {
      const r = await fetch('/api/agent/sessions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cwd: newCwd.trim(), text: newText.trim() }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || 'Impossible de démarrer la conversation.')
      const first = { id: d.id, title: newText.trim().slice(0, 60), cwd: newCwd.trim() }
      newOpen = false
      newText = ''
      events = []; start = 0; panes = null
      es?.close()
      selected = d.id
      meta = first
      watchLive(d.id)
      for (let i = 0; i < 30 && selected === d.id; i++) {
        await new Promise((ok) => setTimeout(ok, 1500))
        await refresh()
        const found = info?.sessions.find((x) => x.id === d.id)
        if (found) { if (selected === d.id) open(found); break }
      }
    } catch (e) { note = e.message } finally { creating = false }
  }

  async function nextMode() {
    note = ''
    try {
      await post('mode/next')
      note = 'Touche Maj+Tab envoyée : le nouveau mode apparaîtra dès que Claude écrira dans la session.'
    } catch (e) { note = e.message }
  }

  // Entrée envoie ; Maj+Entrée (natif) et Ctrl+Entrée font un retour à la ligne. Pas d'envoi pendant une saisie par IME.
  function onKey(e) {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey) return
    e.preventDefault()
    if (e.ctrlKey || e.metaKey) {
      const t = e.currentTarget
      const { selectionStart: a, selectionEnd: b } = t
      text = text.slice(0, a) + '\n' + text.slice(b)
      requestAnimationFrame(() => { t.selectionStart = t.selectionEnd = a + 1 })
    } else send()
  }

  const groups = $derived(groupSessions(info?.sessions ?? [], { by, query }))
  const blocks = $derived(groupEvents(events))
  const sum = $derived(summarize(events))
  const sendable = $derived(panes?.sendable ?? false)
  const agentOn = $derived(!!agent?.available && !info?.read_only)
  const canType = $derived(agentOn || sendable)
  const cwds = $derived([...new Set((info?.sessions ?? []).map((x) => x.cwd).filter(Boolean))])
  const busy = $derived(live?.status === 'running' || live?.status === 'waiting')
  const asks = $derived(permissions.pending.filter((q) => q.session_id === selected))
  const whyNot = $derived(
    info?.read_only ? 'Mode lecture seule'
      : !panes ? 'Recherche du terminal…'
      : panes.startable ? 'Claude Code ne tourne pas pour cette session.'
      : panes.panes.length > 1 ? 'Plusieurs terminaux tmux correspondent : envoi désactivé pour éviter de se tromper.' : '',
  )
</script>

<div class="app">
  {#if loadError}
    <p class="hint">Le serveur Atoll ne répond pas.</p>
  {:else if info && !info.configured}
    <p class="hint">Application désactivée. Monte <code>~/.claude</code> de l'hôte en lecture seule dans le conteneur et définis <code>CLAUDE_HOME</code> (voir le README).</p>
  {:else if info}
    <div class="split" class:detail={selected || newOpen}>
      <nav class="list" aria-label="Sessions">
        {#if agentOn}<button class="newconv" onclick={() => { newOpen = true; selected = null; ls?.close(); es?.close() }}>+ Nouvelle conversation</button>{/if}
        <div class="find">
          <input class="field" type="search" bind:value={query} placeholder="Chercher une session" aria-label="Chercher une session" />
          <div class="seg" role="group" aria-label="Regrouper">
            <button class:on={by === 'date'} aria-pressed={by === 'date'} onclick={() => setBy('date')}>Date</button>
            <button class:on={by === 'project'} aria-pressed={by === 'project'} onclick={() => setBy('project')}>Dossier</button>
          </div>
        </div>
        {#each groups as g (g.label)}
          <h3>{g.label}</h3>
          {#each g.items as s (s.id)}
            <button class="item" class:on={s.id === selected} onclick={() => open(s)} aria-current={s.id === selected ? 'true' : undefined}>
              <span class="row1">
                {#if s.active}<span class="live" title="Active ces 10 dernières minutes" aria-label="Active"></span>{/if}
                <b>{s.title}</b><time>{ago(s.last_activity)}</time>
              </span>
              <span class="row2">
                {#if by === 'date'}<span>{baseName(s.cwd)}</span>{/if}
                {#if s.branch}<span class="br">{s.branch}</span>{/if}
              </span>
            </button>
          {/each}
        {:else}
          <p class="hint">{query ? 'Aucune session ne correspond.' : 'Aucune session ces 14 derniers jours.'}</p>
        {/each}
      </nav>

      {#if newOpen}
        <section class="conv" aria-label="Nouvelle conversation">
          <div class="toolbar" data-drag>
            <button class="tool back" onclick={() => (newOpen = false)} aria-label="Retour aux sessions">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
            <span class="where"><b>Nouvelle conversation</b><small>Claude Code tourne sur le serveur, dans le dossier choisi</small></span>
          </div>
          <form class="newform" onsubmit={(ev) => { ev.preventDefault(); createConv() }}>
            <label><span>Dossier du projet (sur le serveur)</span>
              <input class="field" list="cwds" bind:value={newCwd} placeholder="/home/toi/mon-projet" required>
              <datalist id="cwds">{#each cwds as c}<option value={c}></option>{/each}</datalist></label>
            <label><span>Premier message</span>
              <textarea class="field" rows="5" bind:value={newText} placeholder="Que veux-tu faire ?" required></textarea></label>
            {#if note}<p class="note" role="alert">{note}</p>{/if}
            <div class="actions"><button class="btn primary" disabled={creating || !newCwd.trim() || !newText.trim()}>{creating ? 'Démarrage…' : 'Démarrer'}</button></div>
          </form>
        </section>
      {:else if selected && meta}
        <section class="conv" aria-label="Conversation">
          <div class="toolbar" data-drag>
            <button class="tool back" onclick={close} aria-label="Retour aux sessions">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
            <span class="where"><b>{meta.title}</b><small>{meta.cwd}{meta.branch ? ` sur ${meta.branch}` : ''}</small></span>
          </div>

          <div class="feed view" bind:this={feed} role="log" aria-live="off">
            {#if start > 0}
              <button class="older" onclick={loadOlder} disabled={loadingOlder}>
                {loadingOlder ? 'Chargement…' : `Afficher les messages précédents (${start} de plus)`}
              </button>
            {/if}
            {#each blocks as b (b.id)}
              {#if b.type === 'user'}
                <div class="msg user"><p>{b.text}</p></div>
              {:else if b.type === 'image'}
                <a class="shot" href={`/api/claude/sessions/${selected}/images/${b.uuid}/${b.index}`} target="_blank" rel="noopener">
                  <img src={`/api/claude/sessions/${selected}/images/${b.uuid}/${b.index}`} alt="Image envoyée dans la conversation" loading="lazy" />
                </a>
              {:else if b.type === 'assistant'}
                <div class="msg claude"><div class="md">{@html renderMarkdown(b.text)}</div></div>
              {:else}
                <details class="tools" class:fail={b.failures.length}>
                  <summary><span>{toolsSummary(b.items)}</span>{#if b.failures.length}<em>{b.failures.length} échec{b.failures.length > 1 ? 's' : ''}</em>{/if}</summary>
                  {#each b.items as e (e.id)}
                    <div class="op {e.category}" class:test={e.test}><span>{TOOL_LABELS[e.category] ?? e.tool}</span><code>{e.target || e.tool}</code></div>
                  {/each}
                  {#each b.failures as f (f.id)}
                    <div class="op fail"><span>Échec</span><code>{f.text || f.tool}</code></div>
                  {/each}
                </details>
              {/if}
            {:else}
              <p class="hint">Aucun message pour l'instant.</p>
            {/each}
            {#if live}
              {#each live.blocks as b, i (i)}
                {#if b.type === 'text'}<div class="msg claude streaming"><div class="md">{@html renderMarkdown(b.text)}</div></div>
                {:else if b.type === 'thinking'}<p class="think">Réflexion… <span>{b.text.slice(-240)}</span></p>
                {:else if b.type === 'tool_use'}<div class="op live"><span>{b.name}</span><code>{b.target}</code></div>{/if}
              {/each}
              {#if live.agents.length}
                <div class="agents" aria-label="Sous-agents">
                  {#each live.agents as a (a.id)}
                    <div class="agent {a.status}"><b>{a.title}</b>
                      <small>{a.kind || 'sous-agent'} · {a.status === 'running' ? `${a.steps} étape${a.steps > 1 ? 's' : ''}` : a.status === 'done' ? 'terminé' : 'échec'}</small>
                      {#if a.status === 'running' && a.last}<code>{a.last}</code>{/if}</div>
                  {/each}
                </div>
              {/if}
              {#each asks as q (q.id)}
                <div class="ask"><b>Claude demande l'autorisation</b><code>{q.tool}{q.target ? ` : ${q.target}` : ''}</code>
                  {#if q.detail}<small>{q.detail}</small>{/if}
                  <span><button class="btn primary" disabled={permissions.busy[q.id]} onclick={() => permissions.decide(q.id, 'allow')}>Autoriser</button>
                    <button class="btn" disabled={permissions.busy[q.id]} onclick={() => permissions.decide(q.id, 'deny')}>Refuser</button></span></div>
              {/each}
              {#if live.status === 'running' && !live.blocks.length}<p class="working"><span class="spin" aria-hidden="true"></span>Claude travaille…</p>{/if}
              {#if live.error}<p class="note" role="alert">{live.error}</p>{/if}
            {/if}
          </div>

          <form class="composer" onsubmit={(ev) => { ev.preventDefault(); send() }}>
            <textarea class="field" bind:value={text} onkeydown={onKey} rows="2" disabled={!canType} aria-label="Message pour Claude"
                      placeholder={canType ? 'Répondre à Claude…' : whyNot}></textarea>
            <div class="bar">
              <button type="button" class="chip" onclick={nextMode} disabled={!sendable}
                      title={sendable ? 'Passe au mode suivant (Maj+Tab dans Claude Code)' : whyNot}>
                <span class="dot {TONE[modeTone(meta.mode)]}"></span>{meta.mode_label ?? 'Mode inconnu'}
              </button>
              <span class="spacer">{sendable ? 'Entrée pour envoyer · Ctrl+Entrée pour un retour à la ligne' : ''}</span>
              {#if panes?.startable && !agentOn}
                <button type="button" class="chip" onclick={launchClaude} disabled={starting}>{starting ? 'Démarrage…' : 'Lancer Claude Code'}</button>
              {/if}
              {#if busy}<button type="button" class="chip" onclick={interrupt}>Interrompre</button>{/if}
              <button class="send" disabled={!canType || sending || !text.trim()} aria-label="Envoyer">
                <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
              </button>
            </div>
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
  .find { display: flex; flex-direction: column; gap: 6px; padding: 0 2px 4px; }
  .find .field { width: 100%; }
  .seg { display: flex; padding: 2px; border-radius: 999px; background: rgba(0,0,0,.06); }
  .seg button { flex: 1; height: 22px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; }
  .seg button.on { background: var(--win); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.15); }
  h3 { margin: 12px 8px 4px; font-size: 11.5px; font-weight: 600; color: var(--muted); }
  .item { width: 100%; display: flex; flex-direction: column; gap: 1px; padding: 6px 8px; margin-bottom: 1px; border: 1px solid transparent;
          border-radius: 8px; background: transparent; text-align: left; cursor: default; }
  .item:hover { background: rgba(0,0,0,.05); }
  .item.on { background: rgba(0,0,0,.1); }
  .row1 { display: flex; gap: 6px; align-items: center; }
  .row1 b { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }
  .live { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--ok, #2fa84f); }
  time, .br { color: var(--muted); font-size: 11.5px; flex: none; }
  .row2 { display: flex; gap: 8px; font-size: 11.5px; color: var(--muted); min-width: 0; }
  .row2 span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .conv { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .conv .toolbar { padding-top: 0; gap: 10px; }
  .back { display: none; }
  .where { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; }
  .where b, .where small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .where small { color: var(--muted); font-size: 12px; }
  .feed { padding: 16px 20px; display: flex; flex-direction: column; gap: 10px; }
  .older { align-self: center; height: 26px; padding: 0 14px; border: 0; border-radius: 999px; background: rgba(0,0,0,.06); color: var(--muted); font-size: 12px; }
  .older:hover:not(:disabled) { background: rgba(0,0,0,.1); }
  .msg { max-width: min(74ch, 100%); }
  .msg.user { align-self: flex-end; background: var(--accent-soft, rgba(47,125,225,.12)); border-radius: 16px 16px 4px 16px; padding: 8px 13px; }
  .msg.user p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.5; }
  .shot { align-self: flex-end; max-width: min(360px, 100%); border-radius: 12px; overflow: hidden; box-shadow: var(--glass-rim); line-height: 0; }
  .shot img { display: block; max-width: 100%; max-height: 300px; object-fit: contain; background: rgba(0,0,0,.04); }
  .md { line-height: 1.55; overflow-wrap: anywhere; }
  .md :global(p) { margin: 0 0 8px; } .md :global(p:last-child) { margin-bottom: 0; }
  .md :global(p.h) { font-weight: 600; margin-top: 10px; }
  .md :global(ul), .md :global(ol) { margin: 0 0 8px; padding-left: 22px; }
  .md :global(code) { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12px; background: rgba(0,0,0,.06); padding: 1px 5px; border-radius: 5px; }
  .md :global(pre) { margin: 4px 0 8px; padding: 10px 12px; border-radius: 10px; background: rgba(0,0,0,.06); overflow-x: auto; }
  .md :global(pre code) { background: none; padding: 0; white-space: pre; }
  .tools { align-self: flex-start; max-width: 100%; border-radius: 10px; background: rgba(0,0,0,.04); font-size: 12.5px; }
  .tools summary { display: flex; gap: 8px; align-items: center; padding: 5px 11px; cursor: default; color: var(--muted); list-style: none; }
  .tools summary::-webkit-details-marker { display: none; }
  .tools summary::before { content: '›'; transition: transform .12s; } .tools[open] summary::before { transform: rotate(90deg); }
  .tools summary em { font-style: normal; color: #d1343b; }
  .tools[open] { padding-bottom: 6px; }
  .op { display: flex; gap: 8px; align-items: baseline; min-width: 0; margin: 0 11px; padding: 1px 0 1px 10px; border-left: 2px solid var(--line); }
  .op span { flex: none; width: 64px; color: var(--muted); }
  .op code { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .op.edit, .op.write { border-left-color: var(--warn); } .op.edit span, .op.write span { color: #a34d00; }
  .op.test { border-left-color: var(--accent); }
  .op.fail { border-left-color: var(--bad); } .op.fail span, .op.fail code { color: #d1343b; }
  .composer { flex: none; margin: 0 14px 8px; padding: 8px 10px 6px; border-radius: 18px; background: var(--win); box-shadow: var(--glass-rim), 0 1px 6px rgba(0,0,0,.08); }
  .composer textarea.field { width: 100%; height: auto; padding: 4px 2px; resize: none; border: 0; background: transparent; box-shadow: none; outline: none; }
  .bar { display: flex; align-items: center; gap: 8px; }
  .spacer { flex: 1; color: var(--muted); font-size: 11.5px; text-align: right; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border: 0; border-radius: 999px; background: rgba(0,0,0,.06); font-size: 12px; }
  .chip:hover:not(:disabled) { background: rgba(0,0,0,.1); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
  .dot.ok { background: #2fa84f; } .dot.warn { background: var(--warn); } .dot.bad { background: var(--bad); }
  .send { width: 28px; height: 28px; border: 0; border-radius: 50%; background: var(--accent); color: #fff; display: inline-flex; align-items: center; justify-content: center; }
  .send:disabled { background: rgba(0,0,0,.15); }
  .note { margin: 0; padding: 0 20px 6px; color: var(--muted); font-size: 12.5px; }
  .statusbar { margin: 0; }
  .pick { flex: 1; text-align: center; padding-top: 80px; background: var(--view); }
  @media (max-width: 767px) {
    .list { width: 100%; border-right: 0; }
    .conv, .pick { display: none; }
    .split.detail .list { display: none; } .split.detail .conv { display: flex; }
    .back { display: inline-flex; } .where small { display: none; }
  }
  .app > .hint { padding-top: 60px; } /* sous les feux de la fenêtre unifiée */
  .newconv { width: calc(100% - 16px); margin: 8px; height: 30px; border: 0; border-radius: 999px; background: var(--accent); color: #fff; font-weight: 600; }
  .newform { padding: 16px 18px; display: flex; flex-direction: column; gap: 12px; max-width: 640px; }
  .newform label { display: flex; flex-direction: column; gap: 4px; } .newform .actions { display: flex; }
  .streaming { opacity: .92; border-left: 2px solid var(--accent); }
  .think { margin: 6px 14px; color: var(--muted); font-size: 12px; font-style: italic; overflow-wrap: anywhere; }
  .op.live code { color: var(--muted); }
  .agents { display: flex; flex-direction: column; gap: 6px; margin: 8px 14px; }
  .agent { display: grid; gap: 2px; padding: 8px 10px; border-radius: 12px; background: rgba(0,0,0,.05); border-left: 3px solid var(--accent); font-size: 12.5px; }
  .agent.done { border-left-color: var(--ok); } .agent.error { border-left-color: var(--bad); }
  .agent small { color: var(--muted); } .agent code { color: var(--muted); overflow-wrap: anywhere; }
  .ask { display: grid; gap: 4px; margin: 8px 14px; padding: 10px 12px; border-radius: 14px; background: var(--accent-soft); font-size: 12.5px; }
  .ask code { overflow-wrap: anywhere; } .ask span { display: flex; gap: 6px; margin-top: 4px; }
  .working { display: flex; align-items: center; gap: 8px; margin: 8px 14px; color: var(--muted); font-size: 12.5px; }
  .spin { width: 12px; height: 12px; border: 2px solid var(--accent-soft); border-top-color: var(--accent); border-radius: 50%; animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } }
</style>
