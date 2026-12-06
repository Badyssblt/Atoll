<script>
  import { parseCustomForm } from '../lib/apps.js'

  // `onadd(payload)` envoie le modèle au serveur et lève une erreur s'il est refusé.
  let { onadd } = $props()
  let dlg = $state()
  let f = $state({ name: '', image: '', summary: '', ports: '', web: '', volumes: '', env: '' })
  let error = $state('')
  let busy = $state(false)

  export function open() {
    f = { name: '', image: '', summary: '', ports: '', web: '', volumes: '', env: '' }
    error = ''
    dlg.showModal()
  }

  async function submit(e) {
    e.preventDefault()
    const r = parseCustomForm(f)
    if (r.error) { error = r.error; return }
    busy = true
    try { await onadd(r.payload); dlg.close() } catch (err) { error = err.message } finally { busy = false }
  }
</script>

<dialog bind:this={dlg} aria-labelledby="custom-title">
  <form onsubmit={submit}>
    <h2 id="custom-title">Ajouter une app</h2>
    <p class="muted">N'importe quelle image Docker. Elle tournera sans droits spéciaux, avec ses données rangées dans le dossier de données d'Atoll, et ses ports ne seront ouverts que sur Tailscale.</p>
    <label><span>Nom</span><input class="field" bind:value={f.name} placeholder="Mon site" required></label>
    <label><span>Image Docker</span><input class="field mono" bind:value={f.image} placeholder="nginx:1.27 ou ghcr.io/proprio/app:latest" required></label>
    <div class="two">
      <label><span>Ports du conteneur <small class="muted">(séparés par des espaces ; <code>/udp</code> si besoin)</small></span>
        <input class="field mono" bind:value={f.ports} placeholder="80  ou  8080 53/udp" required></label>
      <label><span>Port de l'interface web <small class="muted">(facultatif)</small></span>
        <input class="field mono" bind:value={f.web} inputmode="numeric" placeholder="80"></label>
    </div>
    <label><span>Dossiers de données dans le conteneur <small class="muted">(un par ligne)</small></span>
      <textarea class="field mono" rows="2" bind:value={f.volumes} placeholder="/data"></textarea></label>
    <label><span>Variables d'environnement <small class="muted">(une par ligne, NOM=valeur)</small></span>
      <textarea class="field mono" rows="3" bind:value={f.env} placeholder="TZ=Europe/Paris"></textarea></label>
    <label><span>Description <small class="muted">(facultatif)</small></span><input class="field" bind:value={f.summary} maxlength="120"></label>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    <div class="row">
      <button type="button" class="btn" onclick={() => dlg.close()}>Annuler</button>
      <button class="btn primary" disabled={busy}>{busy ? 'Ajout…' : 'Ajouter à la liste'}</button>
    </div>
    <p class="muted small">Elle apparaît ensuite dans la catégorie « Perso » du Centre d'apps, prête à installer.</p>
  </form>
</dialog>

<style>
  dialog { width: min(520px, calc(100% - 24px)); padding: 0; }
  dialog::backdrop { background: rgba(0,0,0,.25); }
  form { padding: 18px 20px; display: flex; flex-direction: column; gap: 10px; }
  h2 { margin: 0; font-size: 15px; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; color: var(--muted); }
  .two { display: grid; grid-template-columns: 3fr 2fr; gap: 10px; }
  textarea.field { height: auto; padding: 8px 12px; border-radius: 14px; resize: vertical; }
  .mono, code { font-family: ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 12.5px; }
  .muted { color: var(--muted); margin: 0; }
  .small { font-size: 12px; }
  .err { color: var(--bad); margin: 0; }
  .row { display: flex; justify-content: flex-end; gap: 8px; }
</style>
