<script>
  import { session } from '../lib/auth.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { store } from '../lib/store.svelte.js'

  let dlg = $state()
  let user = $state('admin')
  let password = $state('')
  let error = $state('')
  let busy = $state(false)
  let needCode = $state(false)
  let code = $state('')

  $effect(() => {
    if (shell.login && !dlg.open) { password = ''; code = ''; needCode = false; error = ''; dlg.showModal() }
    if (!shell.login && dlg.open) dlg.close()
  })
  const close = () => (shell.login = false)

  async function submit(e) {
    e.preventDefault()
    busy = true
    error = ''
    try {
      await session.login(user.trim(), password, code.trim())
      store.toast(`Connecté en tant que ${session.user}`)
      close()
    } catch (err) {
      needCode = !!err.needsCode || needCode
      error = err.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : err.needsCode ? '' : err.message
      if (error) { dlg.classList.remove('shake'); void dlg.offsetWidth; dlg.classList.add('shake') }  // refus : la boîte secoue la tête
    } finally {
      busy = false
      if (!needCode) password = ''
    }
  }
</script>

<dialog bind:this={dlg} oncancel={close} aria-labelledby="lg-title">
  <form onsubmit={submit}>
    <svg width="56" height="56" viewBox="0 0 56 56" aria-hidden="true"><circle cx="28" cy="28" r="26" fill="#c7c7cc"/><circle cx="28" cy="22" r="9" fill="#fff"/><path d="M10 46c3-10 10-14 18-14s15 4 18 14a26 26 0 0 1-36 0z" fill="#fff"/></svg>
    <h2 id="lg-title">Connexion administrateur</h2>
    <p class="sub">Donne accès à tout le disque du serveur, hors secrets. Chaque action est inscrite au journal.</p>
    <label>Identifiant<input class="field" bind:value={user} autocomplete="username" required></label>
    <label>Mot de passe<input class="field" type="password" bind:value={password} autocomplete="current-password" required></label>
    {#if needCode}<label>Code à 6 chiffres<input class="field" bind:value={code} inputmode="numeric" autocomplete="one-time-code" maxlength="7" required></label>{/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if session.oidc}<a class="btn sso" href="/api/auth/oidc/login">Se connecter avec Authentik</a>{/if}
    <div class="row">
      <button type="button" class="btn" onclick={close}>Annuler</button>
      <button class="btn primary" disabled={busy || !password || (needCode && !code.trim())}>{busy ? 'Connexion…' : 'Se connecter'}</button>
    </div>
  </form>
</dialog>

<style>
  dialog { width: min(320px, calc(100vw - 24px)); }
  @supports (backdrop-filter: blur(1px)) { dialog { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  form { display: flex; flex-direction: column; align-items: stretch; gap: 10px; padding: 24px 24px 20px; }
  svg { align-self: center; }
  .sso { text-align: center; text-decoration: none; }
  h2 { margin: 0; text-align: center; font-size: 15px; }
  .sub { margin: -4px 0 4px; text-align: center; font-size: 12px; color: var(--muted); line-height: 1.4; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  label .field { height: 32px; color: var(--text); font-size: 13px; }
  .err { margin: 0; color: #d1343b; font-size: 12px; }
  .row { display: flex; gap: 8px; margin-top: 4px; }
  .row .btn { flex: 1; height: 32px; }
</style>
