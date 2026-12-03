<script>
  import { isoWeek, monthGrid, sameDay } from '../lib/calendar.js'
  const today = new Date()
  let y = $state(today.getFullYear())
  let m = $state(today.getMonth())
  const grid = $derived(monthGrid(y, m))
  const title = $derived(new Date(y, m, 1).toLocaleDateString('fr-FR', { month: 'long', year: 'numeric' }))
  const shift = (n) => { const d = new Date(y, m + n, 1); y = d.getFullYear(); m = d.getMonth() }
  const DAYS = ['lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.', 'dim.']
</script>

<div class="cal">
  <p class="big">{today.toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</p>
  <div class="nav">
    <button class="tool" onclick={() => shift(-1)} aria-label="Mois précédent">
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
    <b>{title}</b>
    <button class="tool" onclick={() => shift(1)} aria-label="Mois suivant">
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3.5 4.5 4.5L6 12.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
    {#if y !== today.getFullYear() || m !== today.getMonth()}
      <button class="tool" onclick={() => { y = today.getFullYear(); m = today.getMonth() }}>Aujourd'hui</button>
    {/if}
  </div>
  <table>
    <thead><tr><th class="wk"></th>{#each DAYS as d}<th>{d}</th>{/each}</tr></thead>
    <tbody>
      {#each [0, 1, 2, 3, 4, 5] as r}
        <tr>
          <td class="wk">{isoWeek(grid[r * 7].date)}</td>
          {#each grid.slice(r * 7, r * 7 + 7) as c}
            <td class:out={!c.inMonth} class:today={sameDay(c.date, today)}>{c.day}</td>
          {/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>

<style>
  .cal { width: 330px; padding: 12px; }
  .big { margin: 0 0 10px; font-size: 15px; font-weight: 600; }
  .big::first-letter { text-transform: uppercase; }
  .nav { display: flex; align-items: center; gap: 4px; margin-bottom: 6px; }
  .nav b { flex: 1; text-align: center; }
  table { width: 100%; border-collapse: collapse; text-align: center; font-variant-numeric: tabular-nums; }
  th { font-weight: 500; font-size: 11.5px; color: var(--muted); height: 24px; }
  td { height: 32px; border-radius: 4px; }
  .wk { color: #9aa0a6; font-size: 11px; width: 26px; }
  .out { color: #a7adb2; }
  .today { background: var(--accent); color: #fff; font-weight: 600; }
</style>
