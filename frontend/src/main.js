import { mount } from 'svelte'
import '@fontsource-variable/instrument-sans/wght.css'
import '@fontsource-variable/bricolage-grotesque/wght.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import './app.css'
import './cursors.css'
import App from './App.svelte'
import { wm } from './lib/wm.svelte.js'

// Service worker : notifications push ; un clic sur une notification ouvre l'app concernée dans la fenêtre déjà ouverte.
if ('serviceWorker' in navigator && isSecureContext) {
  navigator.serviceWorker.register('/sw.js').catch(() => {})
  navigator.serviceWorker.addEventListener('message', (e) => { if (e.data?.open) wm.open(e.data.open) })
}

export default mount(App, { target: document.getElementById('app') })
