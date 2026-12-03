<script>
  import Icon from './Icon.svelte'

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
                          cursorBlink: true, scrollback: 5000, theme: { background: '#1f2328', foreground: '#e6e8eb', cursor: '#e6e8eb' } })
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

  const STATUS = { connecting: 'Connexion…', open: 'Connecté', closed: 'Déconnecté', refused: 'Session indisponible' }
</script>

<div class="head">
  <div class="grow"><h1>Terminal</h1><p>Sessions tmux du serveur</p></div>
  {#if current && status !== 'open' && status !== 'connecting'}
    <button class="primary" onclick={() => connect(current)}><Icon name="restart" size={15} />Se reconnecter</button>
  {/if}
</div>

{#if loadError}
  <p class="empty">L'API ne répond pas.</p>
{:else if info && !info.configured}
  <div class="note" role="status">Terminal désactivé. Monte le socket tmux de l'hôte dans le conteneur et définis <code>TMUX_SOCKET</code> (voir le README).</div>
{:else if info && !info.sessions.length}
  <div class="note" role="status">Aucune session tmux en cours sur le serveur. Lance-en une avec <code>tmux new -s nom</code>.</div>
{:else if info}
  <div class="tabs" role="tablist" aria-label="Sessions tmux">
    {#each info.sessions as s}
      <button role="tab" aria-selected={s.name === current} class:on={s.name === current} onclick={() => connect(s.name)}>
        {s.name}{#if s.attached}<small>{s.attached}</small>{/if}
      </button>
    {/each}
  </div>
  <div class="term">
    <div class="bar"><span class="dot {status}"></span>{STATUS[status] ?? ''}{#if readOnly} · lecture seule{/if}</div>
    <div class="screen" bind:this={host}></div>
    {#if !readOnly}
      <div class="keys" aria-label="Touches spéciales">
        {#each Object.entries(keys) as [label, seq]}<button onclick={() => press(seq)}>{label}</button>{/each}
      </div>
    {/if}
  </div>
{:else}
  <p class="empty">Chargement…</p>
{/if}

<style>
  .head { display: flex; align-items: flex-end; gap: 12px; margin-bottom: 14px; }
  .grow { flex: 1; } h1 { margin: 0; font-size: 22px; letter-spacing: -.2px; } .head p { margin: 2px 0 0; color: var(--muted); }
  .primary { display: flex; align-items: center; gap: 6px; height: 34px; padding: 0 16px; border: 0; border-radius: 8px; background: var(--accent); color: #fff; font-weight: 600; }
  .tabs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 10px; }
  .tabs button { flex: none; height: 34px; padding: 0 14px; border: 0; border-radius: 17px; background: rgba(0,0,0,.07); display: flex; align-items: center; gap: 8px; }
  .tabs .on { background: var(--accent); color: #fff; font-weight: 600; }
  .tabs small { background: rgba(255,255,255,.28); border-radius: 8px; padding: 0 6px; font-size: 11px; }
  .tabs :not(.on) small { background: rgba(0,0,0,.1); }
  .term { display: flex; flex-direction: column; height: calc(100vh - 345px); min-height: 300px; background: #1f2328; border-radius: 12px; overflow: hidden; box-shadow: 0 0 0 1px var(--line); }
  .bar { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 12px; color: #aab1ba; font-size: 12px; border-bottom: 1px solid rgba(255,255,255,.08); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #8b949e; } .dot.open { background: #33d17a; } .dot.refused, .dot.closed { background: #e5534b; }
  .screen { flex: 1; min-height: 0; padding: 8px 6px 4px 10px; }
  .keys { flex: none; display: none; gap: 6px; padding: 8px; overflow-x: auto; border-top: 1px solid rgba(255,255,255,.08); }
  .keys button { flex: none; min-width: 48px; height: 44px; border: 0; border-radius: 8px; background: rgba(255,255,255,.1); color: #e6e8eb; }
  .note { background: #fff; border-radius: 12px; box-shadow: 0 0 0 1px var(--line); padding: 18px; color: var(--muted); line-height: 1.5; }
  code { background: rgba(0,0,0,.06); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
  .empty { color: var(--muted); text-align: center; padding: 32px 0; }
  @media (max-width: 767px), (pointer: coarse) { .keys { display: flex; } .term { height: calc(100vh - 380px); } }
</style>
