<script>
  import Chart from '../components/Chart.svelte'
  import { system } from '../lib/system.svelte.js'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { powerText } from '../lib/power.js'
  import { groupTemps } from '../lib/temps.js'
  import { offsite } from '../lib/offsite.svelte.js'
  import { offsiteView } from '../lib/offsite.js'
  import { store } from '../lib/store.svelte.js'
  import { wifiView } from '../lib/wifi.js'
  import { onMount } from 'svelte'
  import { sparkPath, formatBytes, formatPercent, formatDuration, formatTemp, formatRate, tempTone, diskTone } from '../lib/format.js'

  const d = $derived(system.data)
  const gpu = $derived(d?.gpus?.[0])
  const hist = $derived(d?.history ?? [])
  const col = (k) => hist.map((p) => p[k])
  const last = (k) => hist.at(-1)?.[k] ?? null
  const span = $derived(hist.length > 1 ? Math.max(1, Math.round((hist.at(-1).t - hist[0].t) / 60)) : 0)
  const groups = $derived(groupTemps(d?.temperatures, d?.gpus))
  const fanName = (l) => (/^fan\d+$/.test(l) ? `Ventilateur ${l.slice(3)}` : l)
  const NIC = { wifi: 'Wi-Fi', ethernet: 'Câble', vpn: 'VPN' }
  const TONE = { ok: 'ok', warn: 'warn', hot: 'bad', off: '' }
  const admin = $derived(!session.enabled || session.admin)

  const tabs = $derived([
    { id: 'sum', label: 'Résumé' },
    ...(admin ? [{ id: 'proc', label: 'Processus' }] : []),
    { id: 'cpu', label: 'Processeur' }, { id: 'mem', label: 'Mémoire' }, { id: 'gpu', label: 'GPU' },
    { id: 'disk', label: 'Disques' }, { id: 'temp', label: 'Températures' },
    ...(d?.net?.length ? [{ id: 'net', label: 'Réseau' }] : []),
  ])
  const G = (d) => `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="#fff" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`
  const ICON = {
    cpu: G('<rect x="4" y="4" width="8" height="8" rx="1.5"/><path d="M6.5 1.5v2.5M9.5 1.5v2.5M6.5 12v2.5M9.5 12v2.5M1.5 6.5H4M1.5 9.5H4M12 6.5h2.5M12 9.5h2.5"/>'),
    mem: G('<rect x="1.5" y="4.5" width="13" height="6" rx="1.2"/><path d="M4 10.5v2M7 10.5v2M10 10.5v2M13 10.5v2M4.5 7.5h1M7.5 7.5h1M10.5 7.5h1"/>'),
    gpu: G('<rect x="1.5" y="3.5" width="13" height="8" rx="1.5"/><circle cx="8" cy="7.5" r="2.2"/><path d="M4 13.5h8"/>'),
    temp: G('<path d="M6.5 9.3V3.5a1.5 1.5 0 0 1 3 0v5.8a3 3 0 1 1-3 0z"/><path d="M8 6v4.5"/>'),
    disk: G('<ellipse cx="8" cy="4" rx="5.5" ry="2"/><path d="M2.5 4v8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V4M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2"/>'),
    bolt: G('<path d="M9 1.5 3.5 9H8l-1 5.5L12.5 7H8z"/>'),
    up: G('<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.3 1.4"/>'),
  }
  const off = $derived(offsiteView(offsite.data))
  let wifi = $state(null)   // { present, enabled, hard, wired, can_set } ; null : invité ou pas encore lu
  let wifiBusy = $state(false)
  const wv = $derived(wifiView(wifi))
  async function wifiLoad() {
    try { const r = await fetch('/api/wifi'); wifi = r.ok ? await r.json() : null } catch { /* on garde la dernière lecture */ }
  }
  async function wifiSet(enabled) {
    wifiBusy = true
    try {
      const r = await fetch('/api/wifi', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Action refusée.')
      wifi = j
      store.toast(enabled ? 'Wi-Fi allumé' : 'Wi-Fi éteint')
    } catch (e) { store.toast(e.message, 'err') } finally { wifiBusy = false }
  }
  $effect(() => { if (tab === 'net') wifiLoad() })
  onMount(() => { offsite.load(); const t = setInterval(() => offsite.load(), 60000); return () => clearInterval(t) })
  const worst = $derived(Math.max(0, ...(d?.disks ?? []).filter((k) => !k.error).map((k) => k.percent)))
  const tiles = $derived([
    { id: 'cpu', label: 'Processeur', color: '#2f7de1', icon: ICON.cpu, key: 'cpu', value: formatPercent(last('cpu')), sub: `${d?.cpu?.cores ?? '?'} cœurs · charge ${fr(load[0])}` },
    { id: 'mem', label: 'Mémoire', color: '#27ae60', icon: ICON.mem, key: 'mem', value: formatPercent(last('mem')), sub: d?.memory ? `${formatBytes(d.memory.used)} sur ${formatBytes(d.memory.total)}` : '' },
    { id: 'gpu', label: 'GPU', color: '#8e44ad', icon: ICON.gpu, key: 'gpu', value: gpu ? formatPercent(last('gpu')) : '—', sub: gpu?.name?.replace(/^NVIDIA (GeForce )?/, '') ?? 'Aucun GPU détecté' },
    { id: 'temp', label: 'Température', color: '#e67e22', icon: ICON.temp, key: 'temp', value: formatTemp(last('temp')), sub: 'Capteur le plus chaud' },
    { id: 'disk', label: 'Disques', color: '#16a085', icon: ICON.disk, value: d?.disks?.length ? formatPercent(worst) : '—', sub: `${d?.disks?.length ?? 0} volume(s) · le plus plein`, bar: worst },
    ...(d?.power?.length ? [{ id: null, label: d.power[0].kind === 'ups' ? 'Onduleur' : 'Batterie', color: d.power[0].on_battery ? '#c0392b' : '#f1c40f', icon: ICON.bolt,
      value: d.power[0].percent != null ? `${d.power[0].percent} %` : '—', sub: powerText(d.power[0]) }] : []),
    ...(off ? [{ id: null, label: 'Copie hors site', color: { ok: '#27ae60', warn: '#e67e22', bad: '#c0392b' }[off.tone], icon: ICON.up, value: off.value, sub: off.sub }] : []),
    { id: null, label: 'Allumé depuis', color: '#6f7885', icon: ICON.up, value: formatDuration(d?.uptime), sub: span ? `Historique : ${span} min` : 'Historique en cours' },
  ])
  const area = (key) => { const l = sparkPath(col(key), 100, 40); return l ? { l, a: `${l}L100 40L0 40Z` } : null }
  let pick = $state(null)
  const tab = $derived(tabs.some((t) => t.id === pick) ? pick : tabs[0].id)
  useMenus(() => [
    { label: 'Présentation', items: tabs.map((t) => ({ label: t.label, checked: tab === t.id, run: () => (pick = t.id) })) },
  ])
  const load = $derived(d?.cpu?.load ?? [])
  const XL = $derived([span > 1 ? `il y a ${span} min` : '', 'maintenant'])
  const fr = (n) => (n == null ? '—' : n.toLocaleString('fr-FR'))
</script>

<div class="app">
  <div class="toolbar" data-drag>
    <span class="grow"></span>
    <div class="tgroup" role="tablist" aria-label="Rubriques">
      {#each tabs as t (t.id)}
        <button class="tool" class:on={tab === t.id} role="tab" aria-selected={tab === t.id} onclick={() => (pick = t.id)}>{t.label}</button>
      {/each}
    </div>
    <span class="grow live"><span class="state" class:ok={system.live} class:bad={!system.live}>{system.live ? 'En direct' : 'Hors ligne'}</span></span>
  </div>
  {#if !d}
    <p class="hint">{system.failed ? 'Le serveur Atoll ne répond pas.' : 'Premier relevé en cours…'}</p>
  {:else}
    <div class="view">
        {#if tab === 'sum'}
          <div class="tiles">
            {#each tiles as c, i (c.label)}
              {@const g = c.key ? area(c.key) : null}
              <svelte:element this={c.id ? 'button' : 'div'} class="tile" class:wide={i < 2} class:go={c.id} style:--c={c.color} onclick={c.id ? () => (pick = c.id) : undefined}>
                <span class="top"><span class="chip" style:background={c.color}>{@html c.icon}</span><span class="nm">{c.label}</span></span>
                <b class="big">{c.value}</b>
                <small>{c.sub}</small>
                {#if g}<svg class="spark" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true"><path d={g.a} fill={c.color} fill-opacity=".24" /><path d={g.l} fill="none" stroke={c.color} stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" /></svg>{/if}
                {#if c.bar != null}<span class="meter wide"><span class={diskTone(c.bar)} style:width="{c.bar}%"></span></span>{/if}
              </svelte:element>
            {/each}
          </div>

        {:else if tab === 'proc'}
          {#await import('../components/ProcessesPanel.svelte') then m}<m.default cpu={last('cpu')} mem={last('mem')} />{/await}

        {:else if tab === 'cpu'}
          <Chart values={col('cpu')} color="#2f7de1" label="Utilisation sur {span || 1} min" max={100} now={formatPercent(last('cpu'))} tall xl={XL} />
          <dl class="list">
            <div><dt>Utilisation</dt><dd>{formatPercent(last('cpu'))}</dd></div>
            <div><dt>Cœurs</dt><dd>{d.cpu.cores ?? '—'}</dd></div>
            <div><dt>Charge (1 / 5 / 15 min)</dt><dd>{load.map(fr).join(' · ') || '—'}</dd></div>
            <div><dt>Température</dt><dd>{formatTemp(d.cpu.temperature)}</dd></div>
            <div><dt>Allumé depuis</dt><dd>{formatDuration(d.uptime)}</dd></div>
          </dl>
          {#await import('../components/PerfPanel.svelte') then m}<m.default />{/await}

        {:else if tab === 'mem'}
          <Chart values={col('mem')} color="#27ae60" label="Utilisation sur {span || 1} min" now={formatPercent(last('mem'))} tall xl={XL} />
          {#if d.memory}
            <dl class="list">
              <div><dt>Utilisée</dt><dd>{formatBytes(d.memory.used)}</dd></div>
              <div><dt>Disponible</dt><dd>{formatBytes(d.memory.total - d.memory.used)}</dd></div>
              <div><dt>Totale</dt><dd>{formatBytes(d.memory.total)}</dd></div>
            </dl>
          {/if}

        {:else if tab === 'gpu'}
          {#if gpu}
            <Chart values={col('gpu')} color="#8e44ad" label={gpu.name} now={formatPercent(last('gpu'))} tall xl={XL} />
            <dl class="list">
              <div><dt>Mémoire vidéo</dt><dd>{formatBytes(gpu.memory_used)} sur {formatBytes(gpu.memory_total)}</dd></div>
              <div><dt>Consommation</dt><dd>{gpu.power != null ? `${Math.round(gpu.power)} W` : '—'}{gpu.power_limit ? ` sur ${Math.round(gpu.power_limit)} W` : ''}</dd></div>
              <div><dt>Température</dt><dd>{formatTemp(gpu.temperature)}</dd></div>
              {#if gpu.fan != null}<div><dt>Ventilateur</dt><dd>{formatPercent(gpu.fan)}</dd></div>{/if}
            </dl>
          {:else}
            <p class="muted">nvidia-smi n'est pas disponible dans le conteneur.</p>
          {/if}

        {:else if tab === 'disk'}
          <table>
            <thead><tr><th>Volume</th><th>Utilisation</th><th class="num">Libre</th></tr></thead>
            <tbody>
              {#each d.disks as k}
                <tr>
                  <td><b>{k.label}</b></td>
                  {#if k.error}
                    <td colspan="2" class="muted">Introuvable : {k.path}</td>
                  {:else}
                    <td>
                      <span class="meter" role="progressbar" aria-label="{k.label} : {formatPercent(k.percent)} utilisé"
                            aria-valuenow={k.percent} aria-valuemin="0" aria-valuemax="100">
                        <span class={diskTone(k.percent)} style:width="{k.percent}%"></span>
                      </span>
                      <span class="pct">{formatPercent(k.percent)}</span>
                    </td>
                    <td class="num">{formatBytes(k.free)} sur {formatBytes(k.total)}</td>
                  {/if}
                </tr>
              {/each}
            </tbody>
          </table>

          <h3>Santé des disques</h3>
          {#if d.drives?.length}
            <table>
              <thead><tr><th>Disque</th><th>SMART</th><th class="num">Temp.</th><th class="num">Usure</th><th class="num">Erreurs</th></tr></thead>
              <tbody>
                {#each d.drives as k}
                  <tr>
                    <td><b>{k.model ?? k.device}</b> <span class="muted">{k.device}</span></td>
                    <td><span class="state {k.passed === false ? 'bad' : k.passed ? 'ok' : ''}">{k.passed === false ? 'Échec' : k.passed ? 'Bon' : '—'}</span></td>
                    <td class="num">{formatTemp(k.temperature)}</td>
                    <td class="num">{k.wear != null ? `${k.wear} %` : '—'}</td>
                    <td class="num"><span class="state {k.errors > 0 ? 'bad' : ''}">{k.errors ?? '—'}</span></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          {:else}
            <p class="muted">Pas de relevé SMART : relance l'installation (install.sh) pour activer le service atoll-smart.</p>
          {/if}

        {:else if tab === 'net'}
          {#if wv}
            <div class="wifi"><span>Wi-Fi <span class="state {wv.tone}">{wv.label}</span>{#if wv.hint} <small class="muted">{wv.hint}</small>{/if}</span>
              {#if wv.canToggle}<button class="btn" disabled={wifiBusy} onclick={() => wifiSet(!wifi.enabled)}>{wifi.enabled ? 'Éteindre' : 'Allumer'}</button>{/if}</div>
          {/if}
          <table>
            <thead><tr><th>Interface</th><th>Lien</th><th class="num">Reçu</th><th class="num">Envoyé</th></tr></thead>
            <tbody>
              {#each d.net as n (n.name)}
                <tr>
                  <td>{NIC[n.kind]} <span class="muted">{n.name}</span></td>
                  <td><span class="state {n.up ? 'ok' : ''}">{n.up ? 'Connecté' : 'Débranché'}</span>{#if n.speed && n.speed > 0} <small class="muted">{n.speed >= 1000 ? `${n.speed / 1000} Gb/s` : `${n.speed} Mb/s`}</small>{/if}</td>
                  <td class="num">{formatRate(n.rx_rate)}</td><td class="num">{formatRate(n.tx_rate)}</td>
                </tr>
              {/each}
            </tbody>
          </table>

        {:else if tab === 'temp'}
          <Chart values={col('temp')} color="#e67e22" label="Capteur le plus chaud" now={formatTemp(last('temp'))} fmt={formatTemp} tall xl={XL} />
          {#if groups.length}
            <ul class="temps">
              {#each groups as g (g.id)}
                <li>
                  {#if g.items.length}
                    <details>
                      <summary><span>{g.title}</span><small class="muted">{g.items.length} capteur{g.items.length > 1 ? 's' : ''}</small><span class="state {TONE[tempTone(g.value)]}">{formatTemp(g.value)}</span></summary>
                      <dl>
                        {#each g.items as i}<dt>{i.label}</dt><dd><span class="state {TONE[tempTone(i.value)]}">{formatTemp(i.value)}</span></dd>{/each}
                      </dl>
                    </details>
                  {:else}
                    <div class="head"><span>{g.title}</span><small></small><span class="state {TONE[tempTone(g.value)]}">{formatTemp(g.value)}</span></div>
                  {/if}
                </li>
              {/each}
            </ul>
            {#if d.fans?.length}
              <h4 class="fans">Ventilateurs</h4>
              <ul class="temps">
                {#each d.fans as f}<li><div class="head"><span>{fanName(f.label)}</span><small></small><span class="state {f.rpm ? 'ok' : ''}">{f.rpm ? `${f.rpm} tr/min` : 'Arrêté'}</span></div></li>{/each}
              </ul>
            {/if}
          {:else}
            <p class="muted">Aucun capteur lisible : monte /sys en lecture seule dans le conteneur.</p>
          {/if}
        {/if}
    </div>
  {/if}
</div>

<style>
  .fans { margin: 16px 0 0; font-size: 12px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
  .temps { list-style: none; margin: 8px 0 0; padding: 0; }
  .temps li { border-top: .5px solid var(--frame); }
  .temps summary, .temps .head { display: grid; grid-template-columns: 1fr auto auto; gap: 12px; align-items: center; min-height: 36px; padding: 0 4px; cursor: var(--cur-hand); font-weight: 500; }
  .temps .head { cursor: default; }
  .temps summary::marker { content: ''; }
  .temps summary::before { content: '›'; position: absolute; margin-left: -12px; color: var(--muted); transition: rotate .15s; }
  .temps details[open] > summary::before { rotate: 90deg; }
  .temps dl { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; margin: 0 0 8px; padding: 0 4px 0 18px; }
  .temps dt { color: var(--muted); } .temps dd { margin: 0; text-align: right; }
  .grow { flex: 1; } .live { display: flex; justify-content: flex-end; font-size: 11.5px; color: var(--muted); padding-right: 4px; }
  /* Barre d'outils unifiée : elle sert de ligne de titre ; on laisse la place aux boutons de la fenêtre. */
  .toolbar { padding-left: 84px; }
  /* Mosaïque : Processeur et Mémoire occupent deux colonnes, le reste une. Aplats teintés, sans bordure ni ombre ; la taille dit l'importance. */
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); grid-auto-flow: dense; gap: 10px; margin-top: 10px; }
  .tile { position: relative; overflow: hidden; display: flex; flex-direction: column; align-items: flex-start; gap: 2px; min-height: 150px; padding: 16px 18px 0; text-align: left;
          border: 0; border-radius: 22px; background: color-mix(in srgb, var(--c) 12%, var(--card)); color: var(--text); font: inherit; cursor: var(--cur-arrow);
          transition: background .15s; }
  .tile.wide { grid-column: span 2; min-height: 190px; }
  .tile.go { cursor: var(--cur-hand); }
  .tile.go:hover { background: color-mix(in srgb, var(--c) 19%, var(--card)); }
  .tile.go:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .top { display: flex; align-items: center; gap: 9px; margin-bottom: 12px; }
  .chip { display: grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; }
  .nm { font-size: 13.5px; font-weight: 600; }
  .big { font-size: 42px; font-weight: 800; letter-spacing: -.04em; line-height: 1; font-variant-numeric: tabular-nums; color: color-mix(in srgb, var(--c) 72%, var(--text)); }
  .tile.wide .big { font-size: 60px; }
  .tile small { color: var(--muted); font-size: 12px; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .spark { position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: 52px; }
  .tile.wide .spark { height: 84px; }
  .meter.wide { display: block; width: 100%; max-width: none; margin: 16px 0 18px; height: 8px; }
  .toolbar :global(.tgroup .tool) { color: var(--muted); }
  .toolbar :global(.tgroup .tool.on) { background: var(--accent); color: #fff; font-weight: 600; }
  .view { flex: 1; min-height: 0; overflow: auto; padding: 6px 22px 22px; background: var(--win); }
  .hint { padding: 16px; color: var(--muted); }
  h3 { margin: 22px 14px 6px; font-size: 11.5px; font-weight: 500; color: var(--muted); text-transform: none; }
  /* Liste groupée façon Réglages : une carte arrondie, une ligne par valeur, filets fins. */
  .list { margin: 16px 0 0; }
  .list div { display: flex; justify-content: space-between; align-items: baseline; gap: 16px; padding: 11px 2px; border-top: .5px solid var(--line); }
  .list dt { color: var(--muted); } .list dd { margin: 0; color: var(--text); font-weight: 500; text-align: right; }
  table { width: 100%; border-collapse: separate; border-spacing: 0; margin-top: 12px; font-size: 12.5px; }
  th { height: 30px; padding: 0 2px; text-align: left; font-weight: 500; font-size: 11.5px; color: var(--muted); border-bottom: .5px solid var(--line); }
  td { height: 36px; padding: 0 2px; border-bottom: .5px solid var(--line); }
  tr:last-child td { border-bottom: 0; }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .wifi { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 12px 14px 0; font-size: 12.5px; }
  .muted { color: var(--muted); } p.muted { margin: 12px 14px; }
  td:nth-child(2) { white-space: nowrap; }
  .meter { display: inline-block; vertical-align: middle; width: calc(100% - 52px); max-width: 220px; height: 6px; border-radius: 999px; background: color-mix(in srgb, var(--text) 10%, transparent); overflow: hidden; }
  .meter span { display: block; height: 100%; border-radius: 999px; background: var(--accent); }
  .meter .warn { background: var(--warn); } .meter .hot { background: var(--bad); }
  .pct { display: inline-block; width: 44px; text-align: right; font-variant-numeric: tabular-nums; }
  @media (max-width: 767px) { .toolbar { padding-left: 12px; overflow-x: auto; } .live { display: none; } }
</style>
