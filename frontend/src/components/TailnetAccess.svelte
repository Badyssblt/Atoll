<script>
  import { tailnet as t } from '../lib/tailnet.svelte.js'
  import { store } from '../lib/store.svelte.js'
  import { validKey, seen } from '../lib/tailnet.js'

  let key = $state('')
  let understood = $state(false)
  let busy = $state(false)
  let err = $state('')
  let target = $state(null)
  let enableDlg = $state()
  let removeDlg = $state()
  let check = $state(null)

  $effect(() => { t.refresh() })
  const keyOk = $derived(validKey(key))

  async function run(fn, ok) {
    busy = true; err = ''
    try { await fn(); if (ok) store.toast(ok) } catch (e) { err = e.message } finally { busy = false }
  }
  const enable = () => run(async () => { await t.enable(key.trim()); key = ''; understood = false; enableDlg.close() }, 'Accès au tailnet activé')
  const disable = () => run(() => t.disable(), 'Accès désactivé, clé effacée')
  const remove = () => run(async () => { await t.remove(target.id); removeDlg.close() }, 'Appareil retiré du tailnet')
  const testDns = () => run(async () => { check = await t.checkDns() })
</script>

<section>
  <h2>Tailnet</h2>
  {#if !t.enabled}
    <p class="hint">Atoll peut gérer ton tailnet avec l'API de Tailscale : appareils, et DNS pour les adresses Traefik. C'est désactivé.</p>
    {#if !t.canEnable && t.loaded}<p class="hint">Crée d'abord un compte administrateur (Compte) : sans connexion, quiconque atteint Atoll aurait accès au tailnet.</p>{/if}
    <button class="btn" disabled={!t.canEnable} onclick={() => { err = ''; enableDlg.showModal() }}>Activer l'accès au tailnet…</button>
  {:else}
    <p class="hint">Accès activé. La clé d'API est enregistrée dans la base d'Atoll et n'est jamais affichée.</p>
    {#if t.error}<p class="err" role="alert">{t.error}</p>{/if}
    <table>
      <caption>Appareils ({t.devices.length})</caption>
      <tbody>
        {#each t.devices as d (d.id)}
          <tr>
            <td><b>{d.hostname || d.name}</b><br><small class="muted">{d.addresses[0] ?? ''} · {d.os}</small></td>
            <td><small class="muted">{seen(d.last_seen)}</small></td>
            <td class="act">
              {#if !d.authorized}<button class="btn" disabled={busy} onclick={() => run(() => t.authorize(d.id), 'Appareil autorisé')}>Autoriser</button>{/if}
              <button class="btn danger" disabled={busy} onclick={() => { target = d; err = ''; removeDlg.showModal() }}>Retirer…</button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>

    <h3>DNS des adresses Traefik</h3>
    {#if !t.domain}
      <p class="hint">Choisis d'abord un domaine : Centre d'apps › Traefik › Adresses.</p>
    {:else}
      <p class="hint"><span class="mono">*.{t.domain}</span> → <span class="mono">{t.serverIp}</span> : {t.dnsApplied ? 'configuré dans le tailnet.' : "pas encore configuré dans le tailnet. Installe l'app « DNS du tailnet » puis configure-le."}</p>
      <div class="row">
        <button class="btn primary" disabled={busy || t.dnsApplied} onclick={() => run(() => t.applyDns(), 'DNS du tailnet configuré')}>Configurer le DNS du tailnet</button>
        {#if t.dnsApplied}<button class="btn" disabled={busy} onclick={() => run(() => t.removeDns(), 'DNS du tailnet retiré')}>Retirer</button>{/if}
        <button class="btn" disabled={busy} onclick={testDns}>Tester</button>
      </div>
      {#if check}<p class={check.ok ? 'ok' : 'err'} role="status">{check.ok ? `${check.name} → ${check.answers[0]} : le DNS répond bien.` : check.detail}</p>{/if}
    {/if}
    {#if err}<p class="err" role="alert">{err}</p>{/if}
    <div class="row"><button class="btn danger" disabled={busy} onclick={disable}>Désactiver l'accès…</button></div>
    <p class="hint">Désactiver efface la clé d'Atoll. Pour la révoquer aussi, supprime-la dans la console Tailscale (Settings › Keys).</p>
  {/if}
</section>

<dialog bind:this={enableDlg} aria-labelledby="tn-title">
  <div class="msg">
    <p id="tn-title"><b>Donner à Atoll le contrôle du tailnet ?</b></p>
    <p class="warn" role="alert"><b>Attention.</b> La clé d'API de Tailscale agit sur <b>tout</b> le tailnet : autoriser ou retirer des appareils, changer le DNS de tous les appareils. Elle sera enregistrée dans la base d'Atoll : quiconque obtient l'accès administrateur à Atoll, ou à son dossier de données, peut s'en servir. Atoll n'en utilise qu'une petite partie (appareils et DNS), mais la clé, elle, n'est pas limitée.</p>
    <p>Dans la console Tailscale (Settings › Keys), crée une clé d'API qui expire, et colle-la ici.</p>
    <input class="field" type="password" autocomplete="off" bind:value={key} placeholder="tskey-api-…" aria-label="Clé d'API Tailscale" aria-invalid={key !== '' && !keyOk}>
    <label class="chk"><input type="checkbox" bind:checked={understood}> J'ai compris : Atoll pourra modifier tout mon tailnet.</label>
    {#if err}<p class="err" role="alert">{err}</p>{/if}
  </div>
  <footer>
    <button class="btn" onclick={() => { key = ''; understood = false; enableDlg.close() }}>Annuler</button>
    <button class="btn danger" disabled={busy || !understood || !keyOk} onclick={enable}>Activer</button>
  </footer>
</dialog>

<dialog bind:this={removeDlg} aria-labelledby="tr-title">
  {#if target}
    <div class="msg">
      <p id="tr-title"><b>Retirer {target.hostname || target.name} du tailnet ?</b></p>
      <p>L'appareil perd l'accès à tout le tailnet. Il devra se reconnecter et être autorisé de nouveau.</p>
      {#if err}<p class="err" role="alert">{err}</p>{/if}
    </div>
    <footer><button class="btn" onclick={() => removeDlg.close()}>Annuler</button><button class="btn danger" disabled={busy} onclick={remove}>Retirer</button></footer>
  {/if}
</dialog>

<style>
  .hint { color: var(--muted); font-size: 12px; line-height: 1.5; margin: 6px 0; }
  .err { color: #d1343b; font-size: 12px; } .ok { color: #1f8a3b; font-size: 12px; }
  .muted { color: var(--muted); }
  .mono { font-family: 'SF Mono', ui-monospace, 'JetBrains Mono', Menlo, monospace; font-size: 11.5px; }
  h3 { margin: 16px 0 6px; font-size: 13px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 8px 0; }
  caption { text-align: left; color: var(--muted); padding-bottom: 4px; }
  td { padding: 6px 8px 6px 0; border-top: 1px solid #eceef0; vertical-align: top; } td.act { text-align: right; white-space: nowrap; }
  .row { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
  .field { width: 100%; margin: 8px 0; } .field[aria-invalid=true] { border-color: var(--bad); }
  .chk { display: flex; gap: 8px; align-items: flex-start; font-size: 12px; margin: 8px 0; text-align: left; }
  dialog { border: 0; padding: 0; border-radius: 14px; width: min(380px, calc(100vw - 24px)); background: rgba(246,246,246,.98); color: var(--text);
           box-shadow: 0 0 0 .5px rgba(0,0,0,.3), 0 20px 50px rgba(0,0,0,.35); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog .msg { padding: 20px 20px 4px; text-align: center; } dialog p { margin: 0 0 8px; line-height: 1.45; font-size: 12px; color: var(--muted); }
  dialog p b { color: var(--text); font-size: 13px; }
  dialog .warn { text-align: left; padding: 10px 12px; border-radius: 8px; background: #fff3e0; color: #7a4a00; }
  dialog .warn b { color: #7a4a00; font-size: 12px; }
  dialog footer { display: flex; gap: 8px; padding: 8px 20px 18px; } dialog footer .btn { flex: 1; }
</style>
