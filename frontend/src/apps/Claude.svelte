<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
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
  let newMode = $state('default')
  const MODES = [['default', 'Demander avant d’agir'], ['acceptEdits', 'Accepter les modifications'], ['auto', 'Auto'], ['bypassPermissions', 'Tout autoriser ⚠']]
  let creating = $state(false)
  let otherDir = $state(false)   // dossier saisi à la main plutôt que choisi parmi les récents
  let note = $state('')
  let feed = $state()
  let es
  let query = $state('')
  let by = $state(localStorage.getItem('homelab.claude.group') === 'project' ? 'project' : 'date') // regroupement de la barre latérale
  const setBy = (v) => { by = v; localStorage.setItem('homelab.claude.group', v) }

  useMenus(() => [
    { label: 'Sessions', items: [{ label: 'Actualiser', run: refresh }] },
  ])
  async function refresh(tries = 4) {
    try {
      const r = await fetch('/api/claude/sessions')
      if (!r.ok) throw new Error()  // une erreur passagère n'est pas « application désactivée » : on garde la liste affichée
      info = await r.json()
      loadError = false
    } catch {
      if (tries > 1) setTimeout(() => refresh(tries - 1), 1000)  // erreur passagère : on réessaie tout de suite, pas au prochain relevé
      else if (!info) loadError = true
    }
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
      if (agentOn) pending = msg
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
    pending = ''
    ls = new EventSource(`/api/agent/sessions/${id}/live`)
    ls.onmessage = (e) => { live = JSON.parse(e.data); scroll() }
  }

  async function agentPost(path, body) {
    const r = await fetch(`/api/agent/sessions/${path}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    })
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'Le service Claude Code ne répond pas.')
  }

  async function setMode(mode) {
    note = ''
    try { await agentPost(`${selected}/mode`, { mode }) } catch (e) { note = e.message }
  }

  const interrupt = () => agentPost(`${selected}/interrupt`).catch((e) => (note = e.message))

  // Nouvelle conversation : le service de l'hôte lance claude ; le transcript n'existe qu'après le premier échange, on attend qu'il apparaisse.
  async function createConv() {
    if (creating || !newCwd.trim() || !newText.trim()) return
    creating = true
    note = ''
    try {
      const r = await fetch('/api/agent/sessions', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cwd: newCwd.trim(), text: newText.trim(), mode: newMode }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.detail || 'Impossible de démarrer la conversation.')
      const sent = newText.trim()
      const first = { id: d.id, title: sent.slice(0, 60), cwd: newCwd.trim() }
      newOpen = false
      newText = ''
      events = []; start = 0; panes = null
      es?.close()
      selected = d.id
      meta = first
      watchLive(d.id)
      pending = sent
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
  function onKey(e, submit = send) {
    if (e.key !== 'Enter' || e.isComposing || e.shiftKey) return
    e.preventDefault()
    if (e.ctrlKey || e.metaKey) {
      const t = e.currentTarget
      const { selectionStart: a, selectionEnd: b } = t
      t.setRangeText('\n', a, b, 'end')
      t.dispatchEvent(new Event('input'))
    } else submit()
  }

  function compose() {
    close()
    newOpen = true
    otherDir = !cwds.length
  }

  const groups = $derived(groupSessions(info?.sessions ?? [], { by, query }))
  const blocks = $derived(groupEvents(events))
  // Message envoyé, affiché tout de suite : le transcript ne le contient qu'une fois écrit par Claude.
  let pending = $state('')
  $effect(() => { if (pending && blocks.findLast((b) => b.type === 'user')?.text?.trim() === pending) pending = '' })
  const sum = $derived(summarize(events))
  const sendable = $derived(panes?.sendable ?? false)
  const agentOn = $derived(!!agent?.available && !info?.read_only)
  const canType = $derived(agentOn || sendable)
  const cwds = $derived([...new Set((info?.sessions ?? []).map((x) => x.cwd).filter(Boolean))])
  const busy = $derived(live?.status === 'running' || live?.status === 'waiting')
  const asks = $derived(permissions.pending.filter((q) => q.session_id === selected))
  $effect(() => { if (!newCwd && cwds.length) newCwd = cwds[0] })
  const STATUS = { running: 'Claude travaille', waiting: 'En attente de ton accord', stopped: 'Arrêtée', idle: 'Prête' }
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
      <nav class="list" aria-label="Conversations">
        <div class="find">
          <input class="field" type="search" bind:value={query} placeholder="Rechercher" aria-label="Rechercher une conversation" />
          {#if agentOn}
            <button class="compose" onclick={compose} title="Nouvelle conversation" aria-label="Nouvelle conversation">
              <svg width="17" height="17" viewBox="0 0 20 20" aria-hidden="true"><path d="M9 3.5H5.5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><path d="m8.5 11.5.4-2.3 6.4-6.4a1.3 1.3 0 0 1 1.9 1.9l-6.4 6.4z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>
            </button>
          {/if}
        </div>
        <div class="seg" role="group" aria-label="Regrouper">
          <button class:on={by === 'date'} aria-pressed={by === 'date'} onclick={() => setBy('date')}>Par date</button>
          <button class:on={by === 'project'} aria-pressed={by === 'project'} onclick={() => setBy('project')}>Par dossier</button>
        </div>
        {#each groups as g (g.label)}
          <h3>{g.label}</h3>
          {#each g.items as s (s.id)}
            <button class="item" class:on={s.id === selected} onclick={() => open(s)} aria-current={s.id === selected ? 'true' : undefined}>
              <b>{#if s.active}<span class="live" title="Active ces 10 dernières minutes" aria-label="Active"></span>{/if}{s.title}</b>
              <small>{#if by === 'date'}{baseName(s.cwd)} · {/if}{ago(s.last_activity)}{#if s.branch} · {s.branch}{/if}</small>
            </button>
          {/each}
        {:else}
          <p class="hint">{query ? 'Aucune conversation ne correspond.' : 'Aucune conversation ces 14 derniers jours.'}</p>
        {/each}
      </nav>

      {#if selected && meta}
        <section class="conv" aria-label="Conversation">
          <div class="toolbar" data-drag>
            <button class="tool back" onclick={close} aria-label="Retour aux conversations">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
            <span class="where"><b>{meta.title}</b><small>{meta.cwd}{meta.branch ? ` · ${meta.branch}` : ''}</small></span>
            {#if live && agentOn}<span class="status {live.status}"><i></i>{STATUS[live.status] ?? ''}</span>{/if}
          </div>

          <div class="feed view" bind:this={feed} role="log" aria-live="off">
            <div class="column">
              {#if start > 0}
                <button class="older" onclick={loadOlder} disabled={loadingOlder}>
                  {loadingOlder ? 'Chargement…' : `Messages précédents (${start})`}
                </button>
              {/if}
              {#each blocks as b (b.id)}
                {#if b.type === 'user'}
                  <div class="msg user"><p>{b.text}</p></div>
                {:else if b.type === 'image'}
                  <a class="shot" href={`/api/claude/sessions/${selected}/images/${b.uuid}/${b.index}`} target="_blank" rel="noopener">
                    <img src={`/api/claude/sessions/${selected}/images/${b.uuid}/${b.index}`} alt="Envoyée dans la conversation" loading="lazy" />
                  </a>
                {:else if b.type === 'assistant'}
                  <div class="msg claude md">{@html renderMarkdown(b.text)}</div>
                {:else}
                  <details class="tools" class:fail={b.failures.length}>
                    <summary><span>{toolsSummary(b.items)}</span>{#if b.failures.length}<em>{b.failures.length} échec{b.failures.length > 1 ? 's' : ''}</em>{/if}</summary>
                    <div class="ops">
                      {#each b.items as e (e.id)}
                        <div class="op {e.category}" class:test={e.test}><span>{TOOL_LABELS[e.category] ?? e.tool}</span><code>{e.target || e.tool}</code></div>
                      {/each}
                      {#each b.failures as f (f.id)}
                        <div class="op fail"><span>Échec</span><code>{f.text || f.tool}</code></div>
                      {/each}
                    </div>
                  </details>
                {/if}
              {:else}
                {#if !live?.blocks.length && !pending}<p class="hint">Aucun message pour l'instant.</p>{/if}
              {/each}
              {#if pending}<div class="msg user"><p>{pending}</p></div>{/if}

              {#if live}
                {#each live.blocks as b, i (i)}
                  {#if b.type === 'text'}<div class="msg claude md streaming">{@html renderMarkdown(b.text)}</div>
                  {:else if b.type === 'thinking'}<p class="think"><span>Réflexion</span>{b.text.slice(-280)}</p>
                  {:else if b.type === 'tool_use'}<div class="op running"><span class="spin" aria-hidden="true"></span><span>{b.name}</span><code>{b.target}</code></div>{/if}
                {/each}
                {#each live.agents as a (a.id)}
                  <div class="agent {a.status}">
                    <span class="ic" aria-hidden="true">{#if a.status === 'running'}<span class="spin"></span>{:else if a.status === 'done'}✓{:else}✕{/if}</span>
                    <div>
                      <b>{a.title}</b>{#if a.kind}<em>{a.kind}</em>{/if}
                      <small>{a.status === 'running' ? `Sous-agent · ${a.steps} étape${a.steps > 1 ? 's' : ''}` : a.status === 'done' ? `Sous-agent terminé · ${a.steps} étape${a.steps > 1 ? 's' : ''}` : 'Sous-agent en échec'}</small>
                      {#if a.status === 'running' && a.last}<code>{a.last}</code>{/if}
                    </div>
                  </div>
                {/each}
                {#each asks as q (q.id)}
                  <div class="ask" role="alertdialog" aria-label="Demande d'autorisation">
                    <p><b>Claude veut utiliser {q.tool}</b></p>
                    {#if q.target}<code>{q.target}</code>{/if}
                    {#if q.detail}<small>{q.detail}</small>{/if}
                    <div class="row">
                      <button class="btn" disabled={permissions.busy[q.id]} onclick={() => permissions.decide(q.id, 'deny')}>Refuser</button>
                      <button class="btn primary" disabled={permissions.busy[q.id]} onclick={() => permissions.decide(q.id, 'allow')}>Autoriser</button>
                    </div>
                  </div>
                {/each}
                {#if live.status === 'running' && !live.blocks.length && !live.agents.some((a) => a.status === 'running')}
                  <p class="working" aria-label="Claude travaille"><i></i><i></i><i></i></p>
                {/if}
                {#if live.error}<p class="note bad" role="alert">{live.error}</p>{/if}
              {/if}
            </div>
          </div>

          <form class="composer" onsubmit={(ev) => { ev.preventDefault(); send() }}>
            <textarea bind:value={text} onkeydown={(e) => onKey(e)} rows="1" disabled={!canType} aria-label="Message pour Claude"
                      placeholder={canType ? 'Répondre à Claude…' : whyNot}></textarea>
            <div class="bar">
              {#if agentOn}
                <select class="chip" value={live?.mode ?? 'default'} onchange={(e) => setMode(e.currentTarget.value)} aria-label="Mode de permission" title="Mode de permission">
                  {#each MODES.filter(([k]) => k !== 'bypassPermissions' || live?.mode === k) as [k, l]}<option value={k}>{l}</option>{/each}
                </select>
              {:else}
                <button type="button" class="chip" onclick={nextMode} disabled={!sendable} title={sendable ? 'Passe au mode suivant (Maj+Tab dans Claude Code)' : whyNot}>
                  <span class="dot {TONE[modeTone(meta.mode)]}"></span>{meta.mode_label ?? 'Mode inconnu'}
                </button>
                {#if panes?.startable}
                  <button type="button" class="chip" onclick={launchClaude} disabled={starting}>{starting ? 'Démarrage…' : 'Lancer Claude Code'}</button>
                {/if}
              {/if}
              <span class="spacer"></span>
              {#if busy}
                <button type="button" class="send stop" onclick={interrupt} aria-label="Interrompre" title="Interrompre"><i></i></button>
              {:else}
                <button class="send" disabled={!canType || sending || !text.trim()} aria-label="Envoyer">
                  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>
                </button>
              {/if}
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
      {:else if agentOn}
        <section class="conv home" aria-label="Nouvelle conversation">
          <div class="toolbar" data-drag>
            <button class="tool back" onclick={() => (newOpen = false)} aria-label="Retour aux conversations">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
          </div>
          <div class="hello">
            <span class="glyph" aria-hidden="true">✻</span>
            <h2>Que veux-tu faire ?</h2>
            <p>Claude Code travaille sur le serveur, dans le dossier choisi. Selon le mode choisi, il te demandera avant de modifier un fichier ou de lancer une commande.</p>
            <form class="composer big" onsubmit={(ev) => { ev.preventDefault(); createConv() }}>
              <!-- svelte-ignore a11y_autofocus -->
              <textarea bind:value={newText} onkeydown={(e) => onKey(e, createConv)} rows="3" autofocus aria-label="Premier message" placeholder="Décris la tâche…"></textarea>
              <div class="bar">
                <label class="folder" title="Dossier du projet sur le serveur">
                  <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 4.5a1 1 0 0 1 1-1h3.6l1.6 1.6h5.8a1 1 0 0 1 1 1v6.4a1 1 0 0 1-1 1H2.5a1 1 0 0 1-1-1z" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>
                  {#if otherDir || !cwds.length}
                    <input bind:value={newCwd} placeholder="/home/toi/projet" aria-label="Dossier du projet" spellcheck="false">
                  {:else}
                    <select bind:value={newCwd} onchange={(e) => { if (e.currentTarget.value === '') { otherDir = true; newCwd = '' } }} aria-label="Dossier du projet">
                      {#each cwds as c}<option value={c}>{baseName(c)}</option>{/each}
                      <option value="">Autre dossier…</option>
                    </select>
                  {/if}
                </label>
                <select class="chip" bind:value={newMode} aria-label="Mode de permission" title="Mode de permission">
                  {#each MODES as [k, l]}<option value={k}>{l}</option>{/each}
                </select>
                <span class="spacer">{newCwd}</span>
                <button class="send" disabled={creating || !newCwd.trim() || !newText.trim()} aria-label="Démarrer la conversation">
                  {#if creating}<span class="spin light"></span>{:else}<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>{/if}
                </button>
              </div>
            </form>
            {#if note}<p class="note bad" role="alert">{note}</p>{/if}
          </div>
        </section>
      {:else}
        <p class="hint pick">Choisis une conversation à gauche.{#if agent && !agent.available}<br><small>Pour en démarrer depuis l'app, installe le service atoll-claude (relance la commande d'installation).</small>{/if}</p>
      {/if}
    </div>
  {:else}
    <p class="hint">Lecture des conversations…</p>
  {/if}
</div>

<style>
  .split { flex: 1; min-height: 0; display: flex; }
  .list { width: 270px; flex: none; overflow-y: auto; padding: 48px 8px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); }
  .find { display: flex; gap: 6px; align-items: center; }
  .find .field { flex: 1; min-width: 0; }
  .compose { flex: none; width: 30px; height: 30px; display: inline-flex; align-items: center; justify-content: center; border: 0; border-radius: 50%;
             background: transparent; color: var(--text); }
  .compose:hover { background: rgba(0,0,0,.07); }
  .seg { display: flex; margin: 8px 0 2px; padding: 2px; border-radius: 999px; background: rgba(0,0,0,.06); }
  .seg button { flex: 1; height: 22px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); font-size: 11.5px; }
  .seg button.on { background: var(--win); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.15); }
  h3 { margin: 14px 8px 4px; font-size: 11px; font-weight: 600; color: var(--muted); }
  .item { width: 100%; display: flex; flex-direction: column; gap: 2px; padding: 7px 10px; border: 0; border-radius: 10px; background: transparent; text-align: left; cursor: var(--cur-arrow); }
  .item:hover { background: rgba(0,0,0,.05); }
  .item.on { background: var(--accent); color: #fff; } .item.on small { color: rgba(255,255,255,.8); }
  .item b { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .item small { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .live { display: inline-block; width: 7px; height: 7px; margin-right: 6px; border-radius: 50%; background: var(--ok); vertical-align: 1px; }

  .conv { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .conv .toolbar { padding-top: 0; gap: 10px; min-height: 44px; }
  .back { display: none; }
  .where { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; }
  .where b, .where small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .where small { color: var(--muted); font-size: 11.5px; }
  .status { flex: none; display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border-radius: 999px; background: rgba(0,0,0,.05); font-size: 12px; color: var(--muted); }
  .status i { width: 7px; height: 7px; border-radius: 50%; background: #b8b8bf; }
  .status.running i { background: var(--accent); animation: pulse 1.2s ease-in-out infinite; } .status.waiting i { background: var(--warn); }
  .status.running, .status.waiting { color: var(--text); }

  .feed { flex: 1; padding: 20px 24px 12px; }
  .column { max-width: 720px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
  .older { align-self: center; height: 26px; padding: 0 14px; border: 0; border-radius: 999px; background: rgba(0,0,0,.05); color: var(--muted); font-size: 12px; }
  .older:hover:not(:disabled) { background: rgba(0,0,0,.09); }
  .msg.user { align-self: flex-end; max-width: 80%; background: var(--soft); border-radius: 20px; padding: 9px 15px; }
  .msg.user p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.5; }
  .shot { align-self: flex-end; max-width: min(360px, 100%); border-radius: 14px; overflow: hidden; line-height: 0; box-shadow: 0 0 0 .5px rgba(0,0,0,.12); }
  .shot img { display: block; max-width: 100%; max-height: 300px; object-fit: contain; background: rgba(0,0,0,.04); }
  .md { font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; }
  .md :global(p) { margin: 0 0 10px; } .md :global(p:last-child) { margin-bottom: 0; }
  .md :global(p.h) { font-weight: 600; margin-top: 12px; }
  .md :global(ul), .md :global(ol) { margin: 0 0 10px; padding-left: 22px; }
  .md :global(code) { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12.5px; background: rgba(0,0,0,.055); padding: 1px 5px; border-radius: 5px; }
  .md :global(pre) { margin: 4px 0 10px; padding: 12px 14px; border-radius: 12px; background: var(--soft); box-shadow: inset 0 0 0 .5px rgba(0,0,0,.08); overflow-x: auto; }
  .md :global(pre code) { background: none; padding: 0; white-space: pre; }
  .streaming :global(> :last-child)::after { content: ''; display: inline-block; width: 8px; height: 15px; margin-left: 2px; vertical-align: -2px;
                                              border-radius: 2px; background: var(--accent); animation: blink 1s steps(1) infinite; }

  .tools { align-self: flex-start; max-width: 100%; font-size: 12.5px; }
  .tools summary { display: inline-flex; gap: 8px; align-items: center; height: 26px; padding: 0 12px 0 10px; border-radius: 999px; background: rgba(0,0,0,.045);
                   cursor: var(--cur-arrow); color: var(--muted); list-style: none; }
  .tools summary:hover { background: rgba(0,0,0,.075); }
  .tools summary::-webkit-details-marker { display: none; }
  .tools summary::before { content: '›'; font-size: 15px; transition: transform .12s; } .tools[open] summary::before { transform: rotate(90deg); }
  .tools summary em { font-style: normal; color: var(--bad); }
  .ops { display: flex; flex-direction: column; gap: 2px; margin: 6px 0 0 14px; padding-left: 12px; border-left: 1.5px solid var(--line); }
  .op { display: flex; gap: 10px; align-items: baseline; min-width: 0; font-size: 12.5px; }
  .op span { flex: none; min-width: 64px; color: var(--muted); }
  .op code { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .op.edit span, .op.write span { color: #a34d00; } .op.test span { color: var(--accent); }
  .op.fail span, .op.fail code { color: #d1343b; }
  .op.running { align-items: center; color: var(--muted); } .op.running span:not(.spin) { min-width: 0; color: var(--text); font-weight: 500; }
  .think { margin: 0; padding-left: 12px; border-left: 1.5px solid var(--line); color: var(--muted); font-size: 12.5px; font-style: italic; line-height: 1.5; overflow-wrap: anywhere; }
  .think span { display: block; font-style: normal; font-weight: 600; font-size: 11.5px; margin-bottom: 2px; }

  .agent { display: flex; gap: 10px; padding: 12px 14px; border-radius: 18px; background: var(--soft); font-size: 12.5px; }
  .agent .ic { flex: none; width: 18px; height: 18px; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; font-size: 11px; font-weight: 700; }
  .agent.done .ic { background: rgba(40,167,69,.15); color: #1f8a3b; } .agent.error .ic { background: rgba(229,72,77,.15); color: #d1343b; }
  .agent div { min-width: 0; display: flex; flex-direction: column; gap: 1px; }
  .agent b { font-weight: 600; } .agent em { font-style: normal; margin-left: 6px; padding: 0 6px; border-radius: 999px; background: rgba(0,0,0,.06); color: var(--muted); font-size: 11px; }
  .agent small { color: var(--muted); } .agent code { color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .ask { display: flex; flex-direction: column; gap: 6px; padding: 14px 16px; border-radius: 16px; background: var(--win);
         box-shadow: 0 0 0 1px rgba(47,125,225,.35), 0 6px 20px rgba(47,125,225,.12); font-size: 13px; }
  .ask p { margin: 0; } .ask code { font-family: 'SF Mono', ui-monospace, Menlo, monospace; font-size: 12px; padding: 6px 9px; border-radius: 8px; background: var(--soft); overflow-wrap: anywhere; }
  .ask small { color: var(--muted); white-space: pre-wrap; max-height: 90px; overflow: auto; }
  .ask .row { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }

  .working { display: flex; gap: 5px; margin: 2px 0; }
  .working i { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); opacity: .3; animation: dots 1.2s ease-in-out infinite; }
  .working i:nth-child(2) { animation-delay: .15s; } .working i:nth-child(3) { animation-delay: .3s; }

  .composer { flex: none; width: calc(100% - 48px); max-width: 720px; margin: 0 auto 10px; padding: 10px 10px 8px 16px; border-radius: 22px; background: var(--win);
              box-shadow: 0 0 0 .5px rgba(0,0,0,.14), 0 4px 16px rgba(0,0,0,.07); }
  .composer:focus-within { box-shadow: 0 0 0 1px rgba(47,125,225,.5), 0 4px 16px rgba(0,0,0,.08); }
  .composer textarea { display: block; width: 100%; min-height: 22px; max-height: 200px; padding: 2px 0; resize: none; field-sizing: content;
                       border: 0; background: transparent; outline: none; font: inherit; font-size: 14px; line-height: 1.5; color: var(--text); }
  .bar { display: flex; align-items: center; gap: 8px; margin-top: 6px; }
  .spacer { flex: 1; min-width: 0; color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: right; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 26px; padding: 0 11px; border: 0; border-radius: 999px; background: rgba(0,0,0,.055); font-size: 12px; }
  .chip:hover:not(:disabled) { background: rgba(0,0,0,.09); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
  .dot.ok { background: #2fa84f; } .dot.warn { background: var(--warn); } .dot.bad { background: var(--bad); }
  .send { flex: none; width: 32px; height: 32px; border: 0; border-radius: 50%; background: var(--accent); color: #fff; display: inline-flex; align-items: center; justify-content: center; }
  .send:disabled { background: rgba(0,0,0,.12); color: rgba(255,255,255,.9); }
  .send.stop { background: var(--text); } .send.stop i { width: 10px; height: 10px; border-radius: 2px; background: var(--win); }
  .note { width: calc(100% - 48px); max-width: 720px; margin: 0 auto 8px; color: var(--muted); font-size: 12.5px; } .note.bad { color: #d1343b; }
  .statusbar { margin: 0; }

  .home { background: var(--win); }
  .hello { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 0 24px 60px; text-align: center; }
  .glyph { font-size: 40px; line-height: 1; color: #d97757; }
  .hello h2 { margin: 0; font-size: 26px; font-weight: 600; letter-spacing: -.01em; }
  .hello > p { margin: 0 0 14px; max-width: 460px; color: var(--muted); font-size: 13px; line-height: 1.5; }
  .composer.big { width: 100%; margin: 0; text-align: left; }
  .composer.big textarea { min-height: 66px; }
  .folder { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 10px; border-radius: 999px; background: rgba(0,0,0,.055); color: var(--text); font-size: 12.5px; }
  .folder select, .folder input { border: 0; background: transparent; font: inherit; color: inherit; outline: none; max-width: 220px; }
  .folder input { width: 200px; font-family: 'SF Mono', ui-monospace, Menlo, monospace; font-size: 12px; }

  .spin { display: inline-block; width: 12px; height: 12px; border: 2px solid rgba(47,125,225,.25); border-top-color: var(--accent); border-radius: 50%; animation: spin .9s linear infinite; }
  .spin.light { border-color: rgba(255,255,255,.35); border-top-color: #fff; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @keyframes blink { 50% { opacity: 0; } }
  @keyframes pulse { 50% { opacity: .35; } }
  @keyframes dots { 40% { opacity: 1; transform: translateY(-2px); } }
  @media (prefers-reduced-motion: reduce) { .spin, .working i, .status i, .streaming :global(> :last-child)::after { animation: none; } }

  .pick { flex: 1; text-align: center; padding-top: 80px; background: var(--view); }
  .pick small { color: var(--muted); }
  @media (max-width: 767px) {
    .list { width: 100%; margin: 0; border-radius: 0; }
    .conv, .pick { display: none; }
    .split.detail .list { display: none; } .split.detail .conv { display: flex; }
    .back { display: inline-flex; } .where small { display: none; }
    .feed { padding: 14px 12px 8px; } .composer { width: calc(100% - 20px); }
  }
  .app > .hint { padding-top: 60px; } /* sous les feux de la fenêtre unifiée */
</style>
