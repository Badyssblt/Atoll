<script>
  // Assistant de première connexion : s'affiche tant qu'aucun administrateur n'existe (le serveur l'annonce dans /api/auth/me).
  import { session } from '../lib/auth.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { validateAccount, strength, STRENGTH_LABEL, timezones, hookSnippet } from '../lib/settings.js'

  let active = $state(false)       // reste affiché jusqu'à la dernière étape, même une fois le compte créé
  let step = $state(1)
  let code = $state('')
  let username = $state('admin')
  let password = $state('')
  let confirm = $state('')
  let error = $state('')
  let busy = $state(false)
  let info = $state(null)
  const tz = timezones()
  let timezone = $state(tz.mine)
  let trashDays = $state(30)
  let hostWrite = $state(false)

  $effect(() => { if (session.setup) active = true })

  const problem = $derived(validateAccount({ code, username, password, confirm }))
  const str = $derived(strength(password))
  const snippet = $derived(info?.hook?.configured ? hookSnippet(location.origin, info.hook.token, info.install_dir) : null)

  async function create(e) {
    e.preventDefault()
    error = problem
    if (error) return
    busy = true
    try {
      await session.createAdmin(code.trim(), username.trim(), password)
      password = confirm = ''
      const r = await fetch('/api/settings')
      if (r.ok) {
        const j = await r.json()
        info = j.info
        trashDays = j.values.trash_days
        hostWrite = j.values.host_write
      }
      step = 2
    } catch (err) {
      error = err.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : err.message
    } finally { busy = false }
  }

  async function savePrefs(e) {
    e.preventDefault()
    busy = true
    error = ''
    try {
      const values = { timezone, trash_days: Number(trashDays) }
      if (info?.host_mounted && info.host_writable) values.host_write = hostWrite
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values }) })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'Enregistrement refusé.')
      step = 3
    } catch (err) { error = err.message } finally { busy = false }
  }

  const finish = () => { active = false; store.toast('Atoll est prêt') }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); store.toast('Copié') } catch { store.toast('Copie impossible dans ce navigateur', 'err') }
  }
</script>

{#if active}
  <div class="veil" role="dialog" aria-modal="true" aria-labelledby="sw-title">
    <div class="card">
      <ol class="dots" aria-label="Étapes"><li class:on={step >= 1}></li><li class:on={step >= 2}></li><li class:on={step >= 3}></li></ol>

      {#if step === 1}
        <form onsubmit={create}>
          <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="16" fill="#2f7de1"/><path d="M14 40c6-4 10 4 18 0s12-4 18 0v6H14z" fill="#fff"/><circle cx="32" cy="22" r="8" fill="#fff"/></svg>
          <h1 id="sw-title">Bienvenue sur Atoll</h1>
          <p class="sub">Crée le compte administrateur. Il donne accès à tout le disque du serveur (hors secrets) : choisis un mot de passe long.</p>
          <label>Code d’installation<input class="field mono" bind:value={code} placeholder="XXXX-XXXX-XXXX" autocomplete="off" spellcheck="false" autocapitalize="characters"></label>
          <p class="hint">Affiché à la fin de l’installation. Retrouve-le avec <code>atoll code</code> sur le serveur.</p>
          <label>Identifiant<input class="field" bind:value={username} autocomplete="username" autocapitalize="none"></label>
          <label>Mot de passe<input class="field" type="password" bind:value={password} autocomplete="new-password"></label>
          {#if password}<div class="meter s{str}" aria-live="polite"><i></i><i></i><i></i><span>{STRENGTH_LABEL[str]}</span></div>{/if}
          <label>Confirmer le mot de passe<input class="field" type="password" bind:value={confirm} autocomplete="new-password"></label>
          {#if error}<p class="err" role="alert">{error}</p>{/if}
          <button class="btn primary big" disabled={busy}>{busy ? 'Création…' : 'Créer le compte'}</button>
        </form>

      {:else if step === 2}
        <form onsubmit={savePrefs}>
          <h1 id="sw-title">Préférences</h1>
          <p class="sub">Modifiables plus tard dans l’app Réglages.</p>
          <label>Fuseau horaire<select class="field" bind:value={timezone}>{#each tz.all as z}<option value={z}>{z}</option>{/each}</select></label>
          <p class="hint">Sert aux horaires des sauvegardes planifiées.</p>
          <label>Garder la corbeille<span class="inl"><input class="field num" type="number" min="1" max="365" bind:value={trashDays}> jours</span></label>
          {#if info?.host_mounted}
            <label class="chk"><input type="checkbox" bind:checked={hostWrite} disabled={!info.host_writable}> Autoriser l’écriture sur le disque du serveur</label>
            {#if !info.host_writable}<p class="hint">Le disque est monté en lecture seule. Pour autoriser l’écriture : <code>atoll reconfigure --disk-write</code> sur le serveur.</p>{/if}
          {/if}
          {#if error}<p class="err" role="alert">{error}</p>{/if}
          <button class="btn primary big" disabled={busy}>Continuer</button>
        </form>

      {:else}
        <div class="done">
          <svg width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="30" fill="#28a745"/><path d="m18 33 9 9 19-20" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>
          <h1 id="sw-title">Tout est prêt</h1>
          <p class="sub">Connecté en tant que <b>{session.user}</b>. Les apps sont dans le Dock et le Launchpad ; les réglages dans l’app Réglages.</p>
          {#if snippet}
            <details>
              <summary>Brancher Claude Code (facultatif)</summary>
              <p class="hint">Sur le serveur, dans le terminal où tu lances Claude Code :</p>
              <pre>{snippet.env}</pre><button class="btn" onclick={() => copy(snippet.env)}>Copier</button>
              <p class="hint">Puis dans <code>~/.claude/settings.json</code> :</p>
              <pre>{snippet.json}</pre><button class="btn" onclick={() => copy(snippet.json)}>Copier</button>
            </details>
          {/if}
          <button class="btn primary big" onclick={finish}>Ouvrir Atoll</button>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .veil { position: fixed; inset: 0; z-index: 3000; display: flex; align-items: center; justify-content: center; padding: 16px;
          background: rgba(30, 40, 70, .55); backdrop-filter: blur(14px); overflow: auto; }
  .card { width: min(400px, 100%); max-height: 100%; overflow: auto; background: rgba(250,250,252,.98); border-radius: 18px; padding: 22px 26px 24px;
          box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 24px 70px rgba(0,0,0,.4); }
  .dots { display: flex; gap: 6px; justify-content: center; list-style: none; margin: 0 0 14px; padding: 0; }
  .dots li { width: 7px; height: 7px; border-radius: 50%; background: #d1d3d8; } .dots li.on { background: var(--accent); }
  form, .done { display: flex; flex-direction: column; gap: 10px; align-items: stretch; }
  svg { align-self: center; } h1 { margin: 0; text-align: center; font-size: 19px; }
  .sub { margin: 0 0 4px; text-align: center; color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  label .field { height: 30px; font-size: 13px; color: var(--text); } .mono { font-family: ui-monospace, monospace; letter-spacing: .05em; }
  .hint { margin: -4px 0 0; padding: 0; font-size: 11.5px; color: var(--muted); line-height: 1.4; } code, pre { font-family: ui-monospace, monospace; font-size: 11.5px; }
  .err { margin: 0; color: #d1343b; font-size: 12px; text-align: center; }
  .big { height: 34px; margin-top: 4px; font-size: 13.5px; }
  .inl { display: flex; align-items: center; gap: 8px; color: var(--text); } .num { width: 80px; }
  label.chk { flex-direction: row; align-items: center; gap: 8px; color: var(--text); font-size: 13px; }
  .meter { display: grid; grid-template-columns: repeat(3, 1fr) auto; gap: 4px; align-items: center; margin-top: -4px; font-size: 11.5px; color: var(--muted); }
  .meter i { height: 4px; border-radius: 2px; background: #dcdee2; }
  .meter.s1 i:nth-child(-n+1) { background: var(--warn); } .meter.s2 i:nth-child(-n+2), .meter.s3 i { background: var(--ok); }
  details { background: var(--view); border-radius: 10px; padding: 8px 12px; box-shadow: inset 0 0 0 .5px var(--frame); font-size: 12.5px; } summary { cursor: var(--cur-hand); }
  pre { background: var(--soft); padding: 8px; border-radius: 6px; overflow: auto; margin: 4px 0; max-height: 120px; }
</style>
