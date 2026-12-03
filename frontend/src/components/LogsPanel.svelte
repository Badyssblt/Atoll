<script>
  import Icon from './Icon.svelte'
  import { stripAnsi } from '../lib/api.js'

  let { name, onclose } = $props()
  let lines = $state([])
  let follow = $state(true)
  let failed = $state(false)
  let box
  let closeBtn
  $effect(() => { const prev = document.activeElement; closeBtn?.focus(); return () => prev?.focus?.() })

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
  const onkey = (e) => e.key === 'Escape' && onclose()
</script>

<svelte:window onkeydown={onkey} />
<div class="scrim" onclick={onclose} aria-hidden="true"></div>
<div class="panel" role="dialog" aria-modal="true" aria-label="Journaux de {name}">
  <header>
    <div><b>{name}</b><small>Journaux en direct</small></div>
    <button bind:this={closeBtn} onclick={onclose} aria-label="Fermer les journaux"><Icon name="close" size={16} /></button>
  </header>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="log mono" bind:this={box} {onscroll} tabindex="0" role="log">
    {#each lines as l}
      <div class:err={l.stream === 'stderr'}><span class="t">{l.t}</span> {l.line}</div>
    {:else}
      <div class="t">{failed ? 'Docker est injoignable.' : 'En attente de lignes…'}</div>
    {/each}
  </div>
  {#if !follow}<button class="jump" onclick={() => { follow = true; box.scrollTop = box.scrollHeight }}>↓ Revenir en bas</button>{/if}
</div>

<style>
  .scrim { position: fixed; inset: 0; background: rgba(20,30,50,.25); z-index: 10; }
  .panel { position: fixed; top: 0; right: 0; bottom: 0; width: min(560px, 100vw); z-index: 11; background: #fafafb;
          display: flex; flex-direction: column; box-shadow: -1px 0 0 rgba(0,0,0,.1), -18px 0 40px rgba(16,40,80,.22); }
  header { height: 52px; flex: none; display: flex; align-items: center; justify-content: space-between; padding: 0 12px 0 18px;
           background: var(--bar); border-bottom: 1px solid var(--line); }
  header div { display: flex; flex-direction: column; } header small { color: var(--muted); font-size: 12px; }
  header button { width: 44px; height: 44px; border: 0; border-radius: 50%; background: transparent; display: flex; align-items: center; justify-content: center; }
  .log { flex: 1; overflow: auto; padding: 12px 14px; background: #1f2328; color: #e6e8eb; font-size: 12px; line-height: 1.55; }
  .log div { white-space: pre-wrap; word-break: break-all; }
  .t { color: #8b949e; } .err { color: #ff9b94; }
  .jump { position: absolute; bottom: 16px; right: 20px; height: 36px; padding: 0 14px; border: 0; border-radius: 18px;
          background: var(--accent); color: #fff; font-weight: 600; box-shadow: 0 4px 12px rgba(0,0,0,.3); }
</style>
