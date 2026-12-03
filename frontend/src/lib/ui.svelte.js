// État partagé des surfaces globales (Launchpad, Spotlight, centre de notifications).
class Shell {
  launchpad = $state(false)
  spotlight = $state(false)
  center = $state(false)
  login = $state(false)
  closeAll() { this.launchpad = this.spotlight = this.center = false }
}
export const shell = new Shell()
