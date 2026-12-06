<script>
  import { onMount } from 'svelte'
  import { store } from '../lib/store.svelte.js'
  import { session } from '../lib/auth.svelte.js'
  import { deviceName, groupSecret } from '../lib/security.js'

  let d = $state(null)
  let setup = $state(null)          // { secret, uri } pendant l'activation
  let form = $state({ password: '', code: '' })
  let off = $state({ open: false, password: '' })
  let busy = $state(false)

  async function api(url, method = 'GET', body) {
    try {
      const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      const j = await r.json().catch(() => ({}))
      return r.ok ? j : { error: typeof j.detail === 'string' ? j.detail : 'Refusé' }
    } catch { return { error: 'Le serveur ne répond pas.' } }
  }
  const load = async () => { const j = await api('/api/auth/sessions'); if (!j.error) d = j; const o = await api('/api/auth/oidc'); if (!o.error) { sso = o; group = o.group } }
  onMount(load)
  let sso = $state(null)            // état de la connexion Authentik : { configured, group, default_group }
  let group = $state('')
  async function connectSso(e) {
    e.preventDefault(); busy = true
    const j = await api('/api/auth/oidc/connect', 'POST', { group: group.trim(), confirm: true })
    busy = false
    if (j.error) return store.toast(j.error, 'err')
    store.toast('Connexion avec Authentik activée'); session.refresh(); load()
  }
  async function disconnectSso() {
    const j = await api('/api/auth/oidc', 'DELETE')
    store.toast(j.error ?? 'Connexion avec Authentik retirée', j.error ? 'err' : undefined); session.refresh(); load()
  }

  async function start() { const j = await api('/api/auth/2fa/start', 'POST'); if (j.error) store.toast(j.error, 'err'); else { setup = j; form = { password: '', code: '' } } }
  async function enable(e) {
    e.preventDefault(); busy = true
    const j = await api('/api/auth/2fa/enable', 'POST', { password: form.password, secret: setup.secret, code: form.code })
    busy = false
    if (j.error) return store.toast(j.error, 'err')
    setup = null; store.toast('Double authentification activée'); load()
  }
  async function disable(e) {
    e.preventDefault(); busy = true
    const j = await api('/api/auth/2fa/disable', 'POST', { password: off.password })
    busy = false
    if (j.error) return store.toast(j.error, 'err')
    off = { open: false, password: '' }; store.toast('Double authentification désactivée'); load()
  }
  async function revoke(s) {
    const j = await api(`/api/auth/sessions/${s.id}`, 'DELETE')
    if (j.error) return store.toast(j.error, 'err')
    if (s.current) return session.refresh()
    load()
  }
  async function others() {
    const j = await api('/api/auth/sessions/revoke-others', 'POST')
    store.toast(j.error ?? `${j.revoked} appareil(s) déconnecté(s)`, j.error ? 'err' : undefined)
    load()
  }
  const when = (t) => new Date(t * 1000).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
</script>

{#if d}
  {#if sso}
    <h3>Connexion avec Authentik</h3>
    <p class="hint">Se connecter à Atoll avec son compte Authentik. Seuls les membres du groupe ci-dessous deviennent administrateurs ; les autres comptes sont refusés. Atoll crée lui-même l'application dans Authentik. Il faut avoir ouvert Atoll par l'adresse que tu utilises d'habitude (la même que dans la barre d'adresse maintenant).</p>
    <form onsubmit={connectSso}>
      <label>Groupe Authentik des administrateurs<input class="field" bind:value={group} placeholder={sso.default_group} required></label>
      <div class="row">
        <button class="btn primary" disabled={busy || !group.trim()}>{sso.configured ? 'Mettre à jour' : 'Activer'}</button>
        {#if sso.configured}<button type="button" class="btn" onclick={disconnectSso}>Retirer</button>{/if}
      </div>
    </form>
    {#if sso.configured}<p class="hint">Activée : la fenêtre de connexion propose « Se connecter avec Authentik ».</p>{/if}
  {/if}
  <h3>Double authentification</h3>
  {#if d.totp}
    <p class="hint">Activée : la connexion demande un code à 6 chiffres.</p>
    {#if off.open}
      <form onsubmit={disable}><label>Mot de passe<input class="field" type="password" bind:value={off.password} autocomplete="current-password" required></label>
        <div class="row"><button type="button" class="btn" onclick={() => (off = { open: false, password: '' })}>Annuler</button><button class="btn danger" disabled={busy}>Désactiver</button></div></form>
    {:else}<div class="row"><button class="btn" onclick={() => (off.open = true)}>Désactiver…</button></div>{/if}
  {:else if setup}
    <p class="hint">Dans ton application d'authentification (Aegis, Google Authenticator, 1Password…), ajoute un compte « à la main » avec cette clé, puis entre le code qu'elle affiche.</p>
    <p class="key mono">{groupSecret(setup.secret)}</p>
    <form onsubmit={enable}>
      <label>Code à 6 chiffres<input class="field" bind:value={form.code} inputmode="numeric" autocomplete="one-time-code" maxlength="7" required></label>
      <label>Ton mot de passe<input class="field" type="password" bind:value={form.password} autocomplete="current-password" required></label>
      <div class="row"><button type="button" class="btn" onclick={() => (setup = null)}>Annuler</button><button class="btn primary" disabled={busy}>Activer</button></div>
    </form>
  {:else}
    <p class="hint">Facultative : ajoute un code à usage unique à la connexion.</p>
    <div class="row"><button class="btn" onclick={start}>Activer…</button></div>
  {/if}

  <h3>Appareils connectés</h3>
  <ul>
    {#each d.sessions as s (s.id)}
      <li><span><b>{deviceName(s.ua)}</b>{s.current ? ' (cet appareil)' : ''}<small>{s.ip} · depuis le {when(s.created)}</small></span>
        <button class="btn" onclick={() => revoke(s)}>{s.current ? 'Me déconnecter' : 'Déconnecter'}</button></li>
    {/each}
  </ul>
  {#if d.sessions.length > 1}<div class="row"><button class="btn" onclick={others}>Déconnecter tous les autres</button></div>{/if}
{/if}

<style>
  h3 { margin: 16px 0 4px; font-size: 13px; } .hint { margin: 0 0 8px; color: var(--muted); font-size: 12px; line-height: 1.45; }
  form { display: flex; flex-direction: column; gap: 8px; } label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  .row { display: flex; gap: 8px; margin: 6px 0; } .key { padding: 8px 10px; background: var(--soft); border-radius: 8px; user-select: all; letter-spacing: .06em; word-break: break-all; margin: 0 0 8px; }
  .mono { font-family: ui-monospace, monospace; font-size: 13px; }
  ul { list-style: none; margin: 0; padding: 0; } li { display: flex; align-items: center; gap: 10px; padding: 6px 0; border-bottom: .5px solid var(--line); }
  li span { flex: 1; min-width: 0; display: flex; flex-direction: column; } small { color: var(--muted); font-size: 11.5px; }
</style>
