<script>
  // Mini-navigateur de dossiers (lecture seule) : choisir un dossier du disque exposé par /api/files.
  import { crumbs, join } from '../lib/files.js'
  let { start = '', onpick, oncancel, label = 'Choisir' } = $props()
  let path = $state(start)
  let data = $state(null)
  let error = $state('')
  async function load(p) {
    try {
      const r = await fetch(`/api/files?path=${encodeURIComponent(p)}`)
      if (!r.ok) throw new Error('Dossier inaccessible.')
      data = await r.json()
      path = data.path
      error = ''
    } catch (e) { error = e.message }
  }
  $effect(() => { load(start) })
  const dirs = $derived((data?.entries ?? []).filter((e) => e.dir))
</script>

<div class="fp" role="dialog" aria-label="Choisir un dossier">
  <nav class="cr" aria-label="Emplacement">
    {#each crumbs(path, data?.root_name) as c, i}
      {#if i}<span aria-hidden="true">›</span>{/if}
      <button type="button" onclick={() => load(c.path)}>{c.name}</button>
    {/each}
  </nav>
  <ul>
    {#if error}<li class="hint">{error}</li>{/if}
    {#each dirs as d (d.name)}
      <li><button type="button" onclick={() => load(join(path, d.name))}>📁 {d.name}</button></li>
    {:else}
      {#if data && !error}<li class="hint">Aucun sous-dossier.</li>{/if}
    {/each}
  </ul>
  <div class="row">
    <button type="button" class="btn" onclick={oncancel}>Annuler</button>
    <button type="button" class="btn primary" disabled={!data} onclick={() => onpick(path)}>{label} « {crumbs(path, data?.root_name).at(-1).name} »</button>
  </div>
</div>

<style>
  .fp { display: flex; flex-direction: column; gap: 8px; }
  .cr { display: flex; flex-wrap: wrap; gap: 2px; align-items: center; font-size: 12px; color: var(--muted); }
  .cr button { border: 0; background: none; padding: 2px 4px; border-radius: 4px; cursor: var(--cur-hand); color: var(--accent); }
  ul { list-style: none; margin: 0; padding: 4px; height: 180px; overflow: auto; background: var(--view); border-radius: 8px; box-shadow: inset 0 0 0 .5px var(--frame); }
  li button { width: 100%; text-align: left; border: 0; background: none; padding: 5px 8px; border-radius: 6px; cursor: var(--cur-hand); }
  li button:hover { background: var(--accent-soft); }
  .hint { color: var(--muted); padding: 8px; font-size: 12px; }
  .row { display: flex; gap: 8px; justify-content: flex-end; }
  .row .btn { height: 28px; max-width: 70%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
