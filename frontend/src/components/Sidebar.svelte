<script>
  import Icon from './Icon.svelte'
  import { nav } from '../lib/nav.svelte.js'
  let { query = $bindable(''), totals } = $props()
  // [icône, libellé, page (absente : bientôt disponible)]
  const items = [
    ['home', 'Accueil'], ['layers', 'Services', 'services'], ['pulse', 'Moniteur', 'moniteur'],
    ['folder', 'Fichiers', 'fichiers'], ['terminal', 'Terminal', 'terminal'],
    ['chat', 'Claude', 'claude'], ['box', 'Conteneurs'], ['game', 'Minecraft'], ['git', 'Revue'], ['save', 'Sauvegardes'],
  ]
  let input
  $effect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        nav.go('services')
        input?.focus()
      }
    }
    addEventListener('keydown', onKey)
    return () => removeEventListener('keydown', onKey)
  })
</script>

<aside>
  <label class="search">
    <Icon name="search" size={15} color="#7b838c" />
    <input bind:this={input} bind:value={query} placeholder="Rechercher…" aria-label="Rechercher un service">
    <kbd>Ctrl K</kbd>
  </label>
  <ul>
    {#each items as [icon, label, page]}
      {@const active = page && nav.page === page}
      <li>
        <button class="item" class:active disabled={!page} onclick={() => nav.go(page)}
                aria-current={active ? 'page' : undefined} title={page ? '' : 'Bientôt disponible'}>
          <Icon name={icon} /><span>{label}</span>
          {#if page === 'services' && totals}<b class="count">{totals.total}</b>{/if}
        </button>
      </li>
    {/each}
  </ul>
</aside>

<style>
  aside { width: 232px; flex: none; background: var(--sidebar); border-right: 1px solid var(--line); padding: 10px; }
  .search { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 10px; background: #fff;
            border-radius: 9px; box-shadow: 0 0 0 1px var(--line); margin-bottom: 10px; }
  input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; font: inherit; }
  input::placeholder { color: #6b737c; }
  kbd { font: inherit; font-size: 11px; padding: 1px 5px; border-radius: 4px; background: rgba(0,0,0,.06); color: var(--muted); }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
  .item { width: 100%; height: 38px; display: flex; align-items: center; gap: 12px; padding: 0 12px;
          border: 0; border-radius: 9px; background: transparent; font-size: 13.5px; text-align: left; }
  .item:not(:disabled):not(.active):hover { background: rgba(0,0,0,.06); }
  .item:disabled { color: #6b737c; }
  .item.active { background: var(--accent); color: #fff; font-weight: 600; }
  .count { margin-left: auto; min-width: 22px; height: 22px; padding: 0 7px; border-radius: 11px; font-size: 12px;
           display: flex; align-items: center; justify-content: center; background: rgba(255,255,255,.25); }
  @media (max-width: 767px) { aside { display: none; } }
</style>
