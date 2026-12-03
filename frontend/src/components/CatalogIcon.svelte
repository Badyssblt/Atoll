<script>
  import Icon from './Icon.svelte'
  import { logo } from '../lib/logos.js'
  // Icône d'une app du catalogue, par ordre de préférence :
  //   1. le logo officiel de l'app (logo-<id>.svg) posé sur une tuile claire, comme les icônes d'apps de macOS ;
  //   2. un dessin maison (cat-<id>.svg) quand le logo n'est pas disponible ;
  //   3. une pastille colorée.
  let { app, size = 36 } = $props()
  const official = $derived(logo('logo-' + app.id))
  const drawn = $derived(logo('cat-' + app.id))
</script>

{#if official}
  <span class="tile" style:width="{size}px" style:height="{size}px" style:border-radius="{Math.round(size * 0.225)}px" style:padding="{Math.round(size * 0.14)}px">
    <img src={official} alt="" draggable="false">
  </span>
{:else if drawn}
  <img class="ci" src={drawn} width={size} height={size} alt="" draggable="false">
{:else}
  <span class="ci fb" style:background={app.tint} style:width="{size}px" style:height="{size}px" style:border-radius="{Math.round(size * 0.225)}px">
    <Icon name={app.icon} size={Math.round(size * 0.55)} color="#fff" />
  </span>
{/if}

<style>
  .tile { flex: none; display: flex; align-items: center; justify-content: center; box-sizing: border-box; background: linear-gradient(#fff, #eef0f4);
          box-shadow: inset 0 0 0 .5px rgba(0,0,0,.14), 0 1px 1.5px rgba(0,0,0,.25); }
  .tile img { width: 100%; height: 100%; object-fit: contain; display: block; }
  .ci { flex: none; display: block; filter: drop-shadow(0 1px 1.5px rgba(0,0,0,.3)); }
  .fb { display: inline-flex; align-items: center; justify-content: center; }
</style>
