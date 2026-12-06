<script>
  import { traefik as t } from '../lib/traefik.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { validDomain, hostErrors, routesPayload, addressOf } from '../lib/traefik.js'

  let { httpPort = null, httpsPort = null } = $props()

  let domain = $state('')
  let rows = $state([])
  let busy = $state(false)
  let err = $state('')
  let touched = $state(false)
  let report = $state(null)
  let checking = $state(false)

  $effect(() => { t.refresh() })
  // Les lignes locales suivent le serveur ; on ne les écrase pas pendant l'édition.
  $effect(() => { domain = t.domain })
  $effect(() => { rows = t.services.map((s) => ({ ...s })) })

  const errors = $derived(hostErrors(rows))
  const domainOk = $derived(validDomain(domain))
  const dirty = $derived(JSON.stringify(routesPayload(rows)) !== JSON.stringify(routesPayload(t.services)))
  const portSuffix = $derived(httpPort ? `:${httpPort}` : '')

  async function saveDomain() {
    busy = true; err = ''
    try { await t.setDomain(domain.trim().toLowerCase()); store.toast('Domaine enregistré') } catch (e) { err = e.message } finally { busy = false }
  }
  const LABELS = { domain: 'Domaine choisi', traefik: 'Traefik répond', dns: 'DNS du tailnet répond', routes: 'Adresses servies par Traefik',
                   tailscale: 'Tailscale envoie ce domaine au DNS (à faire dans la console Tailscale)' }
  async function verify() {
    checking = true; err = ''
    try { report = await t.check() } catch (e) { err = e.message } finally { checking = false }
  }
  async function toggleHttps(on) {
    busy = true; err = ''
    try { await t.setHttps(on); store.toast(on ? 'HTTPS activé' : 'HTTPS désactivé') } catch (e) { err = e.message } finally { busy = false }
  }
  async function apply() {
    touched = true
    if (Object.keys(errors).length) return
    busy = true; err = ''
    try { await t.saveRoutes(routesPayload(rows)); store.toast('Adresses appliquées') } catch (e) { err = e.message } finally { busy = false }
  }
</script>

<section aria-label="Adresses">
  <h3>Adresses</h3>
  <p class="muted small">Un nom par service au lieu d'un port. Demande aussi l'app « DNS du tailnet » ; « Vérifier » dit ce qui manque.</p>
  {#if t.error}<p class="err" role="alert">{t.error}</p>{/if}

  <form onsubmit={(e) => { e.preventDefault(); saveDomain() }}>
    <label>
      <span>Domaine</span>
      <span class="row">
        <input class="field" bind:value={domain} placeholder="maison.fr" disabled={!t.enabled || busy} aria-invalid={domain !== '' && !domainOk}>
        <button class="btn" disabled={!t.enabled || busy || domain === t.domain || (domain !== '' && !domainOk)}>Enregistrer</button>
      </span>
      {#if domain !== '' && !domainOk}<small class="err">Exemple : maison.fr</small>{/if}
    </label>
  </form>

  {#if !t.enabled && t.loaded}
    <p class="note">Les adresses sont désactivées : {store.readOnly ? 'mode lecture seule.' : "mets Atoll à jour (commande « atoll update »)."}</p>
  {:else if !t.domain}
    <p class="muted small">Choisis un domaine pour proposer des adresses à tes services.</p>
  {:else}
    <table>
      <caption>Services avec un port publié ({rows.filter((r) => r.on).length} avec adresse)</caption>
      <tbody>
        {#each rows as r (r.key)}
          <tr>
            <td><input type="checkbox" bind:checked={r.on} disabled={!t.enabled || busy} aria-label="Adresse pour {r.name}"></td>
            <td>{r.name}<small class="muted"> :{r.port}</small></td>
            <td>
              {#if r.on}
                <input class="field host" bind:value={r.host} disabled={busy} aria-label="Nom de {r.name}" aria-invalid={touched && !!errors[r.key]}>
                <small class="mono">.{t.domain}{portSuffix}</small>
                {#if touched && errors[r.key]}<small class="err">{errors[r.key]}</small>{/if}
              {:else}<small class="muted">{addressOf(r.host, t.domain)}</small>{/if}
            </td>
          </tr>
        {:else}
          <tr><td colspan="3" class="muted">Aucun service ne publie de port.</td></tr>
        {/each}
      </tbody>
    </table>
    {#if err}<p class="err" role="alert">{err}</p>{/if}
    <div class="actions"><button class="btn primary" disabled={!t.enabled || busy || !dirty} onclick={apply}>Appliquer</button></div>
    <h3>HTTPS</h3>
    <label class="check">
      <input type="checkbox" checked={t.https.on} disabled={!t.enabled || busy} onchange={(e) => toggleHttps(e.currentTarget.checked)}>
      <span>Chiffrer les adresses{#if t.https.on && t.https.expires}<small class="muted"> (certificat valable jusqu'au {t.https.expires})</small>{/if}</span>
    </label>
    {#if t.https.on}
      <p class="muted small">Atoll crée une autorité locale limitée à <span class="mono">{t.domain}</span> et signe le certificat de Traefik. Installe-la une fois sur chaque appareil, sinon le navigateur affiche un avertissement. Adresses en HTTPS sur le port {httpsPort ?? 'HTTPS de Traefik'}.</p>
      <div class="actions"><a class="btn" href="/api/traefik/ca.pem" download="atoll-ca.pem">Télécharger l'autorité (.pem)</a></div>
      <p class="muted small">Si le domaine change, une nouvelle autorité est créée : à réinstaller.</p>
    {/if}

    <h3>Vérification</h3>
    <div class="actions"><button class="btn" onclick={verify} disabled={checking}>{checking ? 'Vérification…' : 'Vérifier'}</button></div>
    {#if report}
      <ul class="steps">
        {#each report.steps as s (s.id)}
          <li>
            <span class="mark {s.ok === true ? 'ok' : s.ok === false ? 'ko' : 'todo'}" aria-hidden="true">{s.ok === true ? '✓' : s.ok === false ? '✗' : '•'}</span>
            <span>{LABELS[s.id]}{#if s.detail}<small class="detail"> {s.detail}</small>{/if}{#if s.warning}<small class="warn"> {s.warning}</small>{/if}</span>
          </li>
        {/each}
      </ul>
      {#if report.addresses.length}
        <p class="muted small">Adresses prêtes (port {report.port}) :</p>
        <ul class="steps">
          {#each report.addresses as a (a.host)}
            <li><span class="mark {a.ok ? 'ok' : 'ko'}" aria-hidden="true">{a.ok ? '✓' : '✗'}</span><a href={a.url} target="_blank" rel="noopener">{a.url}</a><small class="muted"> {a.name}</small></li>
          {/each}
        </ul>
      {/if}
    {/if}
  {/if}
</section>

<style>
  h3 { margin: 18px 0 8px; font-size: 13px; }
  .muted { color: var(--muted); } .small { font-size: 12px; line-height: 1.45; }
  .err { color: #d1343b; }
  label.check { flex-direction: row; align-items: center; gap: 8px; }
  a.btn { text-decoration: none; }
  .note { margin: 8px 0; padding: 8px 10px; border-radius: 8px; background: var(--accent-soft); font-size: 12px; line-height: 1.5; }
  label { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
  .row { display: flex; gap: 6px; } .row .field { flex: 1; min-width: 0; }
  .field[aria-invalid=true] { border-color: var(--bad); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 4px 0 8px; }
  caption { text-align: left; color: var(--muted); padding-bottom: 4px; }
  td { padding: 4px 6px 4px 0; border-top: 1px solid #eceef0; vertical-align: top; }
  .host { width: 110px; }
  .actions { display: flex; gap: 6px; margin: 10px 0; }
  .steps { list-style: none; margin: 4px 0 8px; padding: 0; font-size: 12px; line-height: 1.5; }
  .steps li { display: flex; gap: 8px; align-items: baseline; padding: 2px 0; overflow-wrap: anywhere; }
  .mark { flex: none; width: 14px; text-align: center; font-weight: 700; }
  .mark.ok { color: var(--ok); } .mark.ko { color: var(--bad); } .mark.todo { color: var(--muted); }
  .detail { color: var(--muted); } .warn { color: #b25e09; display: block; }
  .mono { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 11.5px; overflow-wrap: anywhere; }
</style>
