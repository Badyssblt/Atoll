<script>
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { hostsvc as host } from '../lib/hostsvc.svelte.js'
  import { VERBS, actionsOf, stateOf } from '../lib/hostsvc.js'
  import { formatMemory } from '../lib/format.js'

  let ask = $state(null)   // { s, action }
  let dlg = $state()

  // Les services de l'hôte n'ont pas de flux en direct : on relit l'état tant que le groupe est affiché.
  onMount(() => {
    host.refresh()
    const t = setInterval(() => host.refresh(), 4000)
    return () => clearInterval(t)
  })

  async function go(s, action, confirm = false) {
    dlg?.close()
    const err = await host.run(s.name, action, confirm)
    store.toast(err ? `${s.name} : ${err}` : `${s.description} ${VERBS[action].done}`, err ? 'err' : undefined)
  }
  function click(s, action) {
    if (!VERBS[action].ask) return go(s, action)
    ask = { s, action }
    dlg.showModal()
  }
  const off = $derived(store.readOnly || host.readOnly)
</script>

<table>
  <thead><tr><th class="name">Service du serveur</th><th>État</th><th class="num">Mémoire</th><th class="act">Actions</th></tr></thead>
  <tbody>
    {#each host.services as s (s.name)}
      {@const st = stateOf(s)}
      <tr>
        <td class="name"><span class="nm">{s.description}</span><small class="desc">{s.name}{s.enabled ? ' · démarre avec le serveur' : ' · sur demande'}</small></td>
        <td><span class="state {host.pending[s.name] ? 'warn' : st.tone === 'off' ? '' : st.tone}">{host.pending[s.name] ? 'En cours…' : st.label}</span></td>
        <td class="num">{s.memory && s.state === 'active' ? formatMemory(s.memory) : ''}</td>
        <td class="act">
          {#each actionsOf(s) as a}
            <button class="btn" disabled={off || host.pending[s.name]} title={off ? 'Mode lecture seule' : ''} onclick={() => click(s, a)}>{VERBS[a].label}</button>
          {/each}
        </td>
      </tr>
    {/each}
  </tbody>
</table>
<p class="hint">Seuls les services listés dans <span class="mono">~/.config/atoll/host-services</span> sur le serveur apparaissent ici.</p>

<dialog bind:this={dlg} aria-labelledby="hs-title">
  {#if ask}
    <div class="msg">
      <p id="hs-title"><b>{VERBS[ask.action].label} {ask.s.description} ?</b></p>
      <p>{ask.action === 'stop' ? 'Le service s\'arrête ; ce qu\'il fait en ce moment est interrompu.' : 'Le service s\'arrête puis repart ; ce qu\'il fait en ce moment est interrompu.'}</p>
    </div>
    <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn danger" onclick={() => go(ask.s, ask.action, true)}>{VERBS[ask.action].label}</button></footer>
  {/if}
</dialog>

<style>
  table { width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
  thead th { position: sticky; top: 0; z-index: 1; height: 28px; padding: 0 10px; background: var(--view); border-bottom: .5px solid var(--frame);
             text-align: left; font-weight: 500; color: var(--muted); font-size: 12px; }
  th:nth-child(2) { width: 130px; } th.num { width: 96px; } th.act { width: 210px; }
  td { height: 48px; padding: 0 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  tbody tr:nth-child(even) td { background: var(--zebra); }
  td.name { display: flex; flex-direction: column; justify-content: center; }
  .nm { font-weight: 600; overflow: hidden; text-overflow: ellipsis; }
  .desc { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  td.act { display: flex; gap: 6px; align-items: center; height: 48px; }
  .hint { padding: 10px; font-size: 12px; color: var(--muted); }
  @media (max-width: 767px) { th.num, td.num { display: none; } th.act { width: 150px; } }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(300px, calc(100vw - 24px)); background: var(--view); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
