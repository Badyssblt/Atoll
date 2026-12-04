<script>
  import Icon from '../components/Icon.svelte'

  let { url, href = url } = $props()
  let frame = $state()
  const reload = () => { frame.src = url }
</script>

<div class="app">
  <div class="toolbar">
    <button class="tool" onclick={reload}><Icon name="restart" size={14} />Recharger</button>
    <span class="grow"></span>
    <!-- shortcut : le navigateur ne dit pas si l'app interdit l'encadrement ; le lien reste donc toujours là -->
    <a class="tool" {href} target="_blank" rel="noopener">Page blanche ? Ouvrir dans un onglet</a>
  </div>
  <iframe bind:this={frame} src={url} title={url} allow="fullscreen; clipboard-read; clipboard-write"></iframe>
</div>

<style>
  .grow { flex: 1; }
  a.tool { color: inherit; text-decoration: none; }
  iframe { flex: 1; min-height: 0; width: 100%; border: 0; background: #fff; }
</style>
