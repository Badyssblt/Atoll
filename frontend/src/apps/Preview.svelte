<script>
  import Icon from '../components/Icon.svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { contentUrl } from '../lib/files.js'
  import { formatSize } from '../lib/format.js'

  let { path, entry } = $props()
  let text = $state(null)
  let failed = $state(false)
  let fit = $state(true)
  useMenus(() => [
    { label: 'Présentation', items: [{ label: 'Ajuster à la fenêtre', checked: fit, run: () => (fit = !fit) }] },
  ])

  $effect(() => {
    text = null; failed = false
    if (entry.preview !== 'text') return
    fetch(`/api/files/text?path=${encodeURIComponent(path)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((j) => (text = j))
      .catch((s) => (failed = s === 415 ? 'Fichier binaire : pas d’aperçu possible.' : "Le fichier n'a pas pu être lu."))
  })
</script>

<div class="app">
  <div class="toolbar">
    <a class="tool" href={contentUrl(path, true)} download={entry.name}><Icon name="download" size={14} />Télécharger</a>
    {#if entry.preview === 'image'}
      <button class="tool" class:on={fit} onclick={() => (fit = !fit)} aria-pressed={fit}>Ajuster à la fenêtre</button>
    {/if}
  </div>
  <div class="view" class:img={entry.preview === 'image'}>
    {#if entry.preview === 'image'}
      <img class:fit src={contentUrl(path)} alt={entry.name}>
    {:else if failed}
      <p class="hint">{failed}</p>
    {:else if text}
      <pre class="mono">{text.text}</pre>
    {:else}
      <p class="hint">Lecture…</p>
    {/if}
  </div>
  <footer class="statusbar">
    <span>{path}</span><span>{formatSize(entry.size)}</span>
    {#if text?.truncated}<span>Aperçu limité au début du fichier</span>{/if}
  </footer>
</div>

<style>
  a.tool { color: inherit; text-decoration: none; }
  .img { display: flex; background: var(--soft); }
  img { margin: auto; } img.fit { max-width: 100%; max-height: 100%; object-fit: contain; }
  pre { margin: 0; padding: 10px 12px; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-word; }
</style>
