import { mount } from 'svelte'
import '@fontsource-variable/instrument-sans/wght.css'
import '@fontsource-variable/bricolage-grotesque/wght.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import './app.css'
import './cursors.css'
import App from './App.svelte'

export default mount(App, { target: document.getElementById('app') })
