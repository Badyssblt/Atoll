<script>
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { CRON_HELP, SCHEDULE_PRESETS, lastText } from '../lib/procs.js'

  let d = $state(null)
  let edit = $state(null)      // tâche en cours d'édition
  let hist = $state(null)      // { task, runs }
  let ask = $state(null)       // { task, what: 'delete' | 'run' }
  let dlg = $state(), form = $state(), log = $state()

  async function api(url, method = 'GET', body) {
    try {
      const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      const j = await r.json().catch(() => ({}))
      return r.ok ? j : { error: j.detail ?? 'Refusé' }
    } catch { return { error: 'Le serveur ne répond pas.' } }
  }
  async function load() { const j = await api('/api/hostsvc/tasks'); if (!j.error) d = j }
  onMount(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t) })

  async function save() {
    const j = await api('/api/hostsvc/tasks', 'PUT', edit)
    if (j.error) return store.toast(j.error, 'err')
    form.close(); store.toast('Tâche enregistrée'); load()
  }
  async function confirmed() {
    const { task, what } = ask
    dlg.close()
    const j = await api(what === 'delete' ? `/api/hostsvc/tasks/${task.id}` : `/api/hostsvc/tasks/${task.id}/run`, what === 'delete' ? 'DELETE' : 'POST', { confirm: true })
    store.toast(j.error ?? (what === 'delete' ? 'Tâche supprimée' : 'Tâche lancée'), j.error ? 'err' : undefined)
    load()
  }
  async function history(task) {
    const j = await api(`/api/hostsvc/tasks/${task.id}/history`)
    if (j.error) return store.toast(j.error, 'err')
    hist = { task, runs: j.runs }
    log.showModal()
  }
  const open = (t) => { edit = t ? { ...t } : { name: '', schedule: '0 3 * * *', command: '', enabled: true }; form.showModal() }
  const admin = $derived(!session.enabled || session.admin)
  const off = $derived(store.readOnly || !admin || !d?.enabled)
  const when = (ts) => new Date(ts * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
</script>

{#if d}
  <section>
    <div class="top"><h3>Tâches planifiées</h3><button class="btn" disabled={off} onclick={() => open()}>Nouvelle tâche</button></div>
    {#if !d.enabled}
      <p class="muted">Désactivées sur ce serveur (un administrateur d'Atoll pourrait y exécuter des commandes). Pour les activer, crée le fichier à la main sur le serveur :
        <span class="mono">touch ~/.config/atoll/allow-tasks</span></p>
    {:else if !d.tasks.length}
      <p class="muted">Aucune tâche. Une tâche lance une commande à heure fixe et garde le résultat des 20 dernières exécutions.</p>
    {:else}
      <table>
        <thead><tr><th>Tâche</th><th>Dernier résultat</th><th class="nx">Prochaine</th><th class="act"></th></tr></thead>
        <tbody>
          {#each d.tasks as t (t.id)}
            <tr class:dim={!t.enabled}>
              <td class="name"><span>{t.name}</span><small>{t.schedule}{t.enabled ? '' : ' · désactivée'} · {t.command}</small></td>
              <td class:bad={t.last && !t.last.ok}>{lastText(t)}</td>
              <td class="nx">{t.next ? when(t.next) : '—'}</td>
              <td class="act">
                <button class="btn" onclick={() => history(t)}>Journal</button>
                <button class="btn" disabled={off || t.running} onclick={() => { ask = { task: t, what: 'run' }; dlg.showModal() }}>Lancer</button>
                <button class="btn" disabled={off} onclick={() => open(t)}>Modifier</button>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </section>
{/if}

<dialog bind:this={form} class="wide" aria-labelledby="tk-title">
  {#if edit}
    <form onsubmit={(e) => { e.preventDefault(); save() }}>
      <p id="tk-title"><b>{edit.id ? 'Modifier la tâche' : 'Nouvelle tâche'}</b></p>
      <label>Nom<input bind:value={edit.name} maxlength="60" required /></label>
      <label>Horaire<input class="mono" bind:value={edit.schedule} required />
        <span class="chips">{#each SCHEDULE_PRESETS as p}<button type="button" class="chip" onclick={() => (edit.schedule = p.value)}>{p.label}</button>{/each}</span>
        <small>{CRON_HELP}</small></label>
      <label>Commande (exécutée par <span class="mono">/bin/sh</span>, dans ton dossier personnel, 1 h au plus)<textarea class="mono" rows="3" bind:value={edit.command} required></textarea></label>
      <label class="row"><input type="checkbox" bind:checked={edit.enabled} /> Activée</label>
      <footer>
        {#if edit.id}<button type="button" class="btn danger" onclick={() => { form.close(); ask = { task: edit, what: 'delete' }; dlg.showModal() }}>Supprimer</button>{/if}
        <span class="grow"></span>
        <button type="button" class="btn" onclick={() => form.close()}>Annuler</button><button class="btn primary">Enregistrer</button>
      </footer>
    </form>
  {/if}
</dialog>

<dialog bind:this={dlg} aria-labelledby="tc-title">
  {#if ask}
    <div class="msg">
      <p id="tc-title"><b>{ask.what === 'delete' ? 'Supprimer' : 'Lancer maintenant'} « {ask.task.name} » ?</b></p>
      <p>{ask.what === 'delete' ? 'La tâche et son journal sont effacés.' : 'La commande s\'exécute tout de suite sur le serveur.'}</p>
    </div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn {ask.what === 'delete' ? 'danger' : 'primary'}" onclick={confirmed}>{ask.what === 'delete' ? 'Supprimer' : 'Lancer'}</button></footer>
  {/if}
</dialog>

<dialog bind:this={log} class="wide" aria-labelledby="th-title">
  {#if hist}
    <div class="body">
      <p id="th-title"><b>Journal : {hist.task.name}</b></p>
      {#each hist.runs as r}
        <details>
          <summary class:bad={!r.ok}>{when(r.at)} · {r.ok ? 'réussie' : `échec (code ${r.code})`} · {r.secs} s{r.manual ? ' · lancée à la main' : ''}</summary>
          <pre>{r.out || '(aucune sortie)'}</pre>
        </details>
      {:else}<p class="muted">Pas encore exécutée.</p>{/each}
    </div>
    <footer><button class="btn" onclick={() => log.close()}>Fermer</button></footer>
  {/if}
</dialog>

<style>
  .top { display: flex; align-items: center; margin: 16px 2px 6px; } h3 { margin: 0; font-size: 13px; font-weight: 600; flex: 1; }
  table { width: 100%; border-collapse: collapse; background: var(--view); border: 1px solid var(--line); border-radius: var(--radius-card); table-layout: fixed; }
  th { height: 26px; padding: 0 8px; text-align: left; font-weight: 500; font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
  td { height: 44px; padding: 0 8px; border-bottom: 1px solid var(--line); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  tr:last-child td { border-bottom: 0; } tr.dim td { opacity: .55; }
  th.nx { width: 130px; } th.act { width: 230px; }
  td.name { display: flex; flex-direction: column; justify-content: center; height: 44px; }
  td.name small { color: var(--muted); font-size: 11px; overflow: hidden; text-overflow: ellipsis; }
  td.act { display: flex; gap: 6px; align-items: center; height: 44px; }
  .bad { color: var(--bad); } .muted { color: var(--muted); font-size: 12px; margin: 6px 2px; line-height: 1.45; } .mono { font-family: ui-monospace, monospace; }
  @media (max-width: 767px) { .nx { display: none; } th.act { width: 150px; } }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(320px, calc(100vw - 24px)); background: var(--view); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog.wide { width: min(520px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; } dialog footer .grow { flex: 1; }
  form, .body { display: flex; flex-direction: column; gap: 10px; padding: 18px 20px 0; }
  .body { max-height: 60vh; overflow: auto; }
  form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  form label.row { flex-direction: row; align-items: center; }
  form input:not([type=checkbox]), textarea { font: inherit; font-size: 13px; padding: 5px 8px; border: 1px solid var(--frame); border-radius: 8px; background: var(--view); color: var(--text); }
  small { line-height: 1.4; } .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chip { border: 1px solid var(--frame); background: var(--soft); border-radius: 999px; padding: 2px 9px; font-size: 11px; color: var(--text); cursor: default; }
  summary { font-size: 12px; cursor: default; padding: 3px 0; } pre { margin: 4px 0 8px; padding: 8px; background: var(--soft); border-radius: 8px; font-size: 11px; white-space: pre-wrap; word-break: break-word; max-height: 220px; overflow: auto; }
</style>
