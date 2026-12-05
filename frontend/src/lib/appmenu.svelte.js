// Menus propres à chaque app : l'app au premier plan les déclare, la barre de menus les affiche (comme sur macOS).
// Un menu = { label, items }, un élément = { label, run, kbd?, disabled?, checked? } ou '-' pour un séparateur.
// `kbd` n'est qu'un rappel : les raccourcis restent gérés par l'app elle-même.
import { getContext } from 'svelte'

export const appMenus = $state({}) // id de fenêtre → menus

/** À appeler à l'initialisation d'une app : `fn` renvoie les menus (relue quand son état change). */
export function useMenus(fn) {
  const id = getContext('winId')
  if (!id) return
  $effect(() => {
    appMenus[id] = fn()
    return () => { delete appMenus[id] }
  })
}

/** Garde les éléments utilisables : pas de séparateur en tête, en queue ou doublé. */
export function tidy(items) {
  const out = []
  for (const it of items.filter(Boolean)) {
    if (it === '-' && (!out.length || out.at(-1) === '-')) continue
    out.push(it)
  }
  if (out.at(-1) === '-') out.pop()
  return out
}
