<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import Icon from '../components/Icon.svelte'

  let info = $state(null)
  let current = $state(null)
  let status = $state('idle') // idle | connecting | open | closed | refused
  let readOnly = $state(false)
  let host = $state()
  let loadError = $state(false)
  let term, fit, ws, ro

  async function refresh() {
    try {
      const r = await fetch('/api/terminal/sessions')
      info = await r.json()
      if (!current && info.sessions.length) connect(info.sessions[0].name)
    } catch { loadError = true }
  }
  $effect(() => { refresh(); return teardown })
  useMenus(() => [
    { label: 'Terminal', items: [
      { label: 'Nouvelle session', run: create, disabled: creating || readOnly },
      '-',
      ...(info?.sessions ?? []).map((x) => ({ label: x.name, checked: current === x.name, run: () => connect(x.name) })),
      '-',
      { label: 'Actualiser la liste', run: refresh },
    ] },
  ])

  function teardown() {
    ro?.disconnect(); ws?.close(); term?.dispose()
    ro = ws = term = fit = null
  }

  const keys = { Esc: '\x1b', Tab: '\t', 'Ctrl+C': '\x03', 'Ctrl+D': '\x04', '↑': '\x1b[A', '↓': '\x1b[B', '←': '\x1b[D', '→': '\x1b[C' }
  const press = (seq) => { if (ws?.readyState === 1 && !readOnly) ws.send(new TextEncoder().encode(seq)); term?.focus() }

  async function connect(name) {
    teardown()
    current = name
    status = 'connecting'
    // xterm n'est chargé qu'ici : il ne pèse rien sur les autres pages.
    const [{ Terminal }, { FitAddon }] = await Promise.all([
      import('@xterm/xterm'), import('@xterm/addon-fit'), import('@xterm/xterm/css/xterm.css'),
    ])
    if (current !== name) return
    term = new Terminal({ fontFamily: "'JetBrains Mono','Noto Sans Mono',ui-monospace,monospace", fontSize: 13,
                          cursorBlink: true, scrollback: 5000, theme: { background: '#232627', foreground: '#fcfcfc', cursor: '#fcfcfc' } })
    fit = new FitAddon()
    term.loadAddon(fit)
    term.open(host)
    fit.fit()
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/api/terminal/${encodeURIComponent(name)}/ws?cols=${term.cols}&rows=${term.rows}`)
    ws.binaryType = 'arraybuffer'
    ws.onmessage = (e) => {
      if (typeof e.data === 'string') {
        const m = JSON.parse(e.data)
        if (m.type === 'ready') { status = 'open'; readOnly = m.read_only; term.focus() }
      } else term.write(new Uint8Array(e.data))
    }
    ws.onclose = (e) => { status = e.code === 4404 || e.code === 4403 || e.code === 4429 ? 'refused' : 'closed'; refresh() }
    term.onData((d) => { if (ws?.readyState === 1 && !readOnly) ws.send(new TextEncoder().encode(d)) })
    ro = new ResizeObserver(() => {
      if (!fit) return
      fit.fit()
      if (ws?.readyState === 1) ws.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }))
    })
    ro.observe(host)
  }

  let createError = $state('')
  let creating = $state(false)
  async function create() {
    creating = true
    createError = ''
    try {
      const r = await fetch('/api/terminal/sessions', { method: 'POST' })
      const body = await r.json().catch(() => ({}))
      if (!r.ok) { createError = body.detail || 'Création impossible'; return }
      await refresh()
      connect(body.name)
    } catch { createError = 'Le serveur Atoll ne répond pas.' } finally { creating = false }
  }

  const STATUS = { connecting: 'Connexion…', open: 'Connecté', closed: 'Déconnecté', refused: 'Session indisponible' }
</script>

<div class="app">
  {#if loadError}
    <p class="hint">Le serveur Atoll ne répond pas.</p>
  {:else if info && !info.configured}
    <p class="hint">Terminal désactivé. Monte le socket tmux de l'hôte dans le conteneur et définis <code>TMUX_SOCKET</code> (voir le README).</p>
  {:else if info && !info.sessions.length}
    <div class="hint">
      {#if info.error}<p class="err">tmux répond : <code>{info.error}</code>. « server exited unexpectedly » = la version de tmux de l'hôte (<code>tmux -V</code>) diffère de celle d'Atoll.</p>{/if}
      <p>Aucune session tmux sur le serveur. Lance-en une avec <code>tmux new -d -s main</code> sur l'hôte (une seule fois), puis ouvre un nouveau shell ici.</p>
      {#if !info.read_only}<button class="btn" disabled={creating} onclick={create}><Icon name="terminal" size={14} />Nouveau shell</button>{/if}
      {#if createError}<p class="err">{createError}</p>{/if}
    </div>
  {:else if info}
    <div class="tabs" role="tablist" aria-label="Sessions tmux">
      {#each info.sessions as s}
        <button role="tab" aria-selected={s.name === current} class:on={s.name === current} onclick={() => connect(s.name)}
                title={s.attached ? `${s.attached} autre(s) client(s) attaché(s)` : ''}>
          <Icon name="terminal" size={13} />{s.name}
        </button>
      {/each}
      {#if !info.read_only}
        <button class="tool" disabled={creating} onclick={create} title="Ouvrir un nouveau shell" aria-label="Nouveau shell">+</button>
      {/if}
      {#if createError}<span class="err">{createError}</span>{/if}
      <span class="grow"></span>
      {#if current && status !== 'open' && status !== 'connecting'}
        <button class="tool" onclick={() => connect(current)}><Icon name="restart" size={14} />Se reconnecter</button>
      {/if}
    </div>
    <div class="screen" bind:this={host}></div>
    {#if !readOnly}
      <div class="keys" aria-label="Touches spéciales">
        {#each Object.entries(keys) as [label, seq]}<button class="btn" onclick={() => press(seq)}>{label}</button>{/each}
      </div>
    {/if}
    <footer class="statusbar">
      <span class="state" class:ok={status === 'open'} class:bad={status === 'closed' || status === 'refused'}>{STATUS[status] ?? 'Choisis une session'}</span>
      {#if readOnly}<span>Lecture seule</span>{/if}
      {#if current}<span>tmux : {current}</span>{/if}
    </footer>
  {:else}
    <p class="hint">Recherche des sessions tmux…</p>
  {/if}
</div>

<style>
  .grow { flex: 1; }
  .err { color: var(--bad, #d33); align-self: center; padding: 0 8px; }
  .tabs { flex: none; display: flex; align-items: flex-end; gap: 2px; padding: 0 6px; background: var(--win); border-bottom: 1px solid var(--line); overflow-x: auto; }
  .tabs [role=tab] { flex: none; display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 14px; border: 1px solid transparent;
                     border-bottom: 0; border-radius: 4px 4px 0 0; background: transparent; margin-bottom: -1px; cursor: var(--cur-arrow); color: var(--muted); }
  .tabs [role=tab]:hover { color: var(--text); }
  .tabs .on { background: var(--view); border-color: var(--line); color: var(--text); box-shadow: inset 0 2px 0 var(--accent); }
  .tabs .tool { margin: 2px 0; }
  .screen { flex: 1; min-height: 0; padding: 4px 2px 2px 6px; background: #232627; }
  .keys { flex: none; display: none; gap: 6px; padding: 6px; overflow-x: auto; background: var(--win); border-top: 1px solid var(--line); }
  .keys .btn { flex: none; min-width: 48px; height: 40px; justify-content: center; }
  @media (max-width: 767px), (pointer: coarse) { .keys { display: flex; } }
</style>
