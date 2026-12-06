<script>
  import { session } from '../lib/auth.svelte.js'
  import { store } from '../lib/store.svelte.js'

  let d = $state(null)
  let err = $state('')
  let busy = $state(false)
  let appId = $state('')
  let port = $state(0)
  let understood = $state(false)
  let dlg = $state()
  let copied = $state('')

  const admin = $derived(!session.enabled || session.admin)
  const st = $derived(d?.state)
  const funnel = $derived(st?.funnel ?? [])
  const freePorts = $derived((d?.ports ?? []).filter((p) => !funnel.some((f) => f.port === p)))
  const ready = $derived(d?.available && !d.read_only && admin)
  const chosen = $derived(d?.apps.find((a) => a.id === appId))
  const nameOf = (target) => d?.apps.find((a) => a.web_port === target)?.name ?? (target ? `port ${target}` : 'inconnue')

  async function load(rescan = false) {
    err = ''
    try {
      let r = await fetch('/api/expose')
      if (r.status === 403) { d = null; return }
      if (!r.ok) throw new Error('Lecture impossible.')
      d = await r.json()
      if (rescan && d.available) {
        r = await fetch('/api/expose/scan', { method: 'POST' })
        const j = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Le service ne répond pas.')
        d = { ...d, state: j }
      }
      if (!appId || !d.apps.some((a) => a.id === appId)) appId = d.apps[0]?.id ?? ''
    } catch (e) { err = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message }
  }
  $effect(() => { session.role; load(true) })
  $effect(() => { if (!freePorts.includes(port)) port = freePorts[0] ?? 0 })

  async function send(path, body, ok) {
    busy = true; err = ''
    try {
      const r = await fetch(`/api/expose${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Requête refusée.')
      d = { ...d, state: j }
      if (j.ok) store.toast(ok(j)); else err = j.message
    } catch (e) { err = e.message } finally { busy = false }
  }
  const publish = async () => { await send('', { app: appId, port, confirm: true }, (j) => j.message); dlg.close(); understood = false }
  const retire = (p) => send('/off', { port: p }, () => 'Publication retirée')
  async function copy(t) { try { await navigator.clipboard.writeText(t); copied = t; setTimeout(() => (copied = ''), 1500) } catch { /* refusé */ } }
</script>

{#if d && admin}
  <section>
    <h2>Exposer sur Internet</h2>
    {#if !d.available}
      <p class="hint">Le service n'est pas installé sur le serveur : relance la commande d'installation d'Atoll.</p>
    {:else}
      <p class="hint">Publie une app installée sur une adresse <b>https://…ts.net</b> ouverte à tout Internet, avec Tailscale Funnel. Il faut avoir activé HTTPS et Funnel dans la console Tailscale.</p>
      {#if err}<p class="err" role="alert">{err}</p>{/if}
      {#if funnel.length}
        <table>
          <caption>Apps publiées</caption>
          <tbody>
            {#each funnel as f (f.port)}
              <tr>
                <td>{nameOf(f.target)}</td>
                <td><a href={f.url} target="_blank" rel="noopener noreferrer">{f.url}</a></td>
                <td class="act"><button class="btn" onclick={() => copy(f.url)}>{copied === f.url ? 'Copié' : 'Copier'}</button>
                  <button class="btn" disabled={!ready || busy} onclick={() => retire(f.port)}>Retirer</button></td>
              </tr>
            {/each}
          </tbody>
        </table>
      {:else}<p class="hint">Aucune app n'est publiée.</p>{/if}
      {#if d.apps.length && freePorts.length}
        <div class="form">
          <select bind:value={appId} aria-label="App à publier" disabled={!ready}>{#each d.apps as a (a.id)}<option value={a.id}>{a.name}</option>{/each}</select>
          <select bind:value={port} aria-label="Port public" disabled={!ready}>{#each freePorts as p}<option value={p}>port {p}</option>{/each}</select>
          <button class="btn" disabled={!ready || busy || !appId} onclick={() => { understood = false; err = ''; dlg.showModal() }}>Publier…</button>
        </div>
      {:else if !d.apps.length}<p class="hint">Installe d'abord une app avec une interface web (Centre d'apps).</p>
      {:else}<p class="hint">Les deux adresses publiques possibles (ports 8443 et 10000) sont utilisées.</p>{/if}
      {#if d.read_only}<p class="hint">Mode lecture seule : les publications ne peuvent pas être modifiées.</p>{/if}
    {/if}
  </section>

  <dialog bind:this={dlg} aria-labelledby="expose-title">
    <div class="box">
      <h2 id="expose-title">Publier {chosen?.name} sur Internet ?</h2>
      <p>Toute personne qui connaît l'adresse pourra l'ouvrir, sans passer par Tailscale. <b>Atoll n'ajoute aucun mot de passe devant l'app.</b></p>
      <ul>
        <li>Ne publie que des apps qui ont leur propre connexion, avec un mot de passe solide, et tiens-les à jour.</li>
        <li>Évite d'y mettre un gestionnaire de mots de passe, des fichiers ou un outil d'administration.</li>
      </ul>
      <label class="opt"><input type="checkbox" bind:checked={understood}> Je comprends que cette app sera accessible à tout Internet.</label>
      {#if err}<p class="err" role="alert">{err}</p>{/if}
      <div class="row">
        <button class="btn" onclick={() => dlg.close()}>Annuler</button>
        <button class="btn primary" disabled={!understood || busy} onclick={publish}>{busy ? 'Publication…' : 'Publier sur Internet'}</button>
      </div>
    </div>
  </dialog>
{/if}

<style>
  section { margin-top: 22px; }
  h2 { margin: 0 0 6px; font-size: 13px; font-weight: 600; }
  .hint { margin: 4px 0 8px; color: var(--muted); font-size: 12.5px; }
  .err { color: var(--bad); margin: 6px 0; }
  table { width: 100%; border-collapse: collapse; margin: 6px 0 10px; }
  caption { text-align: left; color: var(--muted); font-size: 12px; padding-bottom: 4px; }
  td { padding: 6px 4px; border-top: .5px solid var(--line); font-size: 12.5px; overflow-wrap: anywhere; }
  .act { text-align: right; white-space: nowrap; }
  .form { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  select { height: 28px; border-radius: 999px; padding: 0 12px; border: 0; background: var(--soft); color: var(--text); }
  dialog { width: min(460px, calc(100% - 24px)); padding: 0; }
  dialog::backdrop { background: rgba(0,0,0,.25); }
  .box { padding: 18px 20px; display: flex; flex-direction: column; gap: 10px; }
  .box h2 { font-size: 15px; margin: 0; }
  .box p, .box ul { margin: 0; } .box ul { padding-left: 18px; color: var(--muted); font-size: 12.5px; line-height: 1.5; }
  .opt { display: flex; gap: 8px; align-items: baseline; }
  .row { display: flex; justify-content: flex-end; gap: 8px; }
</style>
