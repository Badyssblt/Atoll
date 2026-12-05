<script>
  import { onMount } from 'svelte'
  import { canAct, headline, securityCount, sortedPackages, when } from '../lib/apt.js'

  let { onreboot } = $props()   // ouvre la boîte « Redémarrer le serveur ? » de Réglages
  let s = $state(null)
  let error = $state('')
  let busy = $state(false)
  let showList = $state(false)
  let dlg = $state()

  async function refresh() {
    try {
      const r = await fetch('/api/apt')
      if (!r.ok) return
      s = await r.json()
    } catch { /* hors ligne (Docker peut redémarrer pendant une mise à jour) : on garde le dernier état */ }
  }
  // Relevé rapide pendant une opération, lent sinon.
  onMount(() => {
    refresh()
    let t = setInterval(tick, 1500)
    let slow = 0
    function tick() { if (s?.state === 'running' || ++slow % 20 === 0) refresh() }
    return () => clearInterval(t)
  })

  async function post(path, body) {
    busy = true
    error = ''
    try {
      const r = await fetch(`/api/apt/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) })
      if (!r.ok) error = (await r.json().catch(() => ({}))).detail ?? "L'action a échoué."
    } catch { error = 'Le serveur ne répond pas.' } finally { busy = false }
    await refresh()
  }
  const install = () => { dlg.close(); post('upgrade', { confirm: true }) }

  const head = $derived(headline(s))
  const ok = $derived(canAct(s) && !busy)
  const n = $derived((s?.upgradable ?? []).length)
</script>

<div class="su">
  {#if s}
    <p class="head"><span class="state {head.tone === 'off' ? '' : head.tone}">{head.text}</span>{#if s.finished && s.state !== 'running'}<small>vérifié le {when(s.finished)}</small>{/if}</p>

    {#if s.reboot_required && s.state !== 'running'}
      <p class="reboot">Un redémarrage est nécessaire pour finir les mises à jour{s.reboot_pkgs?.length ? ` (${s.reboot_pkgs.slice(0, 3).join(', ')}${s.reboot_pkgs.length > 3 ? '…' : ''})` : ''}.
        {#if onreboot && !s.read_only}<button class="btn" onclick={onreboot}>Redémarrer le serveur…</button>{/if}</p>
    {/if}

    {#if s.state === 'running'}
      <pre class="log" aria-live="polite">{(s.log ?? []).join('\n') || 'Démarrage…'}</pre>
    {:else if s.state === 'failed'}
      <pre class="log bad">{(s.log ?? []).join('\n') || 'Aucun détail.'}</pre>
    {/if}

    {#if n && s.state !== 'running'}
      <button class="link" onclick={() => (showList = !showList)}>{showList ? 'Masquer' : 'Voir'} les {n} paquet{n > 1 ? 's' : ''}</button>
      {#if showList}
        <ul>
          {#each sortedPackages(s) as p (p.name)}
            <li><b>{p.name}</b> <span class="v">{p.old} → {p.new}</span>{#if p.security}<span class="state bad">Sécurité</span>{/if}</li>
          {/each}
        </ul>
      {/if}
    {/if}

    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if !s.available && !s.read_only}
      <p class="hint">Les mises à jour depuis Atoll ne sont pas activées : relance la commande d'installation d'Atoll sur le serveur.</p>
    {/if}
    <div class="row">
      <button class="btn" disabled={!ok} onclick={() => post('check')}>Rechercher les mises à jour</button>
      <button class="btn primary" disabled={!ok || !n} onclick={() => dlg.showModal()}>Installer{n ? ` les ${n}` : ''}…</button>
    </div>
  {:else}
    <p class="hint">Lecture de l'état…</p>
  {/if}
</div>

<dialog bind:this={dlg} aria-labelledby="su-title">
  <div class="msg">
    <p id="su-title"><b>Installer {n} mise{n > 1 ? 's' : ''} à jour du système ?</b></p>
    <p>{securityCount(s ?? {}) ? `Dont ${securityCount(s)} de sécurité. ` : ''}Les services (Docker, Tailscale…) peuvent redémarrer quelques secondes : Atoll peut être brièvement indisponible. Un redémarrage du serveur pourra être demandé ensuite. Rien n'est supprimé.</p>
  </div>
  <footer><button class="btn" onclick={() => dlg.close()}>Annuler</button><button class="btn primary" onclick={install}>Installer</button></footer>
</dialog>

<style>
  .su { display: flex; flex-direction: column; gap: 8px; align-self: stretch; align-items: flex-start; }
  .head { margin: 0; display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; } .head small { color: var(--muted); font-size: 12px; }
  .reboot { margin: 0; padding: 8px 12px; border-radius: 8px; background: var(--accent-soft); font-size: 12.5px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .log { align-self: stretch; max-height: 180px; overflow: auto; white-space: pre-wrap; background: var(--soft); padding: 8px; border-radius: 6px; margin: 0; font: 11.5px ui-monospace, monospace; }
  .log.bad { color: #d1343b; }
  ul { margin: 0; padding: 0; list-style: none; align-self: stretch; max-height: 220px; overflow: auto; font-size: 12.5px; }
  li { display: flex; gap: 8px; align-items: baseline; padding: 3px 0; border-bottom: .5px solid var(--line); } .v { color: var(--muted); font-size: 11.5px; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; }
  .err { margin: 0; color: #d1343b; font-size: 12px; } .hint { margin: 0; font-size: 12px; color: var(--muted); }
  .link { border: 0; background: none; color: var(--accent); cursor: pointer; padding: 0; }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(340px, calc(100vw - 24px)); background: var(--view); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog .msg p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog .msg b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
