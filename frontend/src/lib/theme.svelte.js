// Apparence : clair, sombre ou « auto » (suit le système), et affichage des widgets du bureau.
const KEY = 'homelab.theme.v1'
const WIDGETS = 'homelab.widgets.v1'
export const MODES = { auto: 'Automatique', light: 'Clair', dark: 'Sombre' }

class Theme {
  mode = $state(localStorage.getItem(KEY) in MODES ? localStorage.getItem(KEY) : 'auto')
  widgets = $state(localStorage.getItem(WIDGETS) !== '0')
  #mq = matchMedia('(prefers-color-scheme: dark)')

  constructor() {
    this.#mq.addEventListener('change', () => this.apply())
    this.apply()
  }

  get dark() { return this.mode === 'dark' || (this.mode === 'auto' && this.#mq.matches) }

  set(mode) {
    this.mode = mode
    localStorage.setItem(KEY, mode)
    this.apply()
  }

  toggleWidgets() {
    this.widgets = !this.widgets
    localStorage.setItem(WIDGETS, this.widgets ? '1' : '0')
  }

  apply() { document.documentElement.dataset.theme = this.dark ? 'dark' : 'light' }
}

export const theme = new Theme()
