<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { onMount } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import { store } from '../lib/store.svelte.js'
  import { hostsvc as host } from '../lib/hostsvc.svelte.js'
  import { isBusy, isOn, stateOf } from '../lib/hostsvc.js'
  import { UNITY, canEmbed, startOrder, viewUrl } from '../lib/unity.js'
  import { wm } from '../lib/wm.svelte.js'
  import { formatDuration } from '../lib/format.js'

  let dlg = $state()
  let buildDlg = $state()
  let cancelDlg = $state()
  let logDlg = $state()
  let build = $state(null)   // état du build (GET /api/hostsvc/unity-build) ; null : pas encore relu ou indisponible
  let now = $state(Date.now())
  let starting = $state(false)
  const url = viewUrl(location.hostname)
  const embed = canEmbed(location.protocol)

  // Pas de flux en direct pour les services de l'hôte : on relit l'état tant que la fenêtre est ouverte.
  // Ouvrir l'app lance Unity, comme une app de bureau (une seule fois par ouverture : « Arrêter » n'est pas défait tout seul).
  // Pas de démarrage automatique pendant un build : l'éditeur verrouillerait le projet.
  onMount(() => {
    Promise.all([host.refresh(), refreshBuild()]).then(() => {
      const s = host.services.find((x) => x.name === UNITY)
      if (s && !isOn(s) && !isBusy(s) && !build?.running && !store.readOnly && !host.readOnly) start()
    })
    const t = setInterval(() => { host.refresh(); refreshBuild(); now = Date.now() }, 3000)
    return () => clearInterval(t)
  })

  const svc = $derived(host.services.find((s) => s.name === UNITY) ?? null)
  const on = $derived(!!svc && isOn(svc))
  const busy = $derived(!!svc && isBusy(svc))
  const st = $derived(svc ? stateOf(svc) : null)
  const building = $derived(!!build?.running)
  const off = $derived(store.readOnly || host.readOnly || starting || building)
  const canBuild = $derived(!!build?.configured && !store.readOnly && !host.readOnly && !building && !starting && !busy)

  async function refreshBuild() {
    try {
      const r = await fetch('/api/hostsvc/unity-build')
      if (!r.ok) return
      const v = await r.json()
      if (build?.running && !v.running && v.last) {   // le build vient de finir
        const l = v.last
        store.toast(l.ok ? `Build ${l.target} terminé (${formatDuration(l.secs)})` : l.cancelled ? 'Build annulé' : `Build ${l.target} en échec (code ${l.code})`, l.ok ? undefined : 'err')
      }
      build = v
    } catch { /* hors ligne : on garde le dernier relevé */ }
  }
  async function post(path, body) {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    return r.ok ? '' : ((await r.json().catch(() => ({}))).detail ?? "L'action a échoué.")
  }
  function askBuild() { if (on) buildDlg.showModal(); else runBuild(false) }
  async function runBuild(stopEditor) {
    buildDlg.close()
    const err = await post('/api/hostsvc/unity-build', { stop_editor: stopEditor, confirm: stopEditor })
    store.toast(err ? `Build : ${err === 'editor_running' ? "l'éditeur s'est rouvert, réessaie" : err}` : `Build ${build?.target ?? ''} lancé`, err ? 'err' : undefined)
    await Promise.all([refreshBuild(), host.refresh()])
  }
  async function cancelBuild() {
    cancelDlg.close()
    const err = await post('/api/hostsvc/unity-build/cancel', { confirm: true })
    if (err) store.toast(`Build : ${err}`, 'err')
    await refreshBuild()
  }
  const reveal = (p) => wm.open('fichiers', { goto: { path: p.replace(/^\/+/, '') } })

  async function start() {
    starting = true
    try {
      for (const name of startOrder(host.services)) {
        const err = await host.run(name, 'start')
        if (err) { store.toast(`${name} : ${err}`, 'err'); return }
      }
    } finally { starting = false }
  }
  useMenus(() => [
    { label: 'Unity', items: [
      { label: "Démarrer l'éditeur", run: start, disabled: off || on || busy },
      { label: "Arrêter l'éditeur…", run: () => dlg.showModal(), disabled: off || !on },
    ] },
    { label: 'Build', items: [
      { label: `Compiler (${build?.target ?? '…'})`, run: askBuild, disabled: !canBuild },
      { label: 'Annuler le build…', run: () => cancelDlg.showModal(), disabled: !building },
      { label: 'Journal du dernier build', run: () => logDlg.showModal(), disabled: !build?.last },
      { label: 'Ouvrir le dossier du build', run: () => reveal(build.last.dir), disabled: !build?.last?.dir },
    ] },
  ])
  async function stop() {
    dlg.close()
    const err = await host.run(UNITY, 'stop', true)
    store.toast(err ? `Unity : ${err}` : 'Unity arrêté', err ? 'err' : undefined)
  }
</script>

<div class="app">
  <div class="toolbar" data-drag>
    {#if svc}<span class="state {st.tone === 'off' ? '' : st.tone}">{starting || busy ? 'Démarrage…' : st.label}</span>{/if}
    <button class="tool" disabled={off || on || busy} onclick={start}>
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3.5 2.5v9l8-4.5z" fill="#27ae60"/></svg>Démarrer Unity</button>
    <button class="tool" disabled={off || !on} onclick={() => dlg.showModal()}>
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="3" y="3" width="8" height="8" rx="1" fill="#da4453"/></svg>Arrêter</button>
    {#if building}
      <span class="state warn">Build {build.running.target}… {formatDuration((now / 1000) - build.running.started)}</span>
      <button class="tool" onclick={() => cancelDlg.showModal()}>Annuler le build</button>
    {:else if build?.configured}
      <button class="tool" disabled={!canBuild} onclick={askBuild} title="Compiler le projet pour {build.target}">
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M7 2v7m-3-3 3 3 3-3M3 12h8" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round"/></svg>Build</button>
    {/if}
    <span class="grow"></span>
    <a class="tool" href={url} target="_blank" rel="noopener">Ouvrir dans un onglet</a>
  </div>

  {#if !host.available || !svc}
    <div class="empty">
      <h2>Unity n'est pas déclaré sur ce serveur</h2>
      <p>Cette app est réservée à l'administrateur. Sur le serveur, ajoute <span class="mono">{UNITY}</span> (et <span class="mono">openbox</span>, <span class="mono">x11vnc</span>, <span class="mono">novnc</span> pour l'écran) dans <span class="mono">~/.config/atoll/host-services</span>.</p>
    </div>
  {:else if on && embed}
    <iframe src={url} title="Unity" allow="fullscreen; clipboard-read; clipboard-write"></iframe>
  {:else if on}
    <div class="empty">
      <h2>Unity tourne</h2>
      <p>Atoll est ouvert en https : le navigateur refuse d'y encadrer l'écran du serveur (http). Ouvre-le dans un onglet.</p>
      <a class="btn primary" href={url} target="_blank" rel="noopener">Ouvrir l'écran d'Unity</a>
    </div>
  {:else}
    <div class="empty">
      <h2>{starting || busy ? 'Unity démarre…' : 'Unity est arrêté'}</h2>
      <p>L'éditeur se lance à l'ouverture de cette fenêtre et reste arrêté le reste du temps : il chauffe le serveur. Le démarrage prend une à deux minutes.</p>
      <button class="btn primary" disabled={off || busy} onclick={start}>Démarrer Unity</button>
      {#if build}
        <div class="build">
          {#if building}
            <p><b>Build {build.running.target} en cours</b> depuis {formatDuration((now / 1000) - build.running.started)}. L'éditeur ne peut pas s'ouvrir pendant ce temps.</p>
          {:else if !build.configured}
            <p class="muted">Build en un clic : {build.problem}.</p>
          {:else if build.last}
            <p>Dernier build {build.last.target} : <b class={build.last.ok ? 'ok' : 'bad'}>{build.last.ok ? 'réussi' : build.last.cancelled ? 'annulé' : `en échec (code ${build.last.code})`}</b>
              · {new Date(build.last.at * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })} · {formatDuration(build.last.secs)}</p>
            <div class="row">
              {#if build.last.dir}<button class="btn" onclick={() => reveal(build.last.dir)}>Ouvrir dans Fichiers</button>{/if}
              <button class="btn" onclick={() => logDlg.showModal()}>Journal</button>
            </div>
          {/if}
          {#if build.idle_minutes}<p class="muted">Unity s'arrête tout seul après {build.idle_minutes} min sans écran ouvert{build.auto_stopped_at ? ` (dernier arrêt automatique : ${new Date(build.auto_stopped_at * 1000).toLocaleTimeString('fr-FR', { timeStyle: 'short' })})` : ''}.</p>{/if}
        </div>
      {/if}
    </div>
  {/if}
</div>

<dialog bind:this={dlg} aria-labelledby="un-title">
  <div class="msg">
    <p id="un-title"><b>Arrêter Unity ?</b></p>
    <p>L'éditeur se ferme sans enregistrer : ce qui n'est pas sauvegardé dans le projet est perdu.</p>
  </div>
  <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn danger" onclick={stop}>Arrêter</button></footer>
</dialog>

<dialog bind:this={buildDlg} aria-labelledby="ub-title">
  <div class="msg">
    <p id="ub-title"><b>Fermer l'éditeur pour compiler ?</b></p>
    <p>Le projet est verrouillé tant que l'éditeur est ouvert. Il sera fermé sans enregistrer : ce qui n'est pas sauvegardé est perdu.</p>
  </div>
  <footer><button class="btn" onclick={() => buildDlg.close()}>Annuler</button><button class="btn danger" onclick={() => runBuild(true)}>Fermer et compiler</button></footer>
</dialog>

<dialog bind:this={cancelDlg} aria-labelledby="uc-title">
  <div class="msg">
    <p id="uc-title"><b>Annuler le build ?</b></p>
    <p>Unity est arrêté ; le dossier du build reste incomplet.</p>
  </div>
  <footer><button class="btn" onclick={() => cancelDlg.close()}>Continuer</button><button class="btn danger" onclick={cancelBuild}>Annuler le build</button></footer>
</dialog>

<dialog bind:this={logDlg} class="log" aria-label="Journal du dernier build">
  <pre>{build?.last?.log || 'Journal vide.'}</pre>
  <footer><button class="btn" onclick={() => logDlg.close()}>Fermer</button></footer>
</dialog>

<style>
  /* Fenêtre unifiée : on laisse la place aux boutons de la fenêtre. */
  .toolbar { padding-left: 84px; }
  @media (max-width: 767px) { .toolbar { padding-left: 12px; } }
  .grow { flex: 1; }
  a.tool { color: inherit; text-decoration: none; }
  iframe { flex: 1; min-height: 0; width: 100%; border: 0; background: #111; }
  .empty { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 24px; text-align: center; }
  .empty h2 { margin: 0; font-size: 18px; }
  .empty p { margin: 0 0 8px; max-width: 420px; color: var(--muted); line-height: 1.45; }
  a.btn { text-decoration: none; display: inline-flex; align-items: center; }
  dialog { width: min(300px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  .build { margin-top: 16px; max-width: 460px; display: flex; flex-direction: column; gap: 6px; }
  .build p { margin: 0; font-size: 12px; }
  .build .row { display: flex; gap: 8px; justify-content: center; }
  .build .muted { color: var(--muted); }
  .build .ok { color: #27ae60; } .build .bad { color: #da4453; }
  dialog.log { width: min(720px, calc(100vw - 24px)); }
  dialog.log pre { margin: 0; padding: 14px; max-height: 60vh; overflow: auto; font-size: 11px; white-space: pre-wrap; word-break: break-all; background: var(--soft); }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
