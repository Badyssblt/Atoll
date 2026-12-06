<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { permissions } from '../lib/permissions.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { APPS } from '../lib/wm.js'
  import { attention } from '../lib/dashboard.js'
  import { LIMITS, kindLabel, minutesText, powerText, powerTone } from '../lib/power.js'
  import { session } from '../lib/auth.svelte.js'
  import { offsite } from '../lib/offsite.svelte.js'
  import { offsiteView } from '../lib/offsite.js'
  import { statusOf, whenText } from '../lib/backups.js'
  import { formatBytes, formatPercent, formatDuration, formatTemp, diskTone } from '../lib/format.js'

  const admin = $derived(!session.enabled || session.admin)
  let limits = $state({}) // seuils choisis ici (le relevé du serveur n'est rafraîchi que toutes les 15 s)
  let limitBusy = $state(false)
  let limitMsg = $state('')
  async function setLimit(name, percent) {
    limitBusy = true
    limitMsg = ''
    try {
      const r = await fetch('/api/battery/limit', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ name, percent }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Le service ne répond pas.')
      if (!j.ok) throw new Error(j.message || 'Refusé par le serveur.')
      limits[name] = percent
      limitMsg = j.message
    } catch (e) { limitMsg = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message }
    limitBusy = false
  }
  const off = $derived(offsiteView(offsite.data))
  $effect(() => { session.role; offsite.load() })
  let backups = $state(null) // null : pas encore lu ou réservé à l'administrateur

  useMenus(() => [
    { label: 'Aller', items: [
      { label: 'Services', run: () => wm.activate('services') },
      { label: "Moniteur d'activité", run: () => wm.activate('moniteur') },
      { label: 'Sauvegardes', run: () => wm.activate('sauvegardes') },
      { label: 'Journaux', run: () => wm.activate('journaux') },
    ] },
  ])
  async function loadBackups() {
    try {
      const r = await fetch('/api/backups')
      if (r.ok) backups = (await r.json()).jobs
    } catch { /* hors ligne : on garde la dernière lecture */ }
  }
  // Les sauvegardes ne sont pas dans le flux temps réel : relecture toutes les minutes.
  onMount(() => { loadBackups(); const t = setInterval(loadBackups, 60000); return () => clearInterval(t) })

  // /api/system renvoie d'abord la version d'Atoll (sans « cpu ») : on attend le premier relevé du moniteur
  const d = $derived(system.data?.cpu ? system.data : null)
  const totals = $derived(store.totals)
  const todo = $derived(attention({ totals, system: d, backups }))
  const asks = $derived(permissions.pending.length)
</script>

<div class="view home">
  <section class="status" class:calm={!todo.length}>
    {#if !store.loaded && !d}
      <p class="muted">Premier relevé en cours…</p>
    {:else if !todo.length}
      <b class="state ok">Tout va bien</b>
    {:else}
      <b>{todo.length} point{todo.length > 1 ? 's' : ''} à voir</b>
      <ul>
        {#each todo as t}
          <li><button class="link" onclick={() => wm.open(t.app)}><span class="state {t.tone}">{t.text}</span></button></li>
        {/each}
      </ul>
    {/if}
  </section>

  <div class="grid">
    <section class="card" style:--c="#2f7de1">
      <h3>Services <button class="link" onclick={() => wm.open('services')}>Ouvrir</button></h3>
      {#if totals}
        <p class="big">{totals.running}<small> sur {totals.total} en marche</small></p>
        <p class="muted">{totals.stopped ? `${totals.stopped} arrêté${totals.stopped > 1 ? 's' : ''}` : 'Aucun arrêté'}{totals.watch?.length ? `, ${totals.watch.length} à surveiller` : ''}</p>
      {:else}
        <p class="muted">{store.error === 'docker_unreachable' ? 'Docker ne répond pas.' : '—'}</p>
      {/if}
    </section>

    <section class="card" style:--c="#27ae60">
      <h3>Serveur <button class="link" onclick={() => wm.open('moniteur')}>Ouvrir</button></h3>
      {#if d}
        <dl>
          <dt>Processeur</dt><dd>{formatPercent(d.cpu.percent)}</dd>
          <dt>Mémoire</dt><dd>{formatPercent(d.memory?.percent)}</dd>
          <dt>Température</dt><dd>{formatTemp(d.cpu.temperature)}</dd>
          <dt>Allumé depuis</dt><dd>{formatDuration(d.uptime)}</dd>
        </dl>
      {:else}
        <p class="muted">—</p>
      {/if}
    </section>

    <section class="card" style:--c="#16a085">
      <h3>Stockage <button class="link" onclick={() => wm.open('moniteur')}>Ouvrir</button></h3>
      {#each d?.disks ?? [] as k}
        <div class="row">
          <span>{k.label}</span>
          {#if k.error}<span class="muted">introuvable</span>{:else}
            <span class="meter" role="progressbar" aria-label="{k.label} : {formatPercent(k.percent)} utilisé" aria-valuenow={k.percent} aria-valuemin="0" aria-valuemax="100">
              <span class={diskTone(k.percent)} style:width="{k.percent}%"></span>
            </span>
            <span class="muted num">{formatBytes(k.free)} libres</span>
          {/if}
        </div>
      {/each}
      {#each d?.drives ?? [] as k}
        <div class="row">
          <span>{k.model ?? k.device}</span>
          <span class="state {k.passed === false || k.errors > 0 ? 'bad' : k.passed ? 'ok' : ''}">{k.passed === false ? 'SMART en échec' : k.passed ? 'SMART bon' : 'SMART ?'}</span>
          <span class="muted num">{formatTemp(k.temperature)}</span>
        </div>
      {/each}
    </section>

    {#if d?.power?.length}
      <section class="card" style:--c="#f1c40f">
        <h3>Alimentation <button class="link" onclick={() => wm.open('moniteur')}>Ouvrir</button></h3>
        {#each d.power as u (u.name)}
          <div class="row">
            <span>{kindLabel(u)}</span>
            {#if u.percent != null}
              <span class="meter" role="progressbar" aria-label="Charge : {u.percent} %" aria-valuenow={u.percent} aria-valuemin="0" aria-valuemax="100">
                <span class={powerTone(u) === 'bad' ? 'hot' : powerTone(u)} style:width="{u.percent}%"></span>
              </span>
              <span class="muted num">{u.percent} %</span>
            {/if}
          </div>
          {#if u.model}<small class="muted">{u.model}</small>{/if}
          {#if u.can_limit && admin}
            <div class="limit" role="group" aria-label="Limiter la charge">
              <small class="muted">Arrêter de charger à</small>
              {#each LIMITS as v}
                <button class:on={(limits[u.name] ?? u.limit ?? 100) === v} disabled={limitBusy} onclick={() => setLimit(u.name, v)}>{v === 100 ? 'Aucune' : `${v} %`}</button>
              {/each}
            </div>
          {/if}
          {#if limitMsg}<small class="muted" role="status">{limitMsg}</small>{/if}
          <p class="state {powerTone(u)}">{powerText(u)}{u.load != null ? ` · charge ${u.load} %` : ''}{!u.on_battery && minutesText(u.minutes) ? ` · ${minutesText(u.minutes)}` : ''}</p>
        {/each}
      </section>
    {/if}

    <section class="card" style:--c="#e67e22">
      <h3>Sauvegardes <button class="link" onclick={() => wm.open('sauvegardes')}>Ouvrir</button></h3>
      {#if backups === null}
        <p class="muted">Réservé à l'administrateur.</p>
      {:else if !backups.length}
        <p class="muted">Aucune tâche planifiée.</p>
      {:else}
        {#each backups as b}
          <div class="row">
            <span>{b.name}</span>
            <span class="state {statusOf(b.last?.status).tone}">{b.last ? statusOf(b.last.status).label : 'Jamais lancée'}</span>
            <span class="muted num">{b.last ? whenText(b.last.started) : ''}</span>
          </div>
        {/each}
      {/if}
      {#if off}
        <div class="row"><span>Hors site</span><span class="state {off.tone}">{off.value}</span><span class="muted num">{off.tone === 'ok' ? '' : off.sub}</span></div>
      {/if}
    </section>

    <section class="card" style:--c="#8e44ad">
      <h3>Claude Code <button class="link" onclick={() => wm.open('claude')}>Ouvrir</button></h3>
      <p class="big">{asks}<small> demande{asks > 1 ? 's' : ''} de permission</small></p>
    </section>

    <section class="card" style:--c="#6f7885">
      <h3>Raccourcis</h3>
      <div class="quick">
        {#each ['fichiers', 'terminal', 'store', 'reglages'] as k}
          <button class="btn" onclick={() => wm.open(k)}>{APPS[k].short ?? APPS[k].title}</button>
        {/each}
      </div>
    </section>
  </div>
</div>

<style>
  .home { padding: 14px; background: var(--group); }
  .status { background: var(--card); border-radius: 22px; padding: 14px 18px; margin-bottom: 12px; }
  .status ul { list-style: none; margin: 6px 0 0; padding: 0; display: grid; gap: 2px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; align-items: start; }
  .card { background: var(--card); border-radius: 22px; padding: 16px 18px 18px; }
  h3 { display: flex; justify-content: space-between; align-items: baseline; margin: 0 0 10px; font-size: 14px; font-weight: 700; color: var(--text); }
  .link { background: none; border: 0; padding: 0; font: inherit; font-size: 12px; font-weight: 500; letter-spacing: 0; text-transform: none; color: var(--accent); cursor: var(--cur-hand); text-align: left; }
  .status .link { color: inherit; }
  .big { margin: 0; font-size: 40px; font-weight: 800; letter-spacing: -.04em; line-height: 1.05; font-variant-numeric: tabular-nums; color: color-mix(in srgb, var(--c) 70%, var(--text)); }
  .big small { margin-left: 6px; font-family: 'Instrument Sans Variable', system-ui, sans-serif; font-size: 13px; font-weight: 400; letter-spacing: 0; color: var(--muted); }
  .muted { color: var(--muted); margin: 2px 0 0; }
  .num { font-variant-numeric: tabular-nums; white-space: nowrap; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; margin: 0; }
  dt { color: var(--muted); } dd { margin: 0; }
  .limit { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin: 4px 0; }
  .limit button { padding: 2px 8px; border: 1px solid var(--frame); border-radius: 999px; background: var(--view); font: inherit; font-size: 12px; cursor: var(--cur-hand); }
  .limit button.on { background: var(--accent); border-color: var(--accent); color: #fff; }
  .limit button:disabled { opacity: .6; }
  .row { display: grid; grid-template-columns: 1fr auto auto; gap: 10px; align-items: center; min-height: 28px; }
  .meter { display: inline-block; width: 90px; height: 8px; border: 1px solid var(--frame); border-radius: 2px; background: var(--view); overflow: hidden; }
  .meter span { display: block; height: 100%; background: var(--accent); }
  .meter .warn { background: var(--warn); } .meter .hot { background: var(--bad); }
  .quick { display: flex; flex-wrap: wrap; gap: 6px; }
</style>
