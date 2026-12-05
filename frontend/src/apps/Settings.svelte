<script>
  import { session } from '../lib/auth.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { update } from '../lib/update.svelte.js'
  import TailnetAccess from '../components/TailnetAccess.svelte'
  const loadSecurity = () => import('../components/SecurityPanel.svelte')
  const loadUpdates = () => import('../components/SystemUpdates.svelte')   // à la demande : garde le JS au démarrage sous 300 Ko
  import { timezones, hookSnippet, MIN_PASSWORD } from '../lib/settings.js'

  let values = $state(null)    // valeurs effectives { trash_days, timezone, host_write }
  let info = $state(null)      // état du serveur (lecture seule)
  let sys = $state(null)       // version d'Atoll, mise à jour disponible, état de l'OS
  let draft = $state({})
  let error = $state('')
  let busy = $state(false)
  let pw = $state({ old: '', next: '', again: '', error: '', busy: false })
  const tz = timezones()
  const allowed = $derived(!session.enabled || session.admin)

  async function load() {
    try {
      const r = await fetch('/api/settings')
      if (!r.ok) throw new Error(r.status === 403 ? 'denied' : 'Lecture impossible.')
      const j = await r.json()
      values = j.values
      info = j.info
      fetch('/api/system').then((r) => r.json()).then((s) => (sys = s)).catch(() => {})
      draft = { ...j.values }
      error = ''
    } catch (e) { error = e.message === 'denied' ? '' : e.message }
  }
  $effect(() => { session.role; load() })

  const POWER = {
    reboot: { ask: 'Redémarrer le serveur ?', go: 'Redémarrer', body: 'Atoll et tes services seront indisponibles quelques minutes, puis reviendront tout seuls.', done: 'Le serveur redémarre…' },
    poweroff: { ask: 'Éteindre le serveur ?', go: 'Éteindre', body: 'Le serveur ne pourra pas être rallumé depuis Atoll : il faudra l’allumer sur place.', done: 'Le serveur s’éteint…' },
  }
  let powerAsk = $state(null)  // 'reboot' | 'poweroff' en attente de confirmation
  let powerDlg = $state()
  async function power() {
    const action = powerAsk
    powerDlg.close()
    try {
      const r = await fetch('/api/system/power', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, confirm: true }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Demande refusée par le serveur.')
      store.toast(POWER[action].done)
    } catch (e) { store.toast(e.message, 'err') }
  }

  const dirty = $derived(values && Object.keys(values).some((k) => values[k] !== draft[k]))
  async function save() {
    busy = true
    try {
      const changed = Object.fromEntries(Object.keys(values).filter((k) => values[k] !== draft[k]).map((k) => [k, k === 'trash_days' ? Number(draft[k]) : draft[k]]))
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: changed }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Enregistrement refusé.')
      values = j.values
      draft = { ...j.values }
      store.toast('Réglages enregistrés')
    } catch (e) { store.toast(e.message, 'err') } finally { busy = false }
  }

  async function changePassword(e) {
    e.preventDefault()
    pw.error = ''
    if (pw.next.length < MIN_PASSWORD) return (pw.error = `Mot de passe : ${MIN_PASSWORD} caractères au minimum.`)
    if (pw.next !== pw.again) return (pw.error = 'Les deux mots de passe ne sont pas identiques.')
    pw.busy = true
    try {
      const r = await fetch('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ old: pw.old, new: pw.next }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Changement refusé.')
      pw = { old: '', next: '', again: '', error: '', busy: false }
      store.toast('Mot de passe modifié (les autres appareils doivent se reconnecter)')
    } catch (err) { pw.error = err.message; pw.busy = false }
  }
  const snippet = $derived(info?.hook?.configured && info.hook.token ? hookSnippet(location.origin, info.hook.token, info.install_dir) : null)
  async function copy(t) { try { await navigator.clipboard.writeText(t); store.toast('Copié') } catch { store.toast('Copie impossible dans ce navigateur', 'err') } }
  const yes = (b) => (b ? 'Actif' : 'Désactivé')
</script>

<div class="st">
  {#if !allowed}
    <div class="gate"><p>Les réglages sont réservés à l’administrateur.</p><button class="btn primary" onclick={() => (shell.login = true)}>Se connecter</button></div>
  {:else if error}<div class="banner" role="alert">{error}</div>
  {:else if !values}<p class="hint">Lecture des réglages…</p>
  {:else}
    <section>
      <h2>Général</h2>
      <label>Fuseau horaire<select class="field" bind:value={draft.timezone}>{#each (tz.all.includes(draft.timezone) ? tz.all : [draft.timezone, ...tz.all]) as z}<option value={z}>{z}</option>{/each}</select></label>
      <p class="hint">Horaires des sauvegardes planifiées.</p>
      <label>Garder la corbeille <span class="inl"><input class="field num" type="number" min="1" max="365" bind:value={draft.trash_days}> jours</span></label>
      {#if info.host_mounted}
        <label class="chk"><input type="checkbox" bind:checked={draft.host_write} disabled={!info.host_writable || info.read_only}> Autoriser l’écriture sur le disque du serveur</label>
        {#if !info.host_writable}<p class="hint">Le disque est monté en lecture seule. Pour l’autoriser : <code>atoll reconfigure --disk-write</code> sur le serveur.</p>{/if}
      {/if}
      <div class="row"><button class="btn primary" disabled={!dirty || busy} onclick={save}>Enregistrer</button>{#if dirty}<button class="btn" onclick={() => (draft = { ...values })}>Annuler</button>{/if}</div>
    </section>

    {#if session.enabled}
      <section>
        <h2>Compte</h2>
        <p>Connecté en tant que <b>{session.user}</b>. <button class="link" onclick={() => session.logout()}>Se déconnecter</button></p>
        {#if info.env_password}
          <p class="hint">Le mot de passe est défini par <code>ADMIN_PASSWORD</code> : modifie-le dans la configuration du serveur.</p>
        {:else}
          <form onsubmit={changePassword}>
            <label>Mot de passe actuel<input class="field" type="password" bind:value={pw.old} autocomplete="current-password"></label>
            <label>Nouveau mot de passe<input class="field" type="password" bind:value={pw.next} autocomplete="new-password"></label>
            <label>Confirmer<input class="field" type="password" bind:value={pw.again} autocomplete="new-password"></label>
            {#if pw.error}<p class="err" role="alert">{pw.error}</p>{/if}
            <div class="row"><button class="btn" disabled={pw.busy || !pw.old || !pw.next}>Changer le mot de passe</button></div>
          </form>
        {/if}
        {#if session.admin}{#await loadSecurity() then m}<m.default />{/await}{/if}
      </section>
    {/if}

    {#if snippet}
      <section>
        <h2>Claude Code</h2>
        <p class="hint">Pour recevoir les demandes de permission dans Atoll. Sur le serveur, dans le terminal qui lance Claude Code :</p>
        <pre>{snippet.env}</pre><button class="btn" onclick={() => copy(snippet.env)}>Copier</button>
        <p class="hint">Puis dans <code>~/.claude/settings.json</code> :</p>
        <pre>{snippet.json}</pre><button class="btn" onclick={() => copy(snippet.json)}>Copier</button>
      </section>
    {/if}

    {#if allowed}<TailnetAccess />{/if}

    <section>
      <h2>Serveur</h2>
      <dl>
        {#if sys}
          <dt>Version d’Atoll</dt>
          <dd>{update.info?.version ?? sys.version}{#if (update.info ?? sys).update_available} · <b>{(update.info ?? sys).latest} disponible</b>{#if sys.power && !update.card} <button class="btn" onclick={() => update.ask()}>Mettre à jour…</button>{:else if !sys.power} : lance <code>atoll update</code> sur le serveur{/if}{:else if (update.info ?? sys).update_available === false} · à jour{/if}</dd>
          {#if sys.os}
            <dt>Système</dt>
            <dd>{sys.os}{#if sys.os_updates != null} · {sys.os_updates} mise{sys.os_updates > 1 ? 's' : ''} à jour en attente{/if}{#if sys.reboot_required} · <b>redémarrage requis</b>{/if}</dd>
          {/if}
        {/if}
        <dt>Connexion administrateur</dt><dd>{yes(info.login)}</dd>
        <dt>Disque de l’hôte</dt><dd>{info.host_mounted ? (info.host_writable ? 'Monté en lecture-écriture' : 'Monté en lecture seule') : 'Non monté (dossier partagé seulement)'}</dd>
        <dt>Terminal (tmux)</dt><dd>{yes(info.terminal)}</dd>
        <dt>Claude Code</dt><dd>{yes(info.claude)}{info.claude && !info.hook.configured ? ' · sans jeton de permission' : ''}</dd>
        <dt>Centre d’apps</dt><dd>{yes(info.store)}</dd>
        <dt>Mode lecture seule</dt><dd>{info.read_only ? 'Oui : aucune action possible' : 'Non'}</dd>
      </dl>
      {#if sys?.power}
        <div class="row">
          <button class="btn" onclick={() => { powerAsk = 'reboot'; powerDlg.showModal() }}>Redémarrer le serveur…</button>
          <button class="btn danger" onclick={() => { powerAsk = 'poweroff'; powerDlg.showModal() }}>Éteindre le serveur…</button>
        </div>
      {:else if sys && !info.read_only}
        <p class="hint">Redémarrer et éteindre le serveur depuis Atoll : relance la commande d’installation sur le serveur pour l’activer.</p>
      {/if}
      <p class="hint">Les montages, les ports et l’accès à Docker ne se changent pas depuis l’app (elle ne peut pas élargir ses propres droits) : utilise la commande <code>atoll</code> sur le serveur (<code>atoll status</code>, <code>atoll update</code>, <code>atoll reconfigure</code>).</p>
    </section>

    {#if allowed && sys?.os}
      <section>
        <h2>Mises à jour du système</h2>
        {#await loadUpdates() then m}<m.default onreboot={sys.power ? () => { powerAsk = 'reboot'; powerDlg.showModal() } : null} />{/await}
      </section>
    {/if}
  {/if}
</div>

<dialog bind:this={powerDlg} aria-labelledby="pw-title">
  {#if powerAsk}
    <div class="msg">
      <p id="pw-title"><b>{POWER[powerAsk].ask}</b></p>
      <p>{POWER[powerAsk].body}</p>
    </div>
    <footer><button class="btn" onclick={() => powerDlg.close()}>Annuler</button><button class="btn danger" onclick={power}>{POWER[powerAsk].go}</button></footer>
  {/if}
</dialog>

<style>
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(320px, calc(100vw - 24px)); background: rgba(246,246,246,.98); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog .msg p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog .msg b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
  .st { height: 100%; overflow: auto; padding: 14px 22px 22px; background: var(--view); }
  section { max-width: 600px; padding: 12px 0 14px; border-bottom: .5px solid var(--line); display: flex; flex-direction: column; gap: 8px; align-items: flex-start; } section:last-child { border: 0; }
  h2 { margin: 0 0 2px; font-size: 14px; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); align-self: stretch; } label .field { height: 28px; color: var(--text); }
  .num { width: 80px; } .inl { display: flex; gap: 8px; align-items: center; color: var(--text); }
  label.chk { flex-direction: row; align-items: center; gap: 8px; color: var(--text); font-size: 13px; }
  .hint { margin: 0; padding: 0; font-size: 12px; color: var(--muted); line-height: 1.45; } p { margin: 0; }
  code, pre { font-family: ui-monospace, monospace; font-size: 11.5px; } pre { background: var(--soft); padding: 8px; border-radius: 6px; overflow: auto; margin: 0; align-self: stretch; }
  form { display: flex; flex-direction: column; gap: 8px; align-self: stretch; max-width: 320px; }
  .row { display: flex; gap: 8px; } .err { margin: 0; color: #d1343b; font-size: 12px; }
  dl { display: grid; grid-template-columns: 190px 1fr; gap: 5px 12px; margin: 0; font-size: 12.5px; align-self: stretch; } dt { color: var(--muted); } dd { margin: 0; }
  .link { border: 0; background: none; color: var(--accent); cursor: pointer; padding: 0; }
  .gate { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; height: 100%; color: var(--muted); }
  .banner { background: #fde3e4; color: #a3262b; padding: 8px 12px; border-radius: 8px; }
</style>
