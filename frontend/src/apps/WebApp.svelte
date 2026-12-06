<script>
  import { getContext } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import { appStore as apps, manageApp } from '../lib/apps.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { menuUrl } from '../lib/apps.js'

  let { url, href = url } = $props()
  let frame = $state()
  const reload = () => { frame.src = url }
  // Fenêtre « webapp:<id> » : on retrouve l'app du Centre d'apps pour proposer ses actions (journaux, mise à jour…).
  const id = (getContext('winId') ?? '').replace(/^webapp:/, '')
  const app = $derived(apps.apps.find((a) => a.id === id) ?? null)
  const name = $derived(app?.installed?.name ?? null)
  const go = (path) => { frame.src = menuUrl(url, path) }
  useMenus(() => [
    // Menus propres à l'app, déclarés dans le catalogue : chaque entrée ouvre la page correspondante.
    ...(app?.menus ?? []).map((m) => ({ label: m.label, items: m.items.map((i) => ({ label: i.label, run: () => go(i.path) })) })),
    { label: 'Page', items: [
      { label: 'Recharger', run: reload },
      { label: 'Ouvrir dans un onglet', run: () => window.open(href, '_blank', 'noopener') },
      { label: "Copier l'adresse", run: () => navigator.clipboard?.writeText(href) },
    ] },
    { label: app?.name ?? 'App', items: [
      { label: "Journaux de l'app", run: () => wm.open('logs', { name, title: `Journaux de ${name}` }, `logs:${name}`), disabled: !name },
      { label: 'Mettre à jour', run: () => apps.post(app.id, 'update', { confirm: true }).then(() => store.toast(`Mise à jour de ${app.name} lancée`)).catch((e) => store.toast(e.message, 'err')), disabled: !app?.update || store.readOnly },
      '-',
      { label: 'Gérer…', run: () => (app ? manageApp(app.id) : wm.open('store')) },
    ] },
  ])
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
