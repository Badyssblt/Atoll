<script>
  import { traefik as t } from '../lib/traefik.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { validDomain, hostErrors, routesPayload, addressOf } from '../lib/traefik.js'

  let { httpPort = null } = $props()

  let domain = $state('')
  let rows = $state([])
  let busy = $state(false)
  let err = $state('')
  let touched = $state(false)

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
  async function apply() {
    touched = true
    if (Object.keys(errors).length) return
    busy = true; err = ''
    try { await t.saveRoutes(routesPayload(rows)); store.toast('Adresses appliquées') } catch (e) { err = e.message } finally { busy = false }
  }
</script>

<section aria-label="Adresses">
  <h3>Adresses</h3>
  <p class="muted small">Traefik donne un nom à chaque service, au lieu d'un port à retenir. Chez ton hébergeur DNS, crée un enregistrement <span class="mono">*.{domain || 'ton-domaine.fr'}</span> qui pointe vers l'adresse Tailscale du serveur.</p>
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
    <p class="muted small">Les ports restent ouverts sur l'adresse Tailscale : les noms s'ajoutent, ils ne les remplacent pas. Une adresse n'est servie qu'en HTTP.</p>
  {/if}
</section>

<style>
  h3 { margin: 18px 0 8px; font-size: 13px; }
  .muted { color: var(--muted); } .small { font-size: 12px; line-height: 1.45; }
  .err { color: #d1343b; }
  .note { margin: 8px 0; padding: 8px 10px; border-radius: 8px; background: var(--accent-soft); font-size: 12px; line-height: 1.5; }
  label { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
  .row { display: flex; gap: 6px; } .row .field { flex: 1; min-width: 0; }
  .field[aria-invalid=true] { border-color: var(--bad); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 4px 0 8px; }
  caption { text-align: left; color: var(--muted); padding-bottom: 4px; }
  td { padding: 4px 6px 4px 0; border-top: 1px solid #eceef0; vertical-align: top; }
  .host { width: 110px; }
  .actions { display: flex; gap: 6px; margin: 10px 0; }
  .mono { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 11.5px; overflow-wrap: anywhere; }
</style>
