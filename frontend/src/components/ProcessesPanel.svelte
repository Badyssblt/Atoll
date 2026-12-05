<script>
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { formatAge, shownProcs } from '../lib/procs.js'
  import { formatBytes } from '../lib/format.js'

  let { cpu = null, mem = null } = $props()   // totaux du serveur, affichés en tête de colonne comme le Gestionnaire des tâches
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
      <input type="search" placeholder="Rechercher un processus" bind:value={query} aria-label="Rechercher un processus" />
      <span class="segc" role="group" aria-label="Afficher">
        <button class:on={!onlyMine} onclick={() => (onlyMine = false)}>Tous</button>
        <button class:on={onlyMine} onclick={() => (onlyMine = true)}>Les miens</button>
      </span>
    </div>
    <div class="card">
      <table>
        <thead><tr>
          <th>Nom du processus</th>
          <th class="num" class:sorted={sort === 'cpu'}><button onclick={() => (sort = 'cpu')}>% CPU{#if sort === 'cpu'} <i class="ch"></i>{/if}</button></th>
          <th class="num" class:sorted={sort === 'mem'}><button onclick={() => (sort = 'mem')}>Mémoire{#if sort === 'mem'} <i class="ch"></i>{/if}</button></th>
          <th class="num age" class:sorted={sort === 'age'}><button onclick={() => (sort = 'age')}>Durée{#if sort === 'age'} <i class="ch"></i>{/if}</button></th>
          <th class="act"></th>
        </tr></thead>
        <tbody>
          {#each rows as p (p.pid)}
            <tr>
              <td class="name" title={p.cmd}><span>{p.name}</span><small>{p.user} · {p.pid}</small></td>
              <td class="num">{p.cpu.toLocaleString('fr-FR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}</td>
              <td class="num">{formatBytes(p.rss)}</td>
              <td class="num age">{formatAge(p.age)}</td>
              <td class="act">{#if p.killable}<button class="stop" disabled={off} title={off ? 'Réservé à l’administrateur' : `Arrêter ${p.name}`} aria-label="Arrêter {p.name}" onclick={() => { ask = { p }; dlg.showModal() }}>
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 2.5l7 7m0-7l-7 7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button>{/if}</td>
            </tr>
          {:else}
            <tr class="none"><td colspan="5">Aucun processus ne correspond.</td></tr>
          {/each}
        </tbody>
      </table>
    </div>
    <footer class="sum">
      <span><b>{cpu == null ? '—' : `${Math.round(cpu)} %`}</b> Processeur</span>
      <span><b>{mem == null ? '—' : `${Math.round(mem)} %`}</b> Mémoire</span>
      <span><b>{(d.procs ?? []).length}</b> processus</span>
      <small>Seuls les processus de l'utilisateur du serveur peuvent être arrêtés.</small>
    </footer>
  </section>
{:else if failed}
  <p class="none">Processus indisponibles : {failed}</p>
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
  .top { display: flex; gap: 10px; align-items: center; justify-content: space-between; margin: 0 0 12px; }
  input[type=search] { flex: 1; max-width: 280px; height: 28px; padding: 0 12px; font: inherit; font-size: 12.5px; border: 0; border-radius: 999px; color: var(--text);
                       background: color-mix(in srgb, var(--text) 7%, transparent); }
  input[type=search]::placeholder { color: var(--muted); }
  .segc { display: inline-flex; padding: 2px; border-radius: 999px; background: color-mix(in srgb, var(--text) 7%, transparent); }
  .segc button { height: 24px; padding: 0 12px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; cursor: default; }
  .segc button.on { background: var(--view); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.18), 0 0 0 .5px rgba(0,0,0,.06); }
  .card { border-top: .5px solid var(--line); }
  table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12.5px; }
  th { position: sticky; top: 0; height: 30px; padding: 0 12px; text-align: left; font-weight: 500; font-size: 11.5px; color: var(--muted); background: var(--win); border-bottom: .5px solid var(--line); }
  th button { border: 0; background: transparent; padding: 0; color: inherit; font: inherit; cursor: default; } th.sorted { color: var(--text); }
  .ch { display: inline-block; width: 0; height: 0; margin-left: 3px; vertical-align: 1px; border: 3.5px solid transparent; border-top: 5px solid currentColor; border-bottom: 0; }
  th.num { width: 84px; } th.age { width: 76px; } th.act { width: 44px; }
  td { height: 28px; padding: 0 12px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  tbody tr:nth-child(even) td { background: color-mix(in srgb, var(--text) 4%, transparent); }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  td.name small { margin-left: 8px; color: var(--muted); font-size: 11px; }
  td.act { text-align: right; padding-right: 8px; }
  .stop { width: 20px; height: 20px; display: inline-grid; place-items: center; border: 0; border-radius: 50%; color: var(--muted); background: transparent; opacity: 0; cursor: default; }
  tr:hover .stop, .stop:focus-visible { opacity: 1; } .stop:hover:not(:disabled) { background: color-mix(in srgb, var(--bad) 18%, transparent); color: var(--bad); }
  @media (hover: none) { .stop { opacity: 1; } }
  .none { padding: 18px 12px; color: var(--muted); text-align: center; font-size: 12.5px; }
  .sum { display: flex; flex-wrap: wrap; gap: 4px 22px; align-items: baseline; margin: 10px 4px 0; font-size: 12px; color: var(--muted); }
  .sum b { color: var(--text); font-size: 15px; font-weight: 500; margin-right: 2px; } .sum small { margin-left: auto; font-size: 11.5px; }
  @media (max-width: 767px) { .age { display: none; } .sum small { display: none; } }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(320px, calc(100vw - 24px)); background: var(--view); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
