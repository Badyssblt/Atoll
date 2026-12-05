<script>
  import { stripAnsi } from '../lib/api.js'
  import { useMenus } from '../lib/appmenu.svelte.js'

  let { name } = $props()
  let lines = $state([])
  let follow = $state(true)
  let failed = $state(false)
  let wrap = $state(true)
  let box
  useMenus(() => [
    { label: 'Présentation', items: [
      { label: 'Suivre les nouvelles lignes', checked: follow, run: () => (follow = !follow) },
      { label: 'Retour à la ligne', checked: wrap, run: () => (wrap = !wrap) },
    ] },
  ])

  $effect(() => {
    lines = []; failed = false
    const es = new EventSource(`/api/services/${encodeURIComponent(name)}/logs?tail=200`)
    es.onmessage = (e) => {
      const { t, stream, line } = JSON.parse(e.data)
      lines = [...lines.slice(-1999), { t: t.slice(11, 19), stream, line: stripAnsi(line) }]
    }
    es.addEventListener('error', (e) => { if (e.data) failed = true })
    return () => es.close()
  })
  $effect(() => { lines; if (follow && box) queueMicrotask(() => (box.scrollTop = box.scrollHeight)) })
  const onscroll = () => (follow = box.scrollHeight - box.scrollTop - box.clientHeight < 24)
</script>

<div class="app">
  <div class="toolbar">
    <button class="tool" class:on={follow} onclick={() => { follow = !follow; if (follow) box.scrollTop = box.scrollHeight }} aria-pressed={follow}>Suivre la fin</button>
    <button class="tool" class:on={wrap} onclick={() => (wrap = !wrap)} aria-pressed={wrap}>Retour à la ligne</button>
    <span class="grow"></span>
    <button class="tool" onclick={() => (lines = [])}>Effacer l'affichage</button>
  </div>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="log mono" class:nowrap={!wrap} bind:this={box} {onscroll} tabindex="0" role="log" aria-label="Journaux de {name}">
    {#each lines as l}
      <div class:err={l.stream === 'stderr'}><span class="t">{l.t}</span> {l.line}</div>
    {:else}
      <div class="t">{failed ? 'Docker ne répond pas : journaux indisponibles.' : 'En attente de lignes…'}</div>
    {/each}
  </div>
  <footer class="statusbar"><span>{lines.length} lignes</span><span>stderr en rouge</span></footer>
</div>

<style>
  .grow { flex: 1; }
  .log { flex: 1; min-height: 0; overflow: auto; padding: 8px 10px; background: var(--soft); font-size: 12px; line-height: 1.5; }
  .log div { white-space: pre-wrap; word-break: break-all; }
  .nowrap div { white-space: pre; word-break: normal; }
  .t { color: #8b9298; } .err { color: #d1343b; }
</style>
