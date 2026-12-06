<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { untrack } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import FolderPicker from '../components/FolderPicker.svelte'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { offsite } from '../lib/offsite.svelte.js'
  import { offsiteView, configBody, configForm } from '../lib/offsite.js'
  import { postJson } from '../lib/files.js'
  import { formatSize } from '../lib/format.js'
  import { describeSchedule, statusOf, whenText, durationText, jobBody, formFromJob, validateForm, WEEKDAYS } from '../lib/backups.js'

  let jobs = $state([])
  let loaded = $state(false)
  let error = $state('')
  let selId = $state(null)
  let runs = $state([])
  let form = $state(null)      // formulaire de création / édition : { id?, ...champs }
  let formError = $state('')
  let picking = $state(null)   // 'source' | 'dest' | { restore: run }
  let confirmDel = $state(null) // { kind: 'job' | 'run', item }
  let busy = $state(false)
  let dlg = $state()
  let dlgConfirm = $state()

  const canEdit = $derived(!session.enabled || session.admin)
  const sel = $derived(jobs.find((j) => j.id === selId) ?? null)
  useMenus(() => [
    { label: 'Sauvegarde', items: [
      { label: 'Nouvelle sauvegarde…', run: () => openForm(), disabled: !!error },
      { label: 'Modifier…', run: () => openForm(sel), disabled: !sel },
      { label: 'Sauvegarder maintenant', run: () => runNow(sel), disabled: !sel },
      '-',
      { label: 'Actualiser', run: refresh },
    ] },
  ])
  const errText = (e) => (e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message)

  async function refresh() {
    try {
      const r = await fetch('/api/backups')
      if (!r.ok) throw new Error(r.status === 403 ? 'Réservé à l’administrateur.' : 'Lecture impossible.')
      jobs = (await r.json()).jobs
      error = ''
      if (selId && !jobs.some((j) => j.id === selId)) selId = null
      if (!selId && jobs.length) selId = jobs[0].id
    } catch (e) { error = errText(e) } finally { loaded = true }
  }
  async function loadRuns() {
    if (!selId) { runs = []; return }
    try {
      const r = await fetch(`/api/backups/${selId}/runs`)
      if (r.ok) runs = (await r.json()).runs
    } catch { /* la liste précédente reste affichée */ }
  }
  // Interrogation régulière (pas de flux temps réel : /api/live n'est pas lié à la session).
  // Plus rapide tant qu'une sauvegarde tourne. `untrack` : lire `jobs` ne doit pas relancer l'effet.
  $effect(() => {
    session.role
    let stop = false, timer
    const loop = async () => {
      await untrack(() => Promise.all([refresh(), loadRuns()]))
      if (!stop) timer = setTimeout(loop, untrack(() => jobs.some((j) => j.running)) ? 1500 : 5000)
    }
    loop()
    return () => { stop = true; clearTimeout(timer) }
  })
  $effect(() => { selId; session.role; runs = []; loadRuns() })

  function openForm(job = null) {
    form = job ? { id: job.id, ...formFromJob(job) } : { name: '', sources: [], dest: '', kind: 'daily', time: '03:00', weekday: 0, keep: 7, enabled: true }
    formError = ''
    picking = null
    dlg.showModal()
  }
  const closeForm = () => { dlg.close(); form = null; picking = null }
  async function save(ev) {
    ev.preventDefault()
    formError = validateForm(form)
    if (formError) return
    busy = true
    try {
      const body = jobBody(form)
      const r = await fetch(form.id ? `/api/backups/${form.id}` : '/api/backups', {
        method: form.id ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Enregistrement refusé.')
      store.toast(form.id ? 'Sauvegarde modifiée' : 'Sauvegarde créée')
      if (!form.id) selId = j.id
      closeForm()
      await Promise.all([refresh(), loadRuns()])
    } catch (e) { formError = errText(e) } finally { busy = false }
  }
  async function runNow(job) {
    try {
      await postJson(`/api/backups/${job.id}/run`, {})
      store.toast(`« ${job.name} » démarrée`)
      await Promise.all([refresh(), loadRuns()])
    } catch (e) { store.toast(errText(e), 'err') }
  }
  async function restore(run, dest) {
    picking = null
    try {
      const r = await postJson(`/api/backups/runs/${run.id}/restore`, { dest })
      store.toast(`Restauré dans /${r.path} (${r.files} fichier${r.files > 1 ? 's' : ''})`)
    } catch (e) { store.toast(`Restauration impossible : ${errText(e)}`, 'err') }
  }
  function ask(kind, item) { confirmDel = { kind, item, error: '' }; dlgConfirm.showModal() }
  const closeConfirm = () => { dlgConfirm.close(); confirmDel = null }
  async function doDelete() {
    const { kind, item } = confirmDel
    busy = true
    try {
      const url = kind === 'job' ? `/api/backups/${item.id}?confirm=true` : `/api/backups/runs/${item.id}?confirm=true`
      const r = await fetch(url, { method: 'DELETE' })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'Suppression refusée.')
      store.toast(kind === 'job' ? 'Sauvegarde supprimée (les archives restent sur le disque)' : 'Archive supprimée')
      closeConfirm()
      await refresh(); await loadRuns()
    } catch (e) { confirmDel.error = errText(e) } finally { busy = false }
  }
  const addSource = (p) => { if (!form.sources.includes(p)) form.sources = [...form.sources, p]; picking = null }
  const label = (p) => '/' + p

  const off = $derived(offsiteView(offsite.data))
  let offBusy = $state(false)
  $effect(() => { session.role; offsite.load() })
  let offForm = $state(null)   // { repo, password, env, paths, hasPassword }
  let offError = $state('')
  let offDlg = $state()
  const openOff = () => { offForm = configForm(offsite.data); offError = ''; offDlg.showModal() }
  const closeOff = () => { offDlg.close(); offForm = null }
  async function offSave(ev) {
    ev.preventDefault()
    const c = configBody(offForm)
    if (c.error) { offError = c.error; return }
    busy = true; offError = ''
    try { await offsite.save(c.body); store.toast('Copie hors site enregistrée'); closeOff() } catch (e) { offError = errText(e) } finally { busy = false }
  }
  async function offRun() {
    offBusy = true
    try { await offsite.run() } catch (e) { store.toast(e.message, 'err') } finally { offBusy = false }
  }
</script>

<div class="bk">
  <aside class="side" aria-label="Sauvegardes">
    <div class="head"><h3>Sauvegardes</h3>
      {#if canEdit}<button class="tool" onclick={() => openForm()} aria-label="Nouvelle sauvegarde" title="Nouvelle sauvegarde">+</button>{/if}
    </div>
    {#each jobs as j (j.id)}
      <button class="job" class:on={j.id === selId} onclick={() => (selId = j.id)}>
        <span class="dot {j.running ? 'warn' : statusOf(j.last?.status).tone}" aria-hidden="true"></span>
        <span class="jn">{j.name}{#if !j.enabled} <em>(désactivée)</em>{/if}</span>
        <span class="js">{j.running ? 'En cours…' : j.last ? whenText(j.last.started) : 'Jamais lancée'}</span>
      </button>
    {/each}
    {#if loaded && !jobs.length && !error}<p class="hint">Aucune sauvegarde. {canEdit ? 'Crée-en une avec « + ».' : ''}</p>{/if}
    {#if offsite.data}
      <div class="off">
        <h4>Hors site</h4>
        {#if off}
          <p><span class="state {off.tone}">{off.value}</span> <small>{off.sub}</small></p>
          {#if offsite.data.read_only !== true && canEdit}
            <button class="btn" disabled={offBusy || offsite.data.state.running} onclick={offRun}>Copier maintenant</button>
            <button class="btn" disabled={offsite.data.state.running} onclick={openOff}>Modifier…</button>
          {/if}
        {:else if offsite.data.available && offsite.data.read_only !== true && canEdit}
          <p><small>Non configurée.</small></p>
          <button class="btn" onclick={openOff}>Configurer…</button>
        {:else}
          <p><small>Non configurée : <code>sudo atoll offsite</code> sur le serveur.</small></p>
        {/if}
      </div>
    {/if}
  </aside>

  <section class="main">
    {#if error}<div class="banner" role="alert">{error}</div>{/if}
    {#if sel}
      <header data-drag>
        <div><h2>{sel.name}</h2><p class="sub">{describeSchedule(sel.schedule)} · garde {sel.keep} archive{sel.keep > 1 ? 's' : ''}</p></div>
        {#if canEdit}
          <div class="acts">
            <button class="btn primary" disabled={sel.running} onclick={() => runNow(sel)}>{sel.running ? 'En cours…' : 'Sauvegarder maintenant'}</button>
            <button class="btn" onclick={() => openForm(sel)}>Modifier</button>
            <button class="btn" onclick={() => ask('job', sel)}>Supprimer…</button>
          </div>
        {/if}
      </header>
      <dl class="meta">
        <dt>Sources</dt><dd>{sel.sources.map(label).join(', ')}</dd>
        <dt>Destination</dt><dd>{label(sel.dest)}</dd>
        <dt>Prochaine</dt><dd>{sel.enabled && sel.next_run ? whenText(sel.next_run) : sel.schedule.type === 'manual' ? 'Lancement manuel' : 'Désactivée'}</dd>
      </dl>
      <h3>Historique</h3>
      {#if !runs.length}<p class="hint">Aucune exécution pour l'instant.</p>{:else}
        <table>
          <thead><tr><th>Date</th><th>Résultat</th><th class="num">Taille</th><th>Archive</th><th></th></tr></thead>
          <tbody>
            {#each runs as r (r.id)}
              {@const st = statusOf(r.status)}
              <tr>
                <td>{whenText(r.started)}<small>{r.trigger}{durationText(r) ? ' · ' + durationText(r) : ''}</small></td>
                <td><span class="pill {st.tone}">{st.label}</span>{#if r.error}<small class="errt" title={r.error}>{r.error}</small>{/if}</td>
                <td class="num">{r.size != null ? formatSize(r.size) : ''}</td>
                <td class="file" title={r.file ?? ''}>{r.file ?? ''}</td>
                <td class="ra">
                  {#if canEdit && r.status === 'ok'}<button class="btn" onclick={() => (picking = { restore: r })}>Restaurer…</button>{/if}
                  {#if canEdit && r.status !== 'running'}<button class="btn" onclick={() => ask('run', r)} aria-label="Supprimer cette archive">Supprimer</button>{/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    {:else if loaded && !error}
      <div class="empty"><Icon name="box" size={28} /><p>Choisis une sauvegarde à gauche, ou crée-en une.</p></div>
    {/if}
  </section>

  {#if picking?.restore}
    <div class="sheet" role="presentation">
      <div class="card">
        <h3>Restaurer « {picking.restore.file} »</h3>
        <p class="sub">Choisis le dossier où créer le dossier « restauration-… ».</p>
        <FolderPicker start={sel?.dest ?? ''} label="Restaurer dans" oncancel={() => (picking = null)} onpick={(p) => restore(picking.restore, p)} />
      </div>
    </div>
  {/if}
</div>

<dialog bind:this={dlg} oncancel={() => { form = null; picking = null }} aria-labelledby="bk-title">
  {#if form}
    {#if picking === 'source' || picking === 'dest'}
      <div class="box">
        <h2 id="bk-title">{picking === 'source' ? 'Dossier à sauvegarder' : 'Dossier de destination'}</h2>
        <FolderPicker start={picking === 'dest' ? form.dest : ''} oncancel={() => (picking = null)} onpick={(p) => (picking === 'source' ? addSource(p) : ((form.dest = p), (picking = null)))} />
      </div>
    {:else}
      <form onsubmit={save}>
        <h2 id="bk-title">{form.id ? 'Modifier la sauvegarde' : 'Nouvelle sauvegarde'}</h2>
        <label>Nom<input class="field" bind:value={form.name} maxlength="60" autocomplete="off"></label>
        <div class="fld">Dossiers à sauvegarder
          <ul class="chips">
            {#each form.sources as s (s)}<li>{label(s)} <button type="button" aria-label="Retirer {s}" onclick={() => (form.sources = form.sources.filter((x) => x !== s))}>×</button></li>{/each}
          </ul>
          <button type="button" class="btn" onclick={() => (picking = 'source')}>Ajouter un dossier…</button>
        </div>
        <div class="fld">Destination des archives
          <div class="inl"><code>{form.dest ? label(form.dest) : 'Aucune'}</code><button type="button" class="btn" onclick={() => (picking = 'dest')}>Choisir…</button></div>
        </div>
        <div class="two">
          <label>Fréquence
            <select class="field" bind:value={form.kind}><option value="manual">Manuelle</option><option value="daily">Tous les jours</option><option value="weekly">Toutes les semaines</option></select></label>
          {#if form.kind !== 'manual'}<label>Heure<input class="field" type="time" bind:value={form.time}></label>{/if}
        </div>
        {#if form.kind === 'weekly'}<label>Jour<select class="field" bind:value={form.weekday}>{#each WEEKDAYS as d, i}<option value={i}>{d}</option>{/each}</select></label>{/if}
        <label>Archives à garder<input class="field" type="number" min="1" max="365" bind:value={form.keep}></label>
        <label class="chk"><input type="checkbox" bind:checked={form.enabled}> Activée</label>
        {#if formError}<p class="err" role="alert">{formError}</p>{/if}
        <div class="row"><button type="button" class="btn" onclick={closeForm}>Annuler</button><button class="btn primary" disabled={busy}>Enregistrer</button></div>
      </form>
    {/if}
  {/if}
</dialog>

<dialog bind:this={offDlg} oncancel={() => (offForm = null)} aria-labelledby="off-title">
  {#if offForm}
    <form onsubmit={offSave}>
      <h2 id="off-title">Copie hors site</h2>
      <label>Dépôt restic<input class="field" bind:value={offForm.repo} placeholder="sftp:user@hote:/chemin · s3:… · b2:seau:dossier · /mnt/disque" autocomplete="off" spellcheck="false"></label>
      <label>Mot de passe du dépôt<input class="field" type="password" bind:value={offForm.password} placeholder={offForm.hasPassword ? 'Inchangé' : ''} autocomplete="new-password"></label>
      <small class="note">Il chiffre les copies : sans lui, elles sont perdues. Garde-le aussi ailleurs que sur le serveur.</small>
      <label>Variables du fournisseur<textarea class="field" rows="3" bind:value={offForm.env} placeholder="B2_ACCOUNT_ID=valeur" autocomplete="off" spellcheck="false"></textarea></label>
      <label>Dossiers à copier (sur le serveur, un par ligne)<textarea class="field" rows="3" bind:value={offForm.paths} placeholder="/srv/atoll" spellcheck="false"></textarea></label>
      {#if offError}<p class="err" role="alert">{offError}</p>{/if}
      <div class="row"><button type="button" class="btn" onclick={closeOff}>Annuler</button><button class="btn primary" disabled={busy}>{busy ? 'Test du dépôt…' : 'Tester et enregistrer'}</button></div>
    </form>
  {/if}
</dialog>

<dialog class="small" bind:this={dlgConfirm} oncancel={() => (confirmDel = null)} aria-labelledby="bkc-title">
  {#if confirmDel}
    <form onsubmit={(e) => { e.preventDefault(); doDelete() }}>
      <h2 id="bkc-title">{confirmDel.kind === 'job' ? `Supprimer « ${confirmDel.item.name} » ?` : `Supprimer l'archive ${confirmDel.item.file ?? ''} ?`}</h2>
      <p class="sub">{confirmDel.kind === 'job' ? 'La planification et son historique sont supprimés. Les archives déjà créées restent sur le disque.' : 'Le fichier .zip est supprimé définitivement.'}</p>
      {#if confirmDel.error}<p class="err" role="alert">{confirmDel.error}</p>{/if}
      <div class="row"><button type="button" class="btn" onclick={closeConfirm}>Annuler</button><button class="btn danger" disabled={busy}>Supprimer</button></div>
    </form>
  {/if}
</dialog>

<style>
  .bk { display: flex; flex-direction: row; height: 100%; min-height: 0; background: var(--view); position: relative; }
  .side { width: 220px; flex: none; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); padding: 48px 8px 10px; overflow: auto; }
  .head { display: flex; align-items: center; justify-content: space-between; padding: 0 6px 6px; }
  .head h3, h3 { margin: 0; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  .tool { width: 24px; height: 24px; border: 0; border-radius: 6px; background: transparent; font-size: 18px; line-height: 1; cursor: var(--cur-hand); }
  .tool:hover { background: rgba(0,0,0,.07); }
  .job { display: grid; grid-template-columns: 10px 1fr; column-gap: 8px; width: 100%; text-align: left; border: 0; background: none; padding: 7px 8px; border-radius: 7px; cursor: var(--cur-hand); }
  .job.on { background: var(--accent); color: #fff; }
  .jn { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .jn em { font-weight: 400; opacity: .7; }
  .js { grid-column: 2; font-size: 11.5px; opacity: .7; }
  .dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; background: #b4b8be; }
  .dot.ok { background: var(--ok); } .dot.warn { background: var(--warn); } .dot.bad { background: var(--bad); }
  .main { flex: 1; min-width: 0; padding: 16px 20px; overflow: auto; }
  header { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  h2 { margin: 0; font-size: 18px; } .sub { margin: 2px 0 0; color: var(--muted); font-size: 12px; }
  .acts { display: flex; gap: 6px; align-items: flex-start; flex-wrap: wrap; }
  .meta { display: grid; grid-template-columns: 90px 1fr; gap: 4px 12px; margin: 14px 0 18px; font-size: 12.5px; }
  .meta dt { color: var(--muted); } .meta dd { margin: 0; overflow-wrap: anywhere; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12.5px; }
  th { text-align: left; font-weight: 500; color: var(--muted); padding: 4px 8px; border-bottom: .5px solid var(--line); }
  td { padding: 7px 8px; border-bottom: .5px solid var(--line); vertical-align: top; }
  td small { display: block; color: var(--muted); font-size: 11px; } .errt { color: var(--bad); max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .num { text-align: right; white-space: nowrap; } .file { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: ui-monospace, monospace; font-size: 11.5px; }
  .ra { white-space: nowrap; text-align: right; } .ra .btn { height: 24px; margin-left: 4px; }
  .pill { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11.5px; background: var(--soft); }
  .pill.ok { background: var(--tone-ok-bg); color: var(--tone-ok-fg); } .pill.bad { background: var(--tone-bad-bg); color: var(--tone-bad-fg); } .pill.warn { background: var(--tone-warn-bg); color: var(--tone-warn-fg); }
  .off { margin-top: 14px; padding: 8px 6px 0; border-top: .5px solid var(--line); } .off h4 { margin: 0 0 4px; font-size: 12px; color: var(--muted); font-weight: 600; }
  .off p { margin: 0 0 6px; } .off small { color: var(--muted); font-size: 11.5px; }
  .hint { color: var(--muted); font-size: 12px; padding: 6px; } .banner { background: var(--tone-bad-bg); color: var(--tone-bad-fg); padding: 8px 12px; border-radius: 8px; margin-bottom: 10px; }
  .empty { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; color: var(--muted); gap: 6px; }
  .sheet { position: absolute; inset: 0; background: rgba(0,0,0,.2); display: flex; align-items: center; justify-content: center; z-index: 5; }
  .card { width: min(420px, calc(100% - 24px)); background: var(--soft); border-radius: 14px; padding: 16px 18px; box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  .card h3 { text-transform: none; font-size: 14px; color: var(--text); letter-spacing: 0; overflow-wrap: anywhere; } .card .sub { margin-bottom: 10px; }
  dialog { width: min(420px, calc(100vw - 24px)); }
  dialog.small { width: min(300px, calc(100vw - 24px)); } dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog form, .box { display: flex; flex-direction: column; gap: 10px; padding: 18px 22px; }
  dialog h2 { font-size: 15px; text-align: center; overflow-wrap: anywhere; } dialog .sub { text-align: center; }
  label, .fld { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); } label .field, .fld .btn { align-self: stretch; }
  .field { height: 28px; } textarea.field { height: auto; padding: 6px 10px; resize: vertical; font: inherit; } .note { color: var(--muted); font-size: 11.5px; } .two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; } .two:has(label:only-child) { grid-template-columns: 1fr; }
  label.chk { flex-direction: row; align-items: center; gap: 6px; color: var(--text); }
  .chips { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px; }
  .chips li { background: var(--accent-soft); border-radius: 12px; padding: 2px 4px 2px 10px; font-size: 12px; color: var(--text); }
  .chips button { border: 0; background: none; cursor: var(--cur-hand); font-size: 14px; line-height: 1; }
  .inl { display: flex; gap: 8px; align-items: center; } .inl code { flex: 1; overflow-wrap: anywhere; color: var(--text); }
  .err { margin: 0; color: #d1343b; font-size: 12px; text-align: center; }
  .row { display: flex; gap: 8px; } .row .btn { flex: 1; height: 28px; }
</style>
