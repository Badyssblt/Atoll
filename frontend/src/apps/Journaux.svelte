<script>
  import { onMount } from 'svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { TABS, PRIORITIES, SINCE, actionText, outcomeTone, prioTone, unread, whenText } from '../lib/journaux.js'

  const SEEN = 'atoll.events.seen'
  let tab = $state('notifs')
  let events = $state([]), entries = $state([]), sys = $state(null)
  let err = $state('')
  let q = $state(''), outcome = $state(''), prio = $state(''), since = $state(''), unit = $state('')
  let seen = $state(Number(localStorage.getItem(SEEN) ?? 0))

  async function get(url) {
    try {
      const r = await fetch(url)
      if (r.ok) { err = ''; return await r.json() }
      err = r.status === 403 ? 'Réservé à l\'administrateur.' : (await r.json().catch(() => ({}))).detail ?? 'Illisible'
    } catch { err = 'Le serveur ne répond pas.' }
    return null
  }
  const params = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== '' && v != null)).toString()

  async function load() {
    if (tab === 'notifs') events = (await get('/api/events'))?.events ?? events
    else if (tab === 'audit') entries = (await get(`/api/audit?${params({ limit: 300, q, outcome })}`))?.entries ?? entries
    else sys = (await get(`/api/hostsvc/journal?${params({ lines: 300, priority: prio, since, unit, grep: q })}`)) ?? sys
  }
  $effect(() => { tab; q; outcome; prio; since; unit; const t = setTimeout(load, 250); return () => clearTimeout(t) })
  onMount(() => { const t = setInterval(load, 8000); return () => clearInterval(t) })

  const fresh = $derived(unread(events, seen))
  useMenus(() => [
    { label: 'Présentation', items: TABS.map((t) => ({ label: t.label, checked: tab === t.id, run: () => (tab = t.id) })) },
    { label: 'Journal', items: [
      { label: 'Actualiser', run: load },
      { label: 'Marquer les notifications comme lues', run: markSeen, disabled: !fresh },
    ] },
  ])
  function markSeen() { seen = events[0]?.id ?? seen; localStorage.setItem(SEEN, String(seen)) }
  $effect(() => { if (tab === 'notifs' && events.length) { const t = setTimeout(markSeen, 1500); return () => clearTimeout(t) } })
</script>

<div class="app">
  <div class="bar" data-drag>
    <span class="seg" role="tablist">
      {#each TABS as t}
        <button role="tab" aria-selected={tab === t.id} class:on={tab === t.id} onclick={() => (tab = t.id)}>{t.label}{#if t.id === 'notifs' && fresh} <b class="dot">{fresh}</b>{/if}</button>
      {/each}
    </span>
    {#if tab !== 'notifs'}<input type="search" placeholder="Rechercher…" bind:value={q} aria-label="Rechercher" />{/if}
    {#if tab === 'audit'}
      <select bind:value={outcome} aria-label="Résultat"><option value="">Tous les résultats</option><option value="ok">Réussies</option><option value="failed">Échouées</option><option value="refused">Refusées</option></select>
    {:else if tab === 'system'}
      <input class="unit" placeholder="Unité (docker.service…)" bind:value={unit} aria-label="Unité" />
      <select bind:value={prio} aria-label="Gravité">{#each PRIORITIES as p}<option value={p.value}>{p.label}</option>{/each}</select>
      <select bind:value={since} aria-label="Période">{#each SINCE as p}<option value={p.value}>{p.label}</option>{/each}</select>
    {/if}
  </div>

  <div class="view">
    {#if err}<p class="hint">{err}</p>{/if}
    {#if tab === 'notifs'}
      {#each events as e (e.id)}
        <div class="row" class:new={e.id > seen}><i class="d bad"></i><span class="msg">{e.text}</span><time>{whenText(e.t)}</time></div>
      {:else}<p class="hint">Rien à signaler. Les alertes (disque plein, processeur chaud, conteneur tombé, sauvegarde échouée) s'inscrivent ici, 30 jours.</p>{/each}
    {:else if tab === 'audit'}
      {#each entries as e (e.id)}
        <div class="row"><i class="d {outcomeTone(e.outcome)}"></i>
          <span class="msg"><b>{actionText(e.action)}</b> {e.target}{#if e.detail} <small>{e.detail}</small>{/if}</span><small class="who">{e.actor}</small><time>{whenText(e.ts)}</time></div>
      {:else}<p class="hint">Aucune action ne correspond.</p>{/each}
    {:else if sys}
      {#each sys.entries ?? [] as e, i (i)}
        <div class="row"><i class="d {prioTone(e.prio)}"></i><span class="msg"><small>{e.unit}</small> {e.msg}</span><time>{whenText(e.t)}</time></div>
      {:else}<p class="hint">Aucune ligne ne correspond.</p>{/each}
    {:else if !err}<p class="hint">Lecture du journal…</p>{/if}
  </div>
</div>

<style>
  .app { display: flex; flex-direction: column; height: 100%; min-height: 0; }
  /* Fenêtre unifiée : la barre est la ligne de titre, on laisse la place aux boutons de la fenêtre. */
  .bar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; min-height: 52px; padding: 6px 12px 6px 84px; }
  .seg { display: inline-flex; padding: 2px; border-radius: 999px; background: color-mix(in srgb, var(--text) 7%, transparent); }
  .seg button { height: 24px; border: 0; background: transparent; padding: 0 12px; border-radius: 999px; font-size: 12px; cursor: var(--cur-arrow); color: var(--muted); }
  .seg button.on { background: var(--view); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.18), 0 0 0 .5px rgba(0,0,0,.06); }
  .dot { background: var(--bad); color: #fff; border-radius: 999px; padding: 0 6px; font-size: 11px; }
  input, select { font: inherit; font-size: 12px; padding: 3px 9px; border: 1px solid var(--frame); border-radius: 999px; background: var(--view); color: var(--text); }
  input[type=search] { flex: 1; min-width: 120px; } .unit { width: 170px; }
  .view { flex: 1; min-height: 0; overflow: auto; background: var(--view); }
  .row { display: flex; align-items: baseline; gap: 10px; padding: 7px 14px; border-bottom: .5px solid var(--line); font-size: 12.5px; line-height: 1.4; }
  .row.new { background: var(--accent-soft); }
  .d { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--muted); align-self: center; }
  .d.ok { background: var(--ok, #27ae60); } .d.warn { background: var(--warn); } .d.bad { background: var(--bad); }
  .msg { flex: 1; min-width: 0; overflow-wrap: anywhere; } small { color: var(--muted); }
  .who { flex: none; } time { flex: none; color: var(--muted); font-variant-numeric: tabular-nums; font-size: 12px; }
  .hint { padding: 16px; color: var(--muted); font-size: 12.5px; margin: 0; }
  @media (max-width: 767px) { .who { display: none; } .bar { padding-left: 12px; } }
</style>
