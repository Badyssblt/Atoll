<script>
  import Icon from './Icon.svelte'
  import { contentUrl } from '../lib/files.js'

  let { path, entry, onclose } = $props()
  let text = $state(null)
  let failed = $state(false)
  let closeBtn

  $effect(() => {
    text = null; failed = false
    if (entry.preview !== 'text') return
    fetch(`/api/files/text?path=${encodeURIComponent(path)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((j) => (text = j))
      .catch((s) => (failed = s === 415 ? 'Fichier binaire : aperçu impossible.' : "Impossible d'afficher ce fichier."))
  })
  $effect(() => { const prev = document.activeElement; closeBtn?.focus(); return () => prev?.focus?.() })
  const onkey = (e) => e.key === 'Escape' && onclose()
</script>

<svelte:window onkeydown={onkey} />
<div class="scrim" onclick={onclose} aria-hidden="true"></div>
<div class="panel" role="dialog" aria-modal="true" aria-label="Aperçu de {entry.name}">
  <header>
    <div class="t"><b>{entry.name}</b></div>
    <a class="btn" href={contentUrl(path, true)} download={entry.name}><Icon name="download" size={15} />Télécharger</a>
    <button bind:this={closeBtn} onclick={onclose} aria-label="Fermer l'aperçu"><Icon name="close" size={16} /></button>
  </header>
  <div class="body">
    {#if entry.preview === 'image'}
      <img src={contentUrl(path)} alt={entry.name}>
    {:else if failed}
      <p class="note">{failed}</p>
    {:else if text}
      <pre class="mono">{text.text}</pre>
      {#if text.truncated}<p class="note">Aperçu limité au début du fichier. Télécharge-le pour tout voir.</p>{/if}
    {:else}
      <p class="note">Chargement…</p>
    {/if}
  </div>
</div>

<style>
  .scrim { position: fixed; inset: 0; background: rgba(20,30,50,.25); z-index: 10; }
  .panel { position: fixed; top: 0; right: 0; bottom: 0; width: min(640px, 100vw); z-index: 11; background: #fafafb; display: flex; flex-direction: column;
           box-shadow: -1px 0 0 rgba(0,0,0,.1), -18px 0 40px rgba(16,40,80,.22); }
  header { height: 52px; flex: none; display: flex; align-items: center; gap: 8px; padding: 0 8px 0 18px; background: var(--bar); border-bottom: 1px solid var(--line); }
  .t { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .btn { display: flex; align-items: center; gap: 6px; height: 34px; padding: 0 14px; border-radius: 8px; background: var(--accent); color: #fff; font-weight: 600; text-decoration: none; }
  header button { width: 44px; height: 44px; border: 0; border-radius: 50%; background: transparent; display: flex; align-items: center; justify-content: center; }
  .body { flex: 1; overflow: auto; display: flex; flex-direction: column; }
  img { max-width: 100%; max-height: 100%; margin: auto; object-fit: contain; padding: 16px;
        background: #eceef2; }
  pre { margin: 0; padding: 14px 16px; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-word; }
  .note { color: var(--muted); padding: 16px; margin: 0; }
</style>
