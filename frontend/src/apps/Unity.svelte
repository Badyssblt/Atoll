<script>
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { onMount } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import { store } from '../lib/store.svelte.js'
  import { hostsvc as host } from '../lib/hostsvc.svelte.js'
  import { isBusy, isOn, stateOf } from '../lib/hostsvc.js'
  import { UNITY, canEmbed, startOrder, viewUrl } from '../lib/unity.js'

  let dlg = $state()
  let starting = $state(false)
  const url = viewUrl(location.hostname)
  const embed = canEmbed(location.protocol)

  // Pas de flux en direct pour les services de l'hôte : on relit l'état tant que la fenêtre est ouverte.
  // Ouvrir l'app lance Unity, comme une app de bureau (une seule fois par ouverture : « Arrêter » n'est pas défait tout seul).
  onMount(() => {
    host.refresh().then(() => {
      const s = host.services.find((x) => x.name === UNITY)
      if (s && !isOn(s) && !isBusy(s) && !store.readOnly && !host.readOnly) start()
    })
    const t = setInterval(() => host.refresh(), 3000)
    return () => clearInterval(t)
  })

  const svc = $derived(host.services.find((s) => s.name === UNITY) ?? null)
  const on = $derived(!!svc && isOn(svc))
  const busy = $derived(!!svc && isBusy(svc))
  const st = $derived(svc ? stateOf(svc) : null)
  const off = $derived(store.readOnly || host.readOnly || starting)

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
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
