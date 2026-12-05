<script>
  import FolderPicker from '../components/FolderPicker.svelte'
  import { session } from '../lib/auth.svelte.js'
  import { suggestName, validateShare, validateUser, accessText, STATES } from '../lib/netshare.js'

  let { props = {} } = $props()
  let d = $state(null)
  let handled = null
  let error = $state('')
  let form = $state(null)      // partage en cours de création / édition
  let picking = $state(false)
  let formError = $state('')
  let acct = $state({ name: '', password: '' })
  let acctError = $state('')
  let confirm = $state(null)   // { kind: 'share' | 'user', name }
  let copied = $state('')
  let busy = $state(false)
  let dlg = $state()

  const canEdit = $derived(!session.enabled || session.admin)
  const ready = $derived(d?.enabled && !d.read_only && canEdit)
  const state = $derived(d?.job?.state === 'applying' ? { label: d.job.step || 'Application…', tone: 'warn' } : STATES[d?.state] ?? STATES.absent)
  const errText = (e) => (e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message)

  async function refresh() {
    try {
      const r = await fetch('/api/netshare')
      if (r.status === 403) throw new Error("Réservé à l'administrateur : connecte-toi pour gérer les partages.")
      if (!r.ok) throw new Error('Impossible de lire les partages.')
      d = await r.json()
      error = ''
    } catch (e) { error = errText(e) }
  }
  // Attention : un effet qui appelle refresh() ET lit `d` se relance à chaque réponse (boucle sans fin, ~20 requêtes/s vers Docker).
  // Le premier ne lit rien de réactif ; le second ne dépend que du booléen « travail en cours ».
  const fast = $derived(!!d?.job)
  $effect(() => { refresh() })
  $effect(() => {
    const t = setInterval(refresh, fast ? 1500 : 6000)
    return () => clearInterval(t)
  })

  async function call(method, path, body) {
    const r = await fetch(`/api/netshare/${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée par le serveur.')
    await refresh()
  }

  function openForm(s) {
    formError = ''
    picking = false
    form = s ? { ...s, users: [...s.users], edit: true } : { name: '', path: '', writable: false, guest: false, users: d.users.length === 1 ? [...d.users] : [] }
    dlg.showModal()
  }
  const closeForm = () => { form = null; dlg.close() }

  // Clic droit sur un dossier dans Fichiers › « Partager sur le réseau… » : le formulaire s'ouvre avec ce dossier.
  $effect(() => {
    if (!props.share || !d || !dlg || props === handled) return
    handled = props
    if (ready) { openForm(null); form.path = props.share; form.name = suggestName(props.share) }
  })

  async function saveShare(e) {
    e.preventDefault()
    formError = validateShare(form)
    if (formError) return
    busy = true
    try {
      await call('PUT', 'shares', { name: form.name, path: form.path, writable: form.writable, guest: form.guest, users: form.users })
      closeForm()
    } catch (err) { formError = errText(err) } finally { busy = false }
  }

  async function addUser(e) {
    e.preventDefault()
    acctError = validateUser(acct.name, acct.password)
    if (acctError) return
    try { await call('PUT', 'users', acct); acct = { name: '', password: '' } } catch (err) { acctError = errText(err) }
  }

  async function doConfirm() {
    const c = confirm
    try {
      await call('DELETE', c.kind === 'share' ? `shares/${c.name}` : `users/${c.name}`, { confirm: true })
      confirm = null
    } catch (err) { c.error = errText(err) }
  }

  async function setLan(on) {
    try { await call('PUT', 'lan', { lan: on }) } catch (err) { error = errText(err) }
  }

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); copied = text; setTimeout(() => (copied = ''), 1500) } catch { /* presse-papiers refusé */ }
  }

  function pick(p) {
    form.path = '/' + p.replace(/^\/+/, '')
    if (!form.name) form.name = suggestName(form.path)
    picking = false
  }
</script>

<div class="app np">
  <div class="toolbar" data-drag>
    <b class="ttl">Partages réseau</b>
    {#if d}<span class="pill {state.tone}"><i></i>{state.label}</span>{/if}
    <span class="grow"></span>
    <button class="btn primary" disabled={!ready} onclick={() => openForm(null)}>Nouveau partage</button>
  </div>

  <div class="view body">
    {#if error}<p class="banner" role="alert">{error}</p>{/if}
    {#if d && !d.enabled}
      <p class="banner">Les partages réseau ont besoin que le disque du serveur soit monté dans Atoll (Réglages) et que Tailscale soit configuré.</p>
    {:else if d?.read_only}
      <p class="banner">Mode lecture seule : les partages ne peuvent pas être modifiés.</p>
    {/if}
    {#if d?.job?.state === 'error'}<p class="banner" role="alert">Le partage n'a pas pu être appliqué : {d.job.error}
      <button class="btn" onclick={() => call('POST', 'apply')}>Réessayer</button></p>{/if}

    <section>
      <h2>Dossiers partagés</h2>
      {#each d?.shares ?? [] as s (s.name)}
        <article class="card">
          <header>
            <div><b>{s.name}</b><small>{s.path}</small></div>
            <span class="acc">{accessText(s)}</span>
          </header>
          <div class="addr">
            <button class="copy" onclick={() => copy(s.windows)} title="Copier l'adresse Windows"><span>Windows</span><code>{s.windows}</code><em>{copied === s.windows ? 'Copié' : 'Copier'}</em></button>
            <button class="copy" onclick={() => copy(s.mac)} title="Copier l'adresse Mac"><span>Mac · Linux</span><code>{s.mac}</code><em>{copied === s.mac ? 'Copié' : 'Copier'}</em></button>
          </div>
          {#if ready}
            <footer>
              <button class="btn" onclick={() => openForm(s)}>Modifier</button>
              <button class="btn" onclick={() => (confirm = { kind: 'share', name: s.name })}>Ne plus partager</button>
            </footer>
          {/if}
        </article>
      {:else}
        <p class="empty">Aucun dossier partagé. Crée un compte ci-dessous, puis « Nouveau partage ».</p>
      {/each}
    </section>

    <section>
      <h2>Comptes</h2>
      <p class="sub">Les comptes servent à se connecter aux partages depuis un ordinateur ou un téléphone. Ils n'ont aucun accès au reste du serveur.</p>
      <ul class="users">
        {#each d?.users ?? [] as u (u)}
          <li><span>{u}</span>
            {#if ready}
              <button class="btn" onclick={() => { acct = { name: u, password: '' }; acctError = '' }}>Changer le mot de passe</button>
              <button class="btn" onclick={() => (confirm = { kind: 'user', name: u })}>Supprimer</button>
            {/if}
          </li>
        {/each}
      </ul>
      {#if ready}
        <form class="add" onsubmit={addUser}>
          <input class="field" bind:value={acct.name} placeholder="nom (ex. alice)" aria-label="Nom du compte" autocomplete="off" spellcheck="false">
          <input class="field" type="password" bind:value={acct.password} placeholder="mot de passe (8 caractères min.)" aria-label="Mot de passe" autocomplete="new-password">
          <button class="btn primary">{d?.users.includes(acct.name) ? 'Changer' : 'Créer'}</button>
        </form>
        {#if acctError}<p class="err" role="alert">{acctError}</p>{/if}
      {/if}
    </section>

    <section>
      <h2>Qui peut se connecter</h2>
      <label class="lan">
        <input type="checkbox" checked={d?.lan ?? false} disabled={!ready} onchange={(e) => setLan(e.currentTarget.checked)}>
        <span><b>Ouvrir aussi au réseau local</b>
          <small>{d?.lan ? 'Tous les appareils de ton réseau (Wi-Fi, box) peuvent tenter de se connecter, avec un compte.' : `Seulement les appareils de ton tailnet (VPN), sur ${d?.bind_ip ?? 'l\'IP Tailscale'}.`}</small></span>
      </label>
    </section>

    <section>
      <h2>Se connecter</h2>
      <ul class="help">
        <li><b>Windows</b> : Explorateur de fichiers › clic droit sur « Ce PC » › Connecter un lecteur réseau › colle l'adresse <code>\\…</code>, coche « Se connecter avec d'autres informations d'identification ».</li>
        <li><b>Mac</b> : Finder › Aller › Se connecter au serveur (⌘K) › colle l'adresse <code>smb://…</code>.</li>
        <li><b>iPhone / Android</b> : app Fichiers › Se connecter au serveur, ou une app comme Solid Explorer, avec l'adresse <code>smb://…</code>.</li>
      </ul>
      {#if d}<p class="sub">Une adresse avec l'IP Tailscale ne marche que si le VPN est actif sur l'appareil.</p>{/if}
    </section>
  </div>
</div>

<dialog bind:this={dlg} oncancel={() => (form = null)} aria-labelledby="np-title">
  {#if form}
    {#if picking}
      <div class="box">
        <h2 id="np-title">Dossier à partager</h2>
        <FolderPicker oncancel={() => (picking = false)} onpick={pick} />
      </div>
    {:else}
      <form onsubmit={saveShare}>
        <h2 id="np-title">{form.edit ? 'Modifier le partage' : 'Nouveau partage'}</h2>
        <div class="fld">Dossier
          <div class="pathrow"><code>{form.path || 'Aucun dossier choisi'}</code>
            <button type="button" class="btn" onclick={() => (picking = true)}>Choisir…</button></div>
        </div>
        <label class="fld">Nom du partage<input class="field" bind:value={form.name} maxlength="31" autocomplete="off" spellcheck="false"></label>
        <fieldset>
          <legend>Accès</legend>
          <label class="opt"><input type="radio" name="mode" checked={!form.guest} onchange={() => (form.guest = false)}> Comptes <small>mot de passe demandé</small></label>
          <label class="opt"><input type="radio" name="mode" checked={form.guest} onchange={() => (form.guest = true)}> Tout le monde <small>sans mot de passe, lecture seule</small></label>
        </fieldset>
        {#if !form.guest}
          <fieldset>
            <legend>Comptes autorisés</legend>
            {#each d.users as u (u)}
              <label class="opt"><input type="checkbox" checked={form.users.includes(u)}
                onchange={(e) => (form.users = e.currentTarget.checked ? [...form.users, u] : form.users.filter((x) => x !== u))}> {u}</label>
            {:else}
              <p class="sub">Aucun compte : crée-en un d'abord, dans la fenêtre derrière.</p>
            {/each}
          </fieldset>
          <label class="opt"><input type="checkbox" bind:checked={form.writable}> Autoriser l'écriture <small>créer, modifier, supprimer des fichiers</small></label>
        {/if}
        {#if formError}<p class="err" role="alert">{formError}</p>{/if}
        <div class="row"><button type="button" class="btn" onclick={closeForm}>Annuler</button><button class="btn primary" disabled={busy}>Enregistrer</button></div>
      </form>
    {/if}
  {/if}
</dialog>

{#if confirm}
  <div class="scrim" role="presentation">
    <form class="sheet" onsubmit={(e) => { e.preventDefault(); doConfirm() }} aria-label="Confirmation">
      <h2>{confirm.kind === 'share' ? `Ne plus partager « ${confirm.name} » ?` : `Supprimer le compte « ${confirm.name} » ?`}</h2>
      <p class="sub">{confirm.kind === 'share' ? 'Le dossier et ses fichiers ne sont pas touchés ; il n\'est simplement plus accessible par le réseau.'
        : 'Il perd l\'accès à tous les partages. Un partage qui n\'aurait plus aucun compte est retiré.'} L'action est inscrite au journal d'audit.</p>
      {#if confirm.error}<p class="err" role="alert">{confirm.error}</p>{/if}
      <div class="row"><button type="button" class="btn" onclick={() => (confirm = null)}>Annuler</button><button class="btn danger">{confirm.kind === 'share' ? 'Ne plus partager' : 'Supprimer'}</button></div>
    </form>
  </div>
{/if}

<style>
  .np { position: relative; }
  .toolbar { padding-left: 90px; }
  .ttl { font-size: 14px; margin-right: 6px; }
  .grow { flex: 1; }
  .body { padding: 6px 28px 28px; background: var(--group); }
  .pill { display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border-radius: 999px; font-size: 12px; background: var(--soft); }
  .pill i { width: 7px; height: 7px; border-radius: 50%; background: var(--faint); }
  .pill.ok i { background: var(--ok); } .pill.warn i { background: var(--warn); } .pill.bad i { background: var(--bad); }
  section { margin-top: 22px; }
  h2 { margin: 0 0 8px; font-size: 13px; font-weight: 600; }
  .sub { margin: 4px 0 8px; color: var(--muted); font-size: 12.5px; }
  .banner { margin: 14px 0 0; padding: 10px 14px; border-radius: var(--radius-card); background: var(--soft); box-shadow: inset 0 0 0 .5px var(--frame); display: flex; gap: 12px; align-items: center; justify-content: space-between; }
  .empty { color: var(--muted); padding: 14px 4px; }
  .card { background: var(--view); border-radius: var(--radius-card); box-shadow: inset 0 0 0 .5px var(--frame); padding: 14px 16px; margin-bottom: 10px; }
  .card header { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; }
  .card header div { display: flex; flex-direction: column; min-width: 0; }
  .card header b { font-size: 14px; }
  .card small { color: var(--muted); overflow-wrap: anywhere; }
  .acc { color: var(--muted); font-size: 12.5px; text-align: right; }
  .addr { display: grid; gap: 6px; margin-top: 10px; }
  .copy { display: grid; grid-template-columns: 90px 1fr auto; gap: 10px; align-items: center; text-align: left; border: 0; border-radius: 10px; padding: 7px 10px; background: var(--soft); }
  .copy:hover { background: var(--accent-soft); }
  .copy span { color: var(--muted); font-size: 12px; }
  .copy code { font-family: ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12.5px; overflow-wrap: anywhere; }
  .copy em { font-style: normal; color: var(--accent); font-size: 12px; }
  footer { display: flex; gap: 6px; justify-content: flex-end; margin-top: 10px; }
  .users { list-style: none; margin: 0 0 10px; padding: 0; background: var(--view); border-radius: var(--radius-card); box-shadow: inset 0 0 0 .5px var(--frame); }
  .users li { display: flex; align-items: center; gap: 6px; padding: 8px 14px; border-top: .5px solid var(--line); }
  .users li:first-child { border-top: 0; }
  .users span { flex: 1; font-weight: 500; }
  .add { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .add .field { flex: 1; min-width: 150px; }
  .err { color: var(--bad); margin: 8px 0 0; }
  .lan { display: flex; gap: 10px; align-items: flex-start; padding: 12px 16px; background: var(--view); border-radius: var(--radius-card); box-shadow: inset 0 0 0 .5px var(--frame); }
  .lan span { display: flex; flex-direction: column; }
  .help { margin: 0; padding-left: 18px; color: var(--text); line-height: 1.6; }
  .help code { font-family: ui-monospace, Menlo, monospace; background: var(--soft); padding: 1px 5px; border-radius: 6px; }

  dialog { border: 0; padding: 0; width: min(460px, calc(100% - 24px)); color: var(--text); background: var(--glass-solid); border-radius: var(--radius-panel);
           box-shadow: var(--glass-rim), var(--glass-lift); }
  dialog::backdrop { background: rgba(0,0,0,.25); }
  dialog form, dialog .box { padding: 18px 20px; display: flex; flex-direction: column; gap: 12px; }
  dialog h2 { font-size: 15px; margin: 0; }
  .fld { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; color: var(--muted); }
  .pathrow { display: flex; gap: 8px; align-items: center; }
  .pathrow code { flex: 1; padding: 6px 10px; border-radius: 8px; background: var(--soft); color: var(--text); overflow-wrap: anywhere; font-size: 12.5px; }
  fieldset { border: 0; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  legend { padding: 0; margin-bottom: 4px; font-size: 12.5px; color: var(--muted); }
  .opt { display: flex; gap: 8px; align-items: baseline; color: var(--text); font-size: 13px; }
  .opt small { color: var(--muted); }
  .row { display: flex; justify-content: flex-end; gap: 8px; margin-top: 4px; }
  .scrim { position: absolute; inset: 0; z-index: 5; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,.25); border-radius: var(--radius); }
  .sheet { width: min(420px, calc(100% - 24px)); padding: 18px 20px; display: flex; flex-direction: column; gap: 10px; border-radius: var(--radius-panel);
           background: var(--glass-solid); box-shadow: var(--glass-rim), var(--glass-lift); }
  .sheet h2 { margin: 0; font-size: 15px; }
</style>
