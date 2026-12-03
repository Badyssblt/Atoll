<script>
  import Icon from './Icon.svelte'
  import { TINTS } from '../lib/icons.js'
  import { STATUS, usage } from '../lib/format.js'

  import { store } from '../lib/store.svelte.js'
  let { service, onask, onlogs } = $props()
  const busy = $derived(store.pending[service.name])
  const locked = $derived(store.readOnly || service.protected || !!busy)
  const lockedWhy = $derived(
    store.readOnly ? 'Mode lecture seule' : service.protected ? 'Service protégé' : busy ? 'Action en cours…' : '',
  )
  const toggle = () => (on ? onask(service, 'stop') : store.run(service.name, 'start'))
  const st = $derived(STATUS[service.status])
  const on = $derived(service.state === 'running')
  const sub = $derived(
    [service.description, service.ports.length ? `ports ${service.ports.join(' et ')}` : '']
      .filter(Boolean).join(' · '),
  )
</script>

<li class="row">
  <span class="tile" style:background={TINTS[service.icon] ?? TINTS.box}>
    <Icon name={service.icon} size={17} color="#fff" />
  </span>
  <div class="grow">
    <div class="name">{service.name}</div>
    <div class="sub">{sub}</div>
  </div>
  <span class="badge {busy ? 'off' : st.tone}">{busy ? 'En cours…' : st.label}</span>
  <span class="usage mono">{usage(service)}</span>
  <span class="tools">
    <button class="ico" onclick={() => onlogs(service)} aria-label="Journaux de {service.name}" title="Journaux"><Icon name="logs" size={16} /></button>
    <button class="ico" onclick={() => onask(service, 'restart')} disabled={locked || !on}
            aria-label="Redémarrer {service.name}" title={lockedWhy || 'Redémarrer'}><Icon name="restart" size={16} /></button>
  </span>
  <button class="switch" class:on role="switch" aria-checked={on} onclick={toggle} disabled={locked}
          aria-label="{service.name} : {on ? 'en marche' : 'arrêté'}"
          title={lockedWhy || (on ? 'Arrêter' : 'Démarrer')}>
    <span></span>
  </button>
</li>

<style>
  .row { display: flex; align-items: center; gap: 14px; min-height: 56px; padding: 8px 16px;
         border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: 0; }
  .tile { flex: none; width: 34px; height: 34px; border-radius: 9px; display: flex;
          align-items: center; justify-content: center; box-shadow: inset 0 -2px 0 rgba(0,0,0,.12); }
  .grow { flex: 1; min-width: 0; }
  .name { font-size: 13.5px; font-weight: 600; }
  .sub { font-size: 12px; color: var(--muted); margin-top: 1px; white-space: nowrap;
         overflow: hidden; text-overflow: ellipsis; }
  .badge { flex: none; font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; }
  .ok { background: rgba(51,209,122,.16); color: #1a7f4b; }
  .warn { background: rgba(255,120,0,.15); color: #a33b00; }
  .off { background: rgba(0,0,0,.07); color: var(--muted); }
  .usage { width: 118px; text-align: right; font-size: 12px; color: var(--muted); }
  .tools { display: flex; gap: 2px; flex: none; }
  .ico { width: 32px; height: 32px; border: 0; border-radius: 8px; background: transparent; color: var(--muted);
         display: flex; align-items: center; justify-content: center; }
  .ico:hover:not(:disabled) { background: rgba(0,0,0,.07); color: var(--text); }
  .ico:disabled { opacity: .4; }
  .switch { flex: none; width: 42px; height: 24px; border-radius: 12px; border: 0; padding: 0;
            background: #d2d5da; position: relative; }
  .switch:disabled { opacity: .55; }
  .switch.on { background: var(--accent); }
  .switch span { position: absolute; top: 3px; left: 3px; width: 18px; height: 18px;
                 border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.25); }
  .switch.on span { left: auto; right: 3px; }
  @media (max-width: 767px) {
    .row { flex-wrap: wrap; row-gap: 2px; padding: 10px 14px; min-height: 64px; }
    .usage { order: 5; width: auto; flex-basis: 100%; text-align: left; padding-left: 48px; }
    .ico { width: 44px; height: 44px; }
    .tools { margin-left: auto; order: 4; }
  }
</style>
