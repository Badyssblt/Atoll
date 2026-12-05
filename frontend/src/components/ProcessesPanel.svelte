<script>
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { SORTS, formatAge, shownProcs } from '../lib/procs.js'
  import { formatBytes } from '../lib/format.js'

  let d = $state(null)
  let failed = $state('')
  let query = $state('')
  let sort = $state('cpu')
  let onlyMine = $state(false)
  let ask = $state(null)   // { p, sig }
  let dlg = $state()

  async function load() {
    try {
      const r = await fetch('/api/hostsvc/procs')
      if (r.ok) { d = await r.json(); failed = '' }
      else failed = r.status === 403 ? '' : (await r.json().catch(() => ({}))).detail ?? 'Illisible'
    } catch { failed = 'Le serveur ne répond pas.' }
  }
  onMount(() => {
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  })

  async function kill(p, sig) {
    dlg?.close()
    try {
      const r = await fetch(`/api/hostsvc/procs/${p.pid}/kill`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: p.token, sig, name: p.name, confirm: true }) })
      if (r.ok) store.toast(`${p.name} ${sig === 'KILL' ? 'tué' : 'arrêté'}`)
      else store.toast((await r.json().catch(() => ({}))).detail ?? 'Refusé', 'err')
    } catch { store.toast('Le serveur ne répond pas.', 'err') }
    setTimeout(load, 800)
  }
  const admin = $derived(!session.enabled || session.admin)
  const off = $derived(store.readOnly || !admin)
  const rows = $derived(shownProcs(d?.procs, { query, sort, onlyMine }))
</script>

{#if d}
  <section>
    <div class="top">
      <h3>Processus</h3>
      <input type="search" placeholder="Filtrer…" bind:value={query} aria-label="Filtrer les processus" />
      <select bind:value={sort} aria-label="Trier par">{#each Object.entries(SORTS) as [k, s]}<option value={k}>{s.label}</option>{/each}</select>
      <label><input type="checkbox" bind:checked={onlyMine} /> Les miens</label>
    </div>
    <table>
      <thead><tr><th>Processus</th><th class="num">CPU</th><th class="num">Mémoire</th><th class="num age">Depuis</th><th class="act"></th></tr></thead>
      <tbody>
        {#each rows as p (p.pid)}
          <tr>
            <td class="name"><span>{p.name}</span><small title={p.cmd}>{p.user} · {p.pid} · {p.cmd}</small></td>
            <td class="num">{p.cpu.toLocaleString('fr-FR')} %</td>
            <td class="num">{formatBytes(p.rss)}</td>
            <td class="num age">{formatAge(p.age)}</td>
            <td class="act">{#if p.killable}<button class="btn" disabled={off} title={off ? 'Réservé à l\'administrateur' : ''} onclick={() => { ask = { p }; dlg.showModal() }}>Arrêter</button>{/if}</td>
          </tr>
        {:else}
          <tr><td colspan="5" class="muted">Aucun processus ne correspond.</td></tr>
        {/each}
      </tbody>
    </table>
    <p class="muted">Atoll ne peut arrêter que les processus de l'utilisateur du serveur, pas ceux du système.</p>
  </section>
{:else if failed}
  <p class="muted">Processus indisponibles : {failed}</p>
{/if}

<dialog bind:this={dlg} aria-labelledby="pr-title">
  {#if ask}
    <div class="msg">
      <p id="pr-title"><b>Arrêter « {ask.p.name} » ({ask.p.pid}) ?</b></p>
      <p>« Arrêter » demande poliment au processus de se fermer ; « Tuer » le coupe tout de suite, sans sauvegarde.</p>
    </div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn" onclick={() => kill(ask.p, 'TERM')}>Arrêter</button><button class="btn danger" onclick={() => kill(ask.p, 'KILL')}>Tuer</button></footer>
  {/if}
</dialog>

<style>
  .top { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 16px 2px 6px; }
  h3 { margin: 0; font-size: 13px; font-weight: 600; flex: 1; }
  input[type=search], select { font: inherit; font-size: 12px; padding: 3px 8px; border: 1px solid var(--frame); border-radius: 999px; background: var(--view); color: var(--text); }
  label { font-size: 12px; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; background: var(--view); border: 1px solid var(--line); border-radius: var(--radius-card); table-layout: fixed; }
  th { height: 26px; padding: 0 8px; text-align: left; font-weight: 500; font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
  td { height: 36px; padding: 0 8px; border-bottom: 1px solid var(--line); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  tr:last-child td { border-bottom: 0; }
  th.num { width: 78px; } th.age { width: 70px; } th.act { width: 88px; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  td.name { display: flex; flex-direction: column; justify-content: center; height: 36px; }
  td.name small { color: var(--muted); font-size: 11px; overflow: hidden; text-overflow: ellipsis; }
  .muted { color: var(--muted); font-size: 12px; margin: 6px 2px; }
  @media (max-width: 767px) { .age { display: none; } }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(320px, calc(100vw - 24px)); background: var(--view); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
