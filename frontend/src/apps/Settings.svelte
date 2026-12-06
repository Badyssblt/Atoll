<script>
  import Icon from '../components/Icon.svelte'
  import TailnetAccess from '../components/TailnetAccess.svelte'
  import ExposePanel from '../components/ExposePanel.svelte'
  import LanPanel from '../components/LanPanel.svelte'
  import { session } from '../lib/auth.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { update } from '../lib/update.svelte.js'
  import { theme, MODES } from '../lib/theme.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { prefs, ACCENTS, WALLPAPERS, DOCK_MIN, DOCK_MAX } from '../lib/prefs.svelte.js'
  import { system } from '../lib/system.svelte.js'
  import { formatBytes, formatPercent, formatDuration } from '../lib/format.js'
  import { timezones, hookSnippet, MIN_PASSWORD, SETTINGS_PANES } from '../lib/settings.js'
  import * as push from '../lib/push.js'
  const loadSecurity = () => import('../components/SecurityPanel.svelte')
  const loadUpdates = () => import('../components/SystemUpdates.svelte')   // à la demande : garde le JS au démarrage sous 300 Ko

  let values = $state(null)    // valeurs effectives { trash_days, timezone, host_write }
  let info = $state(null)      // état du serveur (lecture seule)
  let sys = $state(null)       // version d'Atoll, mise à jour disponible, état de l'OS, disques
  let draft = $state({})
  let error = $state('')
  let busy = $state(false)
  let pw = $state({ old: '', next: '', again: '', error: '', busy: false })
  const tz = timezones()
  const allowed = $derived(!session.enabled || session.admin)

  let { pane: startPane = null } = $props()   // ouvre ce volet (recherche globale)
  const PANES = SETTINGS_PANES
  let pane = $state('general')
  let q = $state('')
  const shown = $derived(PANES.filter((p) => !q.trim() || (p.label + ' ' + p.words).toLowerCase().includes(q.trim().toLowerCase())))
  const current = $derived(PANES.find((p) => p.id === pane) ?? PANES[0])
  const pick = (id) => { pane = id; q = '' }
  useMenus(() => [
    { label: 'Volets', items: PANES.map((p) => ({ label: p.label, checked: pane === p.id, run: () => pick(p.id) })) },
  ])
  $effect(() => { if (startPane && PANES.some((p) => p.id === startPane)) pane = startPane })

  async function load() {
    try {
      const r = await fetch('/api/settings')
      if (!r.ok) throw new Error(r.status === 403 ? 'denied' : 'Lecture impossible.')
      const j = await r.json()
      values = j.values
      info = j.info
      fetch('/api/system').then((r) => r.json()).then((s) => (sys = s)).catch(() => {})
      draft = { ...j.values }
      error = ''
    } catch (e) { error = e.message === 'denied' ? '' : e.message }
  }
  $effect(() => { session.role; load() })

  const POWER = {
    reboot: { ask: 'Redémarrer le serveur ?', go: 'Redémarrer', body: 'Atoll et tes services seront indisponibles quelques minutes, puis reviendront tout seuls.', done: 'Le serveur redémarre…' },
    poweroff: { ask: 'Éteindre le serveur ?', go: 'Éteindre', body: 'Le serveur ne pourra pas être rallumé depuis Atoll : il faudra l’allumer sur place.', done: 'Le serveur s’éteint…' },
  }
  let powerAsk = $state(null)  // 'reboot' | 'poweroff' en attente de confirmation
  let powerDlg = $state()
  const askPower = (a) => { powerAsk = a; powerDlg.showModal() }
  async function power() {
    const action = powerAsk
    powerDlg.close()
    try {
      const r = await fetch('/api/system/power', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, confirm: true }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Demande refusée par le serveur.')
      store.toast(POWER[action].done)
    } catch (e) { store.toast(e.message, 'err') }
  }

  const dirty = $derived(values && Object.keys(values).some((k) => values[k] !== draft[k]))
  async function save() {
    busy = true
    try {
      const changed = Object.fromEntries(Object.keys(values).filter((k) => values[k] !== draft[k]).map((k) => [k, k === 'trash_days' ? Number(draft[k]) : draft[k]]))
      const r = await fetch('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values: changed }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Enregistrement refusé.')
      values = j.values
      draft = { ...j.values }
      store.toast('Réglages enregistrés')
    } catch (e) { store.toast(e.message, 'err') } finally { busy = false }
  }

  async function changePassword(e) {
    e.preventDefault()
    pw.error = ''
    if (pw.next.length < MIN_PASSWORD) return (pw.error = `Mot de passe : ${MIN_PASSWORD} caractères au minimum.`)
    if (pw.next !== pw.again) return (pw.error = 'Les deux mots de passe ne sont pas identiques.')
    pw.busy = true
    try {
      const r = await fetch('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ old: pw.old, new: pw.next }) })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Changement refusé.')
      pw = { old: '', next: '', again: '', error: '', busy: false }
      store.toast('Mot de passe modifié')
    } catch (err) { pw.error = err.message; pw.busy = false }
  }
  const snippet = $derived(info?.hook?.configured && info.hook.token ? hookSnippet(location.origin, info.hook.token, info.install_dir) : null)
  async function copy(t) { try { await navigator.clipboard.writeText(t); store.toast('Copié') } catch { store.toast('Copie impossible dans ce navigateur', 'err') } }
  let fileEl = $state()
  async function importWall(e) {
    const f = e.currentTarget.files?.[0]
    e.currentTarget.value = ''
    if (!f) return
    try { await prefs.importImage(f); store.toast('Fond d’écran modifié') } catch (err) { store.toast(err.message, 'err') }
  }
  // Notifications push de cet appareil
  const pushBlock = push.blocker()
  let pushState = $state(null)   // { subscribed, devices }
  let pushBusy = $state(false)
  const pushLoad = () => push.status().then((s) => (pushState = s)).catch(() => {})
  $effect(() => { if (pane === 'notifications' && !pushBlock && allowed) pushLoad() })
  async function pushToggle() {
    pushBusy = true
    try { await (pushState?.subscribed ? push.disable() : push.enable()); await pushLoad() }
    catch (e) { store.toast(e.message, 'err') }
    pushBusy = false
  }
  async function pushTest() {
    const r = await push.test().catch(() => ({ sent: 0 }))
    store.toast(r.sent ? 'Notification envoyée' : 'Aucun appareil n’a reçu la notification', r.sent ? 'ok' : 'err')
  }

  const yes = (b) => (b ? 'Actif' : 'Désactivé')
  const ver = $derived(update.info ?? sys)
  const disks = $derived((system.data?.disks ?? []).filter((k) => !k.error))
</script>

{#snippet row(label, hint)}
  <div class="l"><b>{label}</b>{#if hint}<small>{hint}</small>{/if}</div>
{/snippet}

<div class="st">
  <nav class="side" aria-label="Catégories">
    <input class="find" type="search" placeholder="Rechercher" bind:value={q} aria-label="Rechercher un réglage"
           onkeydown={(e) => e.key === 'Enter' && shown[0] && pick(shown[0].id)}>
    {#each shown as p (p.id)}
      <button class:on={pane === p.id && !q} onclick={() => pick(p.id)}>
        <span class="ico"><Icon name={p.icon} size={15} /></span>{p.label}
      </button>
    {:else}
      <p class="none">Aucun réglage ne correspond.</p>
    {/each}
  </nav>

  <div class="main">
    <header class="top" data-drag><h1>{current.label}</h1></header>
    <div class="scroll">
      {#if !allowed}
        <div class="gate"><p>Les réglages sont réservés à l’administrateur.</p><button class="btn primary" onclick={() => (shell.login = true)}>Se connecter</button></div>
      {:else if error}<div class="banner" role="alert">{error}</div>
      {:else if !values}<p class="hint">Lecture des réglages…</p>

      {:else if pane === 'general'}
        <h2>À propos de ce serveur</h2>
        <div class="grp">
          {#if sys?.os}<div class="r">{@render row('Système')}<span class="v">{sys.os}</span></div>{/if}
          <div class="r">{@render row('Atoll')}<span class="v">{ver?.version ?? '—'}</span></div>
          {#if system.data?.uptime != null}<div class="r">{@render row('Allumé depuis')}<span class="v">{formatDuration(system.data.uptime)}</span></div>{/if}
          <div class="r">{@render row('Connexion administrateur')}<span class="v">{yes(info.login)}</span></div>
          <div class="r">{@render row('Terminal (tmux)')}<span class="v">{yes(info.terminal)}</span></div>
          <div class="r">{@render row('Centre d’apps')}<span class="v">{yes(info.store)}</span></div>
          <div class="r">{@render row('Mode lecture seule')}<span class="v">{info.read_only ? 'Oui' : 'Non'}</span></div>
        </div>

        <h2>Date et heure</h2>
        <div class="grp">
          <div class="r">{@render row('Fuseau horaire')}
            <select class="field" bind:value={draft.timezone}>{#each (tz.all.includes(draft.timezone) ? tz.all : [draft.timezone, ...tz.all]) as z}<option value={z}>{z}</option>{/each}</select></div>
        </div>

        <h2>Alimentation</h2>
        <div class="grp">
          {#if sys?.power}
            <div class="r">{@render row('Redémarrer le serveur')}<button class="btn" onclick={() => askPower('reboot')}>Redémarrer…</button></div>
            <div class="r">{@render row('Éteindre le serveur', 'Il faudra l’allumer sur place')}<button class="btn danger" onclick={() => askPower('poweroff')}>Éteindre…</button></div>
          {:else}
            <div class="r">{@render row('Redémarrer et éteindre', info.read_only ? 'Désactivé : mode lecture seule' : 'Relance la commande d’installation sur le serveur pour l’activer')}<span class="v">Indisponible</span></div>
          {/if}
        </div>
        <p class="foot">Montages, ports et accès à Docker : commande <code>atoll</code> sur le serveur.</p>

      {:else if pane === 'appearance'}
        <h2>Thème</h2>
        <div class="grp pad modes" role="radiogroup" aria-label="Thème">
          {#each Object.entries(MODES) as [k, label]}
            <button class="mode" class:on={theme.mode === k} role="radio" aria-checked={theme.mode === k} onclick={() => theme.set(k)}>
              <span class="thumb {k}" aria-hidden="true"><i></i><i></i></span>{label}
            </button>
          {/each}
        </div>

        <h2>Couleur d’accentuation</h2>
        <div class="grp pad swatches" role="radiogroup" aria-label="Couleur d’accentuation">
          {#each ACCENTS as a}
            <button class="sw" class:on={prefs.accent === a.id} role="radio" aria-checked={prefs.accent === a.id} aria-label={a.label} title={a.label}
                    style:background={a.color} onclick={() => prefs.set({ accent: a.id })}></button>
          {/each}
        </div>

        <h2>Fond d’écran</h2>
        <div class="grp pad walls" role="radiogroup" aria-label="Fond d’écran">
          {#each WALLPAPERS as w}
            <button class="wall" class:on={prefs.wallpaper === w.id} role="radio" aria-checked={prefs.wallpaper === w.id} onclick={() => prefs.set({ wallpaper: w.id })}>
              <span class="prev" style:filter={w.filter}></span>{w.label}
            </button>
          {/each}
          <button class="wall" class:on={prefs.wallpaper === 'custom'} role="radio" aria-checked={prefs.wallpaper === 'custom'} disabled={!prefs.customUrl}
                  onclick={() => prefs.set({ wallpaper: 'custom' })}>
            <span class="prev img" style:background-image={prefs.customUrl ? `url(${prefs.customUrl})` : null}>{#if !prefs.customUrl}<Icon name="image" size={18} />{/if}</span>Mon image
          </button>
        </div>
        <div class="acts">
          <input bind:this={fileEl} type="file" accept="image/*" hidden onchange={importWall}>
          <button class="btn" onclick={() => fileEl.click()}>Choisir une image…</button>
          {#if prefs.customUrl}<button class="btn" onclick={() => prefs.removeImage()}>Supprimer l’image</button>{/if}
        </div>

      {:else if pane === 'desktop'}
        <h2>Dock</h2>
        <div class="grp">
          <div class="r">{@render row('Taille des icônes', `${prefs.dock} px`)}
            <input class="range" type="range" min={DOCK_MIN} max={DOCK_MAX} step="2" value={prefs.dock} aria-label="Taille des icônes du Dock"
                   oninput={(e) => prefs.set({ dock: Number(e.currentTarget.value) })}></div>
          <div class="r">{@render row('Agrandissement au survol')}
            <button class="switch" role="switch" aria-checked={prefs.magnify} aria-label="Agrandissement au survol" onclick={() => prefs.set({ magnify: !prefs.magnify })}></button></div>
          <div class="r">{@render row('Apps épinglées')}<button class="btn" onclick={() => { wm.resetPins(); store.toast('Dock réinitialisé') }}>Réinitialiser</button></div>
        </div>
        <h2>Bureau</h2>
        <div class="grp">
          <div class="r">{@render row('Widgets')}
            <button class="switch" role="switch" aria-checked={theme.widgets} aria-label="Widgets du bureau" onclick={() => theme.toggleWidgets()}></button></div>
        </div>
        <div class="acts"><button class="btn" onclick={() => { prefs.reset(); theme.set('auto'); store.toast('Apparence réinitialisée') }}>Rétablir l’apparence par défaut</button></div>

      {:else if pane === 'network'}
        <h2>Tailnet</h2>
        <div class="embed grp pad"><TailnetAccess /></div>
        <h2>Exposer sur Internet</h2>
        <div class="embed grp pad"><ExposePanel /></div>

      {:else if pane === 'lan'}
        <h2>Ports en écoute</h2>
        <div class="embed grp pad"><LanPanel part="ports" /></div>
        <h2>Appareils du réseau</h2>
        <div class="embed grp pad"><LanPanel part="devices" /></div>
        <h2>Débit</h2>
        <div class="embed grp pad"><LanPanel part="speed" /></div>
        <h2>Pare-feu</h2>
        <div class="embed grp pad"><LanPanel part="firewall" /></div>

      {:else if pane === 'security'}
        {#if session.enabled}
          <h2>Compte</h2>
          <div class="grp">
            <div class="r">{@render row('Connecté en tant que', session.user)}<button class="btn" onclick={() => session.logout()}>Se déconnecter</button></div>
          </div>
          <h2>Mot de passe</h2>
          {#if info.env_password}
            <div class="grp pad"><p class="hint0">Le mot de passe est défini par <code>ADMIN_PASSWORD</code> : modifie-le dans la configuration du serveur.</p></div>
          {:else}
            <form class="grp" onsubmit={changePassword}>
              <div class="r">{@render row('Actuel')}<input class="field" type="password" bind:value={pw.old} autocomplete="current-password"></div>
              <div class="r">{@render row('Nouveau', `${MIN_PASSWORD} caractères au minimum`)}<input class="field" type="password" bind:value={pw.next} autocomplete="new-password"></div>
              <div class="r">{@render row('Confirmer')}<input class="field" type="password" bind:value={pw.again} autocomplete="new-password"></div>
              <div class="r end">{#if pw.error}<span class="err" role="alert">{pw.error}</span>{/if}<button class="btn primary" disabled={pw.busy || !pw.old || !pw.next}>Changer le mot de passe</button></div>
            </form>
          {/if}
          {#if session.admin}<div class="embed grp pad">{#await loadSecurity() then m}<m.default />{/await}</div>{/if}
        {:else}
          <div class="grp pad"><p class="hint0">La connexion administrateur n’est pas activée sur ce serveur.</p></div>
        {/if}

      {:else if pane === 'storage'}
        <h2>Volumes</h2>
        <div class="grp">
          {#each disks as k}
            <div class="r">{@render row(k.label, `${formatBytes(k.free)} libres sur ${formatBytes(k.total)}`)}
              <span class="usage"><span class="meter"><span class:warn={k.percent >= 75} class:hot={k.percent >= 90} style:width="{k.percent}%"></span></span><b>{formatPercent(k.percent)}</b></span></div>
          {:else}
            <div class="r">{@render row('Aucun volume lisible')}<span class="v">—</span></div>
          {/each}
        </div>
        <h2>Corbeille</h2>
        <div class="grp">
          <div class="r">{@render row('Vider automatiquement après')}
            <span class="inl"><input class="field num" type="number" min="1" max="365" bind:value={draft.trash_days}> jours</span></div>
        </div>
        {#if info.host_mounted}
          <h2>Disque du serveur</h2>
          <div class="grp">
            <div class="r">{@render row('Autoriser l’écriture', info.host_writable ? '' : 'Monté en lecture seule')}
              <button class="switch" role="switch" aria-checked={!!draft.host_write} disabled={!info.host_writable || info.read_only} aria-label="Autoriser l’écriture sur le disque du serveur" onclick={() => (draft.host_write = !draft.host_write)}></button></div>
          </div>
          {#if !info.host_writable}<p class="foot">Pour l’autoriser : <code>atoll reconfigure --disk-write</code> sur le serveur.</p>{/if}
        {/if}

      {:else if pane === 'updates'}
        <h2>Atoll</h2>
        <div class="grp">
          <div class="r">{@render row('Version installée', ver?.update_available ? `${ver.latest} disponible` : ver?.update_available === false ? 'À jour' : '')}
            <span class="v">{ver?.version ?? '—'}</span>
            {#if ver?.update_available}
              {#if sys?.power && !update.card}<button class="btn primary" onclick={() => update.ask()}>Mettre à jour…</button>
              {:else if !sys?.power}<span class="v">Lance <code>atoll update</code></span>{/if}
            {/if}</div>
        </div>
        {#if allowed && sys?.os}
          <h2>Système</h2>
          <div class="grp pad embed">{#await loadUpdates() then m}<m.default onreboot={sys.power ? () => askPower('reboot') : null} />{/await}</div>
        {/if}

      {:else if pane === 'notifications'}
        <div class="grp">
          {#if pushBlock}
            <div class="r">{@render row('Cet appareil', pushBlock)}</div>
          {:else}
            <div class="r">{@render row('Cet appareil', 'Alertes du serveur et demandes de permission de Claude')}
              <button class="btn" class:primary={!pushState?.subscribed} disabled={pushBusy || !pushState}
                      onclick={pushToggle}>{pushState?.subscribed ? 'Désactiver' : 'Activer'}</button></div>
          {/if}
          <div class="r">{@render row('Appareils abonnés')}<span class="v">{pushState?.devices ?? '—'}</span>
            {#if pushState?.devices}<button class="btn" onclick={pushTest}>Tester</button>{/if}</div>
        </div>

      {:else if pane === 'claude'}
        <div class="grp">
          <div class="r">{@render row('Claude Code', info.claude ? (info.hook.configured ? 'Demandes de permission reçues dans Atoll' : 'Sans jeton de permission') : '')}<span class="v">{yes(info.claude)}</span></div>
        </div>
        {#if snippet}
          <h2>Recevoir les demandes de permission</h2>
          <div class="grp pad">
            <p class="hint0">Sur le serveur, dans le terminal qui lance Claude Code :</p>
            <pre>{snippet.env}</pre><button class="btn" onclick={() => copy(snippet.env)}>Copier</button>
            <p class="hint0">Puis dans <code>~/.claude/settings.json</code> :</p>
            <pre>{snippet.json}</pre><button class="btn" onclick={() => copy(snippet.json)}>Copier</button>
          </div>
        {/if}
      {/if}
    </div>

    {#if dirty}
      <footer class="bar" role="region" aria-label="Modifications en attente">
        <span>Modifications non enregistrées</span>
        <button class="btn" onclick={() => (draft = { ...values })}>Annuler</button>
        <button class="btn primary" disabled={busy} onclick={save}>Enregistrer</button>
      </footer>
    {/if}
  </div>
</div>

<dialog bind:this={powerDlg} aria-labelledby="pw-title">
  {#if powerAsk}
    <div class="msg">
      <p id="pw-title"><b>{POWER[powerAsk].ask}</b></p>
      <p>{POWER[powerAsk].body}</p>
    </div>
    <footer><button class="btn" onclick={() => powerDlg.close()}>Annuler</button><button class="btn danger" onclick={power}>{POWER[powerAsk].go}</button></footer>
  {/if}
</dialog>

<style>
  dialog { width: min(320px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog .msg p { margin: 0 0 8px; line-height: 1.4; font-size: 12px; color: var(--muted); }
  dialog .msg b { color: var(--text); font-size: 13px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }

  .st { height: 100%; display: flex; background: var(--win); }
  /* Barre latérale flottante : les feux de la fenêtre se posent sur sa partie haute. */
  .side { flex: none; width: 214px; display: flex; flex-direction: column; gap: 2px; margin: 8px 0 8px 8px; padding: 48px 8px 10px; border-radius: 16px; overflow-y: auto;
          background: var(--side-solid); box-shadow: var(--glass-rim); }
  .find { margin: 0 2px 8px; height: 28px; padding: 0 12px; border: 0; border-radius: 999px; background: color-mix(in srgb, var(--text) 8%, transparent); outline: 0; font: inherit; font-size: 12.5px; color: var(--text); }
  .find:focus { box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 35%, transparent); }
  .side button { display: flex; align-items: center; gap: 9px; height: 34px; padding: 0 8px; border: 0; border-radius: var(--radius-item); background: transparent; color: var(--text); text-align: left; cursor: var(--cur-arrow); }
  .side button:hover { background: rgba(0,0,0,.05); }
  .side button.on { background: var(--accent); color: #fff; font-weight: 600; }
  /* Glyphes sobres, de la couleur du texte : pas de pastille colorée. */
  .ico { flex: none; display: grid; place-items: center; width: 18px; opacity: .6; }
  .side button.on .ico { opacity: 1; }
  .none { margin: 8px; color: var(--muted); font-size: 12px; }

  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; position: relative; }
  .top { flex: none; display: flex; align-items: center; height: 52px; padding: 0 28px; }
  h1 { margin: 0; font-size: 22px; font-weight: 800; letter-spacing: -.02em; }
  .scroll { flex: 1; min-height: 0; overflow: auto; padding: 0 28px 28px; }
  h2 { margin: 22px 4px 8px; font-size: 14px; font-weight: 700; } h2:first-child { margin-top: 4px; }
  .grp { max-width: 600px; border-radius: 18px; background: var(--soft); overflow: hidden; }
  .grp.pad { padding: 16px 18px; }
  .r { display: flex; align-items: center; gap: 14px; min-height: 48px; padding: 8px 16px; }
  .r + .r { border-top: .5px solid var(--line); }
  .r.end { justify-content: flex-end; }
  .l { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
  .l b { font-weight: 600; } .l small { color: var(--muted); font-size: 12px; line-height: 1.35; }
  .v { color: var(--muted); text-align: right; } .v :global(code) { color: var(--text); }
  .foot { max-width: 600px; margin: 8px 6px 0; color: var(--muted); font-size: 12px; line-height: 1.5; }
  .hint { padding: 16px; color: var(--muted); }
  .hint0 { margin: 0 0 8px; color: var(--muted); line-height: 1.5; }
  .acts { max-width: 600px; margin-top: 18px; }
  .gate { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; height: 100%; min-height: 240px; color: var(--muted); }
  .banner { background: var(--tone-bad-bg); color: var(--tone-bad-fg); padding: 8px 12px; border-radius: 12px; }
  .err { color: #d1343b; font-size: 12px; margin-right: auto; }
  .field { height: 28px; max-width: 260px; }
  .num { width: 76px; } .inl { display: flex; gap: 8px; align-items: center; color: var(--muted); }
  form.grp .field { width: 220px; }
  pre { background: var(--view); padding: 10px 12px; border-radius: 10px; overflow: auto; margin: 0 0 8px; font-size: 11.5px; }
  .embed :global(h2) { display: none; }
  .embed :global(h3) { margin: 16px 0 6px; font-size: 13px; }
  .embed :global(td) { border-top-color: var(--line) !important; }

  /* Interrupteur */
  .switch { position: relative; flex: none; width: 38px; height: 22px; padding: 0; border: 0; border-radius: 999px; background: color-mix(in srgb, var(--text) 22%, transparent); transition: background .15s; cursor: var(--cur-arrow); }
  .switch::after { content: ''; position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,.3); transition: transform .15s; }
  .switch[aria-checked='true'] { background: var(--accent); }
  .switch[aria-checked='true']::after { transform: translateX(16px); }
  .switch:disabled { opacity: .4; }
  .range { width: 190px; accent-color: var(--accent); }

  /* Thème : vignettes */
  .modes { display: flex; gap: 14px; }
  .mode { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 0; border: 0; background: transparent; color: var(--text); cursor: var(--cur-arrow); font-size: 12px; }
  .thumb { position: relative; display: block; width: 96px; height: 62px; border-radius: 10px; overflow: hidden; background: #f4f5f8; box-shadow: 0 0 0 .5px rgba(0,0,0,.25); }
  .thumb i { position: absolute; left: 10px; right: 10px; height: 8px; border-radius: 3px; background: rgba(0,0,0,.14); } .thumb i:first-child { top: 16px; } .thumb i:last-child { top: 32px; right: 34px; }
  .thumb.dark { background: #2a2a2f; } .thumb.dark i { background: rgba(255,255,255,.2); }
  .thumb.auto { background: linear-gradient(105deg, #f4f5f8 50%, #2a2a2f 50%); } .thumb.auto i { background: rgba(128,128,128,.35); }
  .mode.on .thumb { box-shadow: 0 0 0 2.5px var(--accent); } .mode.on { font-weight: 600; }

  .swatches { display: flex; gap: 12px; }
  .sw { width: 26px; height: 26px; padding: 0; border: 0; border-radius: 50%; cursor: var(--cur-arrow); box-shadow: inset 0 0 0 .5px rgba(0,0,0,.2); }
  .sw.on { box-shadow: 0 0 0 2px var(--soft), 0 0 0 4px var(--text); }

  .walls { display: flex; flex-wrap: wrap; gap: 14px; }
  .wall { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 0; border: 0; background: transparent; color: var(--text); cursor: var(--cur-arrow); font-size: 12px; }
  .prev { display: block; width: 100px; height: 64px; border-radius: 10px; background: linear-gradient(#0f3a7a, #2f74c8 45%, #7fb8ec 75%, #2d6fc0 76%, #16437f); box-shadow: 0 0 0 .5px rgba(0,0,0,.25); }
  .prev.img { display: grid; place-items: center; background-size: cover; background-position: center; background-color: var(--view); color: var(--muted); }
  .wall:disabled { opacity: .55; }
  .acts { display: flex; gap: 8px; }
  .wall.on .prev { box-shadow: 0 0 0 2.5px var(--accent); } .wall.on { font-weight: 600; }

  .usage { display: flex; align-items: center; gap: 10px; } .usage b { width: 42px; text-align: right; font-variant-numeric: tabular-nums; }
  .meter { display: block; width: 140px; height: 6px; border-radius: 999px; background: color-mix(in srgb, var(--text) 12%, transparent); overflow: hidden; }
  .meter span { display: block; height: 100%; border-radius: 999px; background: var(--accent); } .meter .warn { background: var(--warn); } .meter .hot { background: var(--bad); }

  /* Barre d'enregistrement flottante */
  .bar { position: absolute; left: 28px; right: 28px; bottom: 14px; max-width: 600px; display: flex; align-items: center; justify-content: flex-end; gap: 8px; padding: 8px 8px 8px 16px; border-radius: 999px;
         background: var(--glass-solid); box-shadow: var(--glass-rim), var(--glass-lift); }
  .bar span { margin-right: auto; font-weight: 600; }
  :global(:root[data-theme='dark']) .side button:hover { background: rgba(255,255,255,.07); }
  @media (max-width: 767px) { .side { width: 150px; } .scroll, .top { padding-left: 14px; padding-right: 14px; } .r { flex-wrap: wrap; } }
</style>
