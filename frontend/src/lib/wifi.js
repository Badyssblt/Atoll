// Interrupteur Wi-Fi du Moniteur (état : /api/wifi, voir wifi.py).

/** { tone, label, hint, canToggle } ; null si le serveur n'a pas de radio Wi-Fi (ou pas lisible : invité). */
export function wifiView(w) {
  if (!w?.present) return null
  const label = w.enabled ? 'allumé' : 'éteint'
  const tone = w.enabled ? 'ok' : ''
  if (w.hard) return { tone, label, hint: 'coupé par l’interrupteur de la machine', canToggle: false }
  if (!w.can_set) return { tone, label, hint: '', canToggle: false }
  if (w.enabled && !w.wired) return { tone, label, hint: 'branche un câble pour pouvoir l’éteindre', canToggle: false }
  return { tone, label, hint: '', canToggle: true }
}
