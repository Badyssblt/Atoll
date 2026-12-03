export const PAGES = ['services', 'moniteur']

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
