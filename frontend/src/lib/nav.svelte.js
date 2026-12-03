export const PAGES = ['services', 'moniteur', 'fichiers', 'terminal', 'claude']
export const TITLES = { services: 'Services', moniteur: 'Moniteur', fichiers: 'Fichiers', terminal: 'Terminal', claude: 'Claude' }

const read = () => {
  const p = location.hash.replace(/^#\/?/, '')
  return PAGES.includes(p) ? p : 'services'
}

class Nav {
  page = $state(read())
  constructor() {
    addEventListener('hashchange', () => (this.page = read()))
  }
  go(page) {
    location.hash = `/${page}`
  }
}

export const nav = new Nav()
