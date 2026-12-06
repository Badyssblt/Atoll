<script>
  // Réseau local : ports en écoute, appareils du réseau, test de débit, pare-feu. `part` choisit le bloc (le titre est dans Réglages).
  import { net as n } from '../lib/net.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { SCOPES, groupPorts, isTailscaleRule, mbit, parseRule, ruleText } from '../lib/net.js'

  let { part } = $props()
  const admin = $derived(!session.enabled || session.admin)
  const st = $derived(n.state)
  const fw = $derived(st.firewall)
  const ready = $derived(n.available && !n.readOnly && admin && !n.busy)

  // Un seul relevé par ouverture du volet : le premier bloc affiché le lance.
  $effect(() => { session.role; if (admin && part === 'ports') n.load().then((d) => { if (d?.available) n.scan() }) })
  $effect(() => { if (admin && part !== 'ports' && !n.loaded) n.load() })

  const ports = $derived(groupPorts(st.ports))
  let onlyOpen = $state(false)
  const shownPorts = $derived(onlyOpen ? ports.filter((p) => p.scope === 'all') : ports)

  const when = (t) => new Date(t * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

  async function wake(d) { const j = await n.wake(d.mac); if (j) store.toast(j.message || `Réveil envoyé à ${d.name || d.ip}`) }
  async function measure() { const j = await n.speedtest(); if (j) store.toast('Débit mesuré') }

  // Pare-feu : toute action qui peut couper un accès passe par une confirmation.
  let dlg = $state()
  let ask = $state(null)
  const confirm = (a) => { ask = a; dlg.showModal() }
  async function go() { const a = ask; dlg.close(); const j = await n.firewall(a.body); if (j) store.toast(a.done) }
  const askPower = (on) => confirm(on
    ? { title: 'Allumer le pare-feu ?', text: 'Tailscale et SSH (22) sont autorisés d’abord. Le reste en entrée est bloqué.', label: 'Allumer', body: { action: 'enable' }, done: 'Pare-feu allumé' }
    : { title: 'Éteindre le pare-feu ?', text: 'Toutes les règles cessent de s’appliquer.', label: 'Éteindre', danger: true, body: { action: 'disable' }, done: 'Pare-feu éteint' })
  const askDelete = (r) => confirm({ title: `Retirer la règle ${r.n} ?`, text: ruleText(r), label: 'Retirer', danger: true, body: { action: 'delete', n: r.n }, done: 'Règle retirée' })

  let rule = $state({ action: 'allow', port: '', proto: 'tcp', source: '' })
  let ruleError = $state('')
  function addRule() {
    const p = parseRule(rule)
    ruleError = p.error ?? ''
    if (p.error) return
    const { action, port, proto, source } = p.body
    const what = `${port}/${proto}${source ? ` depuis ${source}` : ''}`
    if (action === 'deny') confirm({ title: `Bloquer ${what} ?`, text: '', label: 'Bloquer', danger: true, body: p.body, done: 'Règle ajoutée' })
    else n.firewall(p.body).then((j) => { if (j) { store.toast('Règle ajoutée'); rule.port = ''; rule.source = '' } })
  }
</script>

{#if admin}
  {#if n.error}<p class="err" role="alert">{n.error}</p>{/if}
  {#if n.loaded && !n.available}
    <p class="hint">Le service réseau n'est pas installé sur le serveur : relance la commande d'installation d'Atoll.</p>
  {:else if part === 'ports'}
    <div class="bar">
      <label class="check"><input type="checkbox" bind:checked={onlyOpen}><span>Seulement les ports ouverts au réseau</span></label>
      <span class="grow"></span>
      <button class="btn" disabled={!n.available || !!n.busy} onclick={() => n.scan()}>{n.busy === 'scan' ? 'Lecture…' : 'Actualiser'}</button>
    </div>
    {#if shownPorts.length}
      <table>
        <thead><tr><th>Port</th><th>Programme</th><th>Accessible depuis</th></tr></thead>
        <tbody>
          {#each shownPorts as p (p.proto + p.port + p.process)}
            <tr><td class="mono">{p.port}/{p.proto}</td><td>{p.process || '—'}</td>
                <td><span class="state {p.scope === 'all' ? 'warn' : 'ok'}">{SCOPES[p.scope]}</span></td></tr>
          {/each}
        </tbody>
      </table>
    {:else if n.loaded}<p class="hint small">{onlyOpen ? 'Aucun port ouvert au réseau.' : 'Aucun port en écoute.'}</p>{/if}

  {:else if part === 'devices'}
    <div class="bar"><span class="muted small">Appareils vus par le serveur sur son réseau</span><span class="grow"></span>
      <button class="btn" disabled={!n.available || !!n.busy} onclick={() => n.scan()}>{n.busy === 'scan' ? 'Lecture…' : 'Actualiser'}</button></div>
    {#if st.devices?.length}
      <table>
        <thead><tr><th>Appareil</th><th>Adresse</th><th>MAC</th><th></th></tr></thead>
        <tbody>
          {#each st.devices as d (d.mac)}
            <tr>
              <td><span class="state {d.reachable ? 'ok' : ''}">{d.name || d.vendor || 'Inconnu'}</span>{#if d.name && d.vendor}<small class="muted"> {d.vendor}</small>{/if}</td>
              <td class="mono">{d.ip}</td><td class="mono">{d.mac}</td>
              <td class="act"><button class="btn" disabled={!ready} onclick={() => wake(d)} title="Wake-on-LAN : l'appareil doit l'accepter (BIOS, carte réseau)">Réveiller</button></td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else if n.loaded}<p class="hint small">Aucun appareil vu pour l'instant.</p>{/if}

  {:else if part === 'speed'}
    <div class="bar">
      <button class="btn primary" disabled={!ready} onclick={measure}>{n.busy === 'speedtest' ? 'Mesure en cours (30 s)…' : 'Mesurer le débit'}</button>
    </div>
    {#if n.speed.length}
      <p class="big"><b>{mbit(n.speed[0].down)}</b> Mbit/s <small class="muted">descendant</small> · <b>{mbit(n.speed[0].up)}</b> Mbit/s <small class="muted">montant</small> · <b>{mbit(n.speed[0].ping)}</b> ms</p>
      <table>
        <thead><tr><th>Date</th><th class="num">Descendant</th><th class="num">Montant</th><th class="num">Ping</th></tr></thead>
        <tbody>
          {#each n.speed.slice(0, 10) as m (m.at)}
            <tr><td>{when(m.at)}</td><td class="num">{mbit(m.down)}</td><td class="num">{mbit(m.up)}</td><td class="num">{mbit(m.ping)} ms</td></tr>
          {/each}
        </tbody>
      </table>
    {:else if n.loaded}<p class="hint small">Aucune mesure.</p>{/if}

  {:else if part === 'firewall'}
    {#if n.loaded && fw && !fw.installed}
      <p class="hint small">ufw n'est pas installé : <span class="mono">sudo apt install ufw</span></p>
    {:else if fw}
      <div class="bar">
        <span class="state {fw.active ? 'ok' : ''}">{fw.active ? 'Allumé' : 'Éteint'}</span><span class="grow"></span>
        <button class="btn" disabled={!ready} onclick={() => askPower(!fw.active)}>{fw.active ? 'Éteindre…' : 'Allumer…'}</button>
      </div>
      {#if fw.rules.length}
        <table>
          <thead><tr><th>#</th><th>Port</th><th>Action</th><th>Source</th><th></th></tr></thead>
          <tbody>
            {#each fw.rules as r (r.n)}
              <tr><td class="num">{r.n}</td><td class="mono">{r.to}</td><td>{r.action}</td><td>{r.source}</td>
                  <td class="act"><button class="btn" disabled={!ready || isTailscaleRule(r)} onclick={() => askDelete(r)}
                       title={isTailscaleRule(r) ? 'Cette règle garde Atoll joignable' : ''}>Retirer…</button></td></tr>
            {/each}
          </tbody>
        </table>
      {:else}<p class="hint small">Aucune règle.</p>{/if}

      <form class="add" onsubmit={(e) => { e.preventDefault(); addRule() }}>
        <select class="field" bind:value={rule.action} aria-label="Action"><option value="allow">Autoriser</option><option value="deny">Bloquer</option></select>
        <input class="field port" bind:value={rule.port} inputmode="numeric" placeholder="Port" aria-label="Port">
        <select class="field" bind:value={rule.proto} aria-label="Protocole"><option value="tcp">TCP</option><option value="udp">UDP</option></select>
        <input class="field src" bind:value={rule.source} placeholder="Depuis (facultatif) 192.168.1.0/24" aria-label="Source">
        <button class="btn" disabled={!ready}>Ajouter</button>
      </form>
      {#if ruleError}<p class="err" role="alert">{ruleError}</p>{/if}
      <p class="muted small">Les ports publiés par Docker contournent ufw : ce pare-feu ne les filtre pas.</p>
    {/if}
  {/if}
{/if}

<dialog bind:this={dlg} aria-labelledby="lan-title" onclose={() => (ask = null)}>
  {#if ask}
    <div class="msg"><p id="lan-title"><b>{ask.title}</b></p>{#if ask.text}<p>{ask.text}</p>{/if}</div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn {ask.danger ? 'danger' : 'primary'}" onclick={go}>{ask.label}</button></footer>
  {/if}
</dialog>

<style>
  .bar { display: flex; align-items: center; gap: 8px; margin: 0 0 10px; }
  .grow { flex: 1; }
  .muted { color: var(--muted); } .small { font-size: 12px; line-height: 1.45; }
  .err { color: var(--bad); }
  .mono { font-family: var(--mono); font-size: 11.5px; overflow-wrap: anywhere; }
  label.check { display: flex; align-items: center; gap: 8px; font-size: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th { text-align: left; font-weight: 500; color: var(--muted); padding: 2px 6px 4px 0; }
  td { padding: 5px 6px 5px 0; border-top: .5px solid var(--line); vertical-align: middle; }
  .num { text-align: right; font-variant-numeric: tabular-nums; } td.act { text-align: right; white-space: nowrap; }
  .big { margin: 4px 0 12px; font-size: 13px; } .big b { font-size: 20px; }
  .add { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0 6px; }
  .add .port { width: 80px; } .add .src { flex: 1; min-width: 160px; }
  dialog { width: min(300px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; }
  dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); } dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
