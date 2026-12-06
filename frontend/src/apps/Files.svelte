<script>
  import { tick, untrack } from 'svelte'
  import { useMenus } from '../lib/appmenu.svelte.js'
  import Icon from '../components/Icon.svelte'
  import { store } from '../lib/store.svelte.js'
  import { wm } from '../lib/wm.svelte.js'
  import { crumbs, join, contentUrl, entryKind, extOf, formatDate, uploadFile, postJson, sortEntries, freeName, isZip, zipUrl, SORTS, KIND_LABEL, SHARE_DURATIONS, shareUrl, shareState, downloadsText, trashDaysLeft } from '../lib/files.js'
  import { session } from '../lib/auth.svelte.js'
  import { shell } from '../lib/ui.svelte.js'
  import { formatSize } from '../lib/format.js'
  import { logo } from '../lib/logos.js'

  let { goto = null } = $props()   // { path, name? } : ouvre ce dossier et sélectionne cet élément (recherche globale)

  const zipIcon = logo('fichier-zip')

  const VIEW_KEY = 'homelab.files.view'
  let path = $state('')
  let data = $state(null)
  let error = $state(null)
  let back = $state([])
  let sel = $state(null)      // élément actif (dernier cliqué)
  let picked = $state([])     // noms sélectionnés dans le dossier affiché (sélection multiple)
  let anchor = null           // point de départ des sélections Maj+clic
  let clip = $state(null)     // presse-papiers : { mode: 'copy' | 'cut', parent, names }
  let working = $state('')    // opération longue en cours (compression, collage…)
  let found = $state(null)    // résultats de la recherche récursive
  let searching = $state(false)
  let rsel = $state(null)     // chemin du résultat de recherche sélectionné
  let uploads = $state([])
  let dragging = $state(false)
  let picker = $state()
  let root = $state()
  let viewEl = $state()
  let searchEl = $state()
  let view = $state(localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'icons')
  let sortKey = $state('name')
  let asc = $state(true)
  let query = $state('')
  let menu = $state(null) // { x, y, entry: objet | null }
  let renaming = $state(null) // nom de l'élément en cours de renommage
  let renameValue = $state('')
  const touch = matchMedia('(pointer: coarse)').matches

  // Vues spéciales : corbeille et liens partagés (remplacent la liste du dossier tant qu'on n'ouvre pas un dossier).
  let special = $state(null)    // 'trash' | 'shares' | null
  let trash = $state(null)      // { items, days, total }
  let links = $state(null)      // liste des liens de partage
  let tsel = $state(null)       // id de l'élément de la corbeille ou jeton du lien sélectionné
  async function openSpecial(kind) {
    special = kind
    tsel = null
    menu = null
    query = ''
    await loadSpecial()
  }
  async function loadSpecial() {
    try {
      const r = await fetch(special === 'trash' ? '/api/trash' : '/api/shares')
      if (!r.ok) throw new Error(r.status === 403 ? 'Réservé à l’administrateur.' : 'Lecture impossible.')
      const j = await r.json()
      if (special === 'trash') trash = j
      else links = j.items
      error = null
    } catch (e) { error = errText(e) }
  }
  const trashSel = $derived(trash?.items.find((i) => i.id === tsel) ?? null)
  const linkSel = $derived(links?.find((l) => l.token === tsel) ?? null)
  const canShare = $derived(!session.enabled || !!session.admin)

  // Arbre de la barre latérale : sous-dossiers chargés à la demande, mémorisés par chemin.
  let kids = $state({})     // chemin → contenu du dossier (dossiers puis fichiers)
  let expanded = $state({}) // chemin → déplié ?
  async function loadKids(p) {
    if (kids[p]) return
    try {
      const r = await fetch(`/api/files?path=${encodeURIComponent(p)}`)
      if (r.ok) kids[p] = (await r.json()).entries
    } catch { /* l'arbre reste replié, la liste principale signale déjà l'erreur */ }
  }
  async function toggle(p) {
    if (expanded[p]) { expanded[p] = false; return }
    expanded[p] = true
    await loadKids(p)
  }
  /** Après une modification hors du dossier affiché : recharge les dossiers concernés de l'arbre. */
  function touched(...paths) {
    for (const q of paths) { if (q === null || q === path) continue; delete kids[q]; if (expanded[q]) loadKids(q) }
  }
  const prefixes = (p) => ['', ...(p ? p.split('/').map((_, i, a) => a.slice(0, i + 1).join('/')) : [])]
  const setView = (v) => { view = v; localStorage.setItem(VIEW_KEY, v) }
  const sortBy = (k) => { if (sortKey === k) asc = !asc; else { sortKey = k; asc = true } }

  async function load(p, remember = true) {
    try {
      const r = await fetch(`/api/files?path=${encodeURIComponent(p)}`)
      if (!r.ok) throw new Error(r.status === 404 ? 'Ce dossier n’existe plus.' : (await r.json().catch(() => ({}))).detail ?? 'Accès refusé à ce dossier.')
      const next = await r.json()
      special = null
      if (remember && data && next.path !== path) back = [...back.slice(-30), path]
      if (next.path !== path) query = ''
      data = next
      path = next.path
      kids[next.path] = next.entries // garde l'arbre à jour (création, renommage, suppression, déplacement)
      for (const a of prefixes(next.path).slice(0, -1)) { expanded[a] = true; loadKids(a) } // déplie jusqu'au dossier courant
      sel = null
      renaming = null
      menu = null
      error = null
    } catch (e) {
      error = e.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : e.message
    }
  }
  // Au démarrage et à chaque changement de session (connexion, déconnexion) : retour à la racine de la portée.
  $effect(() => { session.role; back = []; data = null; load('') })
  $effect(() => { const g = goto; if (g) untrack(async () => { await load(g.path ?? ''); if (g.name) sel = g.name }) })

  const entries = $derived(sortEntries(data?.entries ?? [], sortKey, asc))
  const selected = $derived(data?.entries.find((e) => e.name === sel) ?? null)
  const selection = $derived(entries.filter((e) => picked.includes(e.name)))
  const hits = $derived(found ? sortEntries(found.list, sortKey, asc) : [])
  // sel et picked restent cohérents : on ne change que sel pour une sélection simple.
  $effect.pre(() => { if (sel === null) { if (picked.length) picked = [] } else if (!picked.includes(sel)) picked = [sel] })

  // Recherche par nom dans le dossier et ses sous-dossiers (le serveur limite à 300 résultats / 3 s).
  $effect(() => {
    const q = query.trim(), p = path
    rsel = null
    if (!q) { found = null; searching = false; return }
    searching = true
    const t = setTimeout(async () => {
      try {
        const r = await fetch(`/api/files/search?path=${encodeURIComponent(p)}&q=${encodeURIComponent(q)}`)
        if (q !== query.trim() || p !== path) return
        const j = r.ok ? await r.json() : null
        found = { list: j?.results ?? [], truncated: !!j?.truncated, failed: !j }
      } catch { found = { list: [], truncated: false, failed: true } }
      finally { if (q === query.trim()) searching = false }
    }, 250)
    return () => clearTimeout(t)
  })
  const canEdit = $derived(!!data?.writable)
  const canIn = (folder) => (folder === path ? canEdit : !!session.admin) // dans un autre dossier, le serveur refusera si besoin

  const goBack = () => { const p = back.at(-1); back = back.slice(0, -1); load(p, false) }
  const open = (e) => openAt(e, join(path, e.name))
  function openAt(e, p) {
    const kind = entryKind(e)
    if (kind === 'dir') load(p)
    else if (kind === 'file') location.assign(contentUrl(p, true))
    else wm.open('apercu', { path: p, entry: $state.snapshot(e), title: e.name }, `apercu:${p}`)
  }
  async function goToFile(e, parent) {
    if (parent !== path) await load(parent)
    sel = e.name
  }
  function click(e, ev) {
    menu = null
    if (touch) return open(e)
    if (ev.shiftKey && anchor) { // plage
      const names = entries.map((x) => x.name), a = names.indexOf(anchor), b = names.indexOf(e.name)
      if (a >= 0 && b >= 0) { picked = names.slice(Math.min(a, b), Math.max(a, b) + 1); sel = e.name; return }
    }
    if (ev.ctrlKey || ev.metaKey) { // ajouter / retirer
      if (picked.includes(e.name)) { picked = picked.filter((n) => n !== e.name); sel = picked.at(-1) ?? null }
      else { picked = [...picked, e.name]; sel = e.name }
      anchor = e.name
      return
    }
    sel = e.name
    anchor = e.name
  }

  // ---- Clavier ----
  const cols = () => (view === 'icons' ? Math.max(1, getComputedStyle(viewEl.querySelector('.grid')).gridTemplateColumns.split(' ').length) : 1)
  function keys(ev) {
    if (renaming || special) return
    const mod = ev.ctrlKey || ev.metaKey
    const i = entries.findIndex((e) => e.name === sel)
    const move = (d) => {
      ev.preventDefault()
      const n = entries[Math.max(0, Math.min(entries.length - 1, i < 0 ? 0 : i + d))]
      if (n) { sel = n.name; tick().then(() => viewEl.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' })) }
    }
    if (ev.key === 'ArrowDown') move(cols())
    else if (ev.key === 'ArrowUp') move(-cols())
    else if (ev.key === 'ArrowRight' && view === 'icons') move(1)
    else if (ev.key === 'ArrowLeft' && view === 'icons') move(-1)
    else if (mod && (ev.key === 'ArrowDown' || ev.key === 'o') && selected) { ev.preventDefault(); open(selected) }
    else if (mod && ev.key === 'ArrowUp' && data?.parent != null) { ev.preventDefault(); load(data.parent) }
    else if (mod && ev.key.toLowerCase() === 'a') { ev.preventDefault(); picked = entries.map((e) => e.name); sel = entries.at(-1)?.name ?? null; anchor = entries[0]?.name ?? null }
    else if (mod && ev.key.toLowerCase() === 'c' && selection.length) { ev.preventDefault(); setClip('copy', selection, path) }
    else if (mod && ev.key.toLowerCase() === 'x' && selection.length && canEdit) { ev.preventDefault(); setClip('cut', selection, path) }
    else if (mod && ev.key.toLowerCase() === 'v' && clip && canEdit) { ev.preventDefault(); paste(path) }
    else if (mod && ev.key.toLowerCase() === 'd' && selection.length && canEdit) { ev.preventDefault(); duplicate(selection, path) }
    else if (ev.key === 'Enter' && selected && picked.length === 1) canEdit ? startRename(selected.name) : open(selected)
    else if (ev.key === 'F2' && selected && canEdit) startRename(selected.name)
    else if (ev.key === 'Delete' && ev.shiftKey && selection.length && canEdit) askDelete(selection[0], path, selection)
    else if ((ev.key === 'Delete' || (mod && ev.key === 'Backspace')) && selection.length && canEdit) toTrash(selection, path)
    else if (ev.key === 'Backspace' && data?.parent != null) load(data.parent)
    else if (ev.key === ' ' && selected && !selected.dir) { ev.preventDefault(); open(selected) }
    else if (ev.key === 'Escape') { sel = null; menu = null }
  }
  // Raccourcis valables dans toute la fenêtre (pas seulement la liste)
  function winKeys(ev) {
    const mod = ev.ctrlKey || ev.metaKey
    if (mod && ev.key === 'f') { ev.preventDefault(); searchEl.focus() }
    else if (mod && ev.shiftKey && ev.key.toLowerCase() === 'n' && canEdit) { ev.preventDefault(); newFolder() }
    else if (mod && ev.altKey && ev.key.toLowerCase() === 'n' && canEdit) { ev.preventDefault(); newFile() }
    else if (mod && ev.key === '1') { ev.preventDefault(); setView('icons') }
    else if (mod && ev.key === '2') { ev.preventDefault(); setView('list') }
    else if (ev.key === 'Escape' && menu) menu = null
  }

  useMenus(() => {
    const some = selection.length > 0
    return [
      { label: 'Fichier', items: [
        { label: 'Nouveau dossier', kbd: 'Ctrl Maj N', run: newFolder, disabled: !canEdit },
        { label: 'Nouveau fichier', kbd: 'Ctrl Alt N', run: newFile, disabled: !canEdit },
        '-',
        { label: 'Ouvrir', kbd: 'Ctrl O', run: () => open(selected), disabled: !selected },
        { label: 'Renommer', kbd: 'F2', run: () => startRename(selected.name), disabled: !selected || !canEdit },
        { label: 'Dupliquer', kbd: 'Ctrl D', run: () => duplicate(selection, path), disabled: !some || !canEdit },
        { label: 'Compresser', run: () => compress(selection, path), disabled: !some || !canEdit },
        '-',
        { label: 'Placer dans la corbeille', kbd: 'Suppr', run: () => toTrash(selection, path), disabled: !some || !canEdit },
      ] },
      { label: 'Édition', items: [
        { label: 'Couper', kbd: 'Ctrl X', run: () => setClip('cut', selection, path), disabled: !some || !canEdit },
        { label: 'Copier', kbd: 'Ctrl C', run: () => setClip('copy', selection, path), disabled: !some },
        { label: 'Coller', kbd: 'Ctrl V', run: () => paste(path), disabled: !clip || !canEdit },
        '-',
        { label: 'Tout sélectionner', kbd: 'Ctrl A', run: () => { picked = entries.map((e) => e.name); sel = entries.at(-1)?.name ?? null } },
        { label: 'Rechercher', kbd: 'Ctrl F', run: () => searchEl?.focus() },
      ] },
      { label: 'Présentation', items: [
        { label: 'En icônes', kbd: 'Ctrl 1', checked: view === 'icons', run: () => setView('icons') },
        { label: 'En liste', kbd: 'Ctrl 2', checked: view === 'list', run: () => setView('list') },
      ] },
      { label: 'Aller', items: [
        { label: 'Précédent', run: goBack, disabled: !back.length },
        { label: 'Dossier parent', kbd: 'Ctrl ↑', run: () => load(data.parent), disabled: data?.parent == null },
        '-',
        { label: 'Corbeille', run: () => openSpecial('trash') },
        { label: 'Liens de partage', run: () => openSpecial('shares') },
      ] },
    ]
  })

  // ---- Envoi ----
  async function send(files) {
    if (!canEdit) return
    for (const file of files) {
      const u = $state({ id: crypto.randomUUID(), name: file.name, progress: 0, error: null, done: false })
      uploads = [...uploads, u]
      try {
        const r = await uploadFile(path, file, (p) => (u.progress = p))
        u.done = true
        u.name = r.name
        store.toast(`${r.name} envoyé`)
      } catch (e) {
        u.error = e.message
        store.toast(`${file.name} : ${e.message}`, 'err')
      }
    }
    await load(path, false)
    setTimeout(() => (uploads = uploads.filter((u) => !u.done)), 2500)
  }
  const ondrop = (e) => { e.preventDefault(); dragging = false; send([...e.dataTransfer.files]) }
  const ondragover = (e) => { if (canEdit && e.dataTransfer?.types?.includes('Files')) { e.preventDefault(); dragging = true } }

  // ---- Déplacer par glisser-déposer (élément → dossier, raccourci de la barre latérale ou fil d'Ariane) ----
  let drag = $state(null) // { names, parent } : éléments en cours de glisser
  const MIME = 'application/x-atoll-entry'
  function dragStart(ev, e, parent = path) {
    if (!canIn(parent) || (parent === path && renaming === e.name)) return ev.preventDefault()
    menu = null
    if (parent === path && !picked.includes(e.name)) sel = e.name
    drag = { names: parent === path && picked.includes(e.name) ? [...picked] : [e.name], parent }
    ev.dataTransfer.setData(MIME, e.name)
    ev.dataTransfer.setData('text/plain', e.name)
    ev.dataTransfer.effectAllowed = 'move'
  }
  const dragEnd = () => { drag = null }
  async function moveTo(dest) {
    const names = drag?.names, from = drag?.parent
    drag = null
    if (!names?.length || !canIn(from)) return
    let ok = 0
    for (const name of names) {
      const src = join(from, name)
      if (dest === src || dest.startsWith(src + '/')) continue
      try {
        await postJson('/api/files/move', { path: src, dest })
        ok++
      } catch (err) {
        store.toast(`${name} : ${errText(err)}`, 'err')
      }
    }
    if (ok) store.toast(ok === 1 ? `« ${names[0]} » déplacé dans « ${dest.split('/').at(-1) || data.root_name} »` : `${ok} éléments déplacés dans « ${dest.split('/').at(-1) || data.root_name} »`)
    const moved = names.some((n) => { const src = join(from, n); return path === src || path.startsWith(src + '/') })
    await load(moved ? dest : path, false) // le dossier affiché a peut-être bougé
    touched(from, dest)
  }
  /** Action Svelte : fait de l'élément une cible de dépôt vers `dest` (null = pas une cible). */
  function dropzone(node, dest) {
    let d = dest
    const ok = () => drag && d !== null && d !== drag.parent && !drag.names.some((n) => d === join(drag.parent, n))
    const over = (ev) => { if (!ok()) return; ev.preventDefault(); ev.stopPropagation(); ev.dataTransfer.dropEffect = 'move'; node.classList.add('dz') }
    const leave = () => node.classList.remove('dz')
    const drop = (ev) => { leave(); if (!ok()) return; ev.preventDefault(); ev.stopPropagation(); moveTo(d) }
    node.addEventListener('dragover', over)
    node.addEventListener('dragenter', over)
    node.addEventListener('dragleave', leave)
    node.addEventListener('drop', drop)
    return {
      update(n) { d = n },
      destroy() { node.removeEventListener('dragover', over); node.removeEventListener('dragenter', over); node.removeEventListener('dragleave', leave); node.removeEventListener('drop', drop) },
    }
  }

  // ---- Créer / renommer sur place (comme le Finder) ----
  const errText = (err) => (err.message === 'Failed to fetch' ? 'Le serveur Atoll ne répond pas.' : err.message)
  async function newFolder() {
    if (!canEdit) return
    query = ''
    const name = freeName(data.entries.map((e) => e.name), 'dossier sans titre')
    try {
      await postJson('/api/files/mkdir', { path, name })
      await load(path, false)
      sel = name
      startRename(name)
    } catch (err) {
      store.toast(errText(err), 'err')
    }
  }
  async function newFile() {
    if (!canEdit) return
    query = ''
    const name = freeName(data.entries.map((e) => e.name), 'sans titre', '.txt')
    try {
      await postJson('/api/files/newfile', { path, name })
      await load(path, false)
      sel = name
      startRename(name)
    } catch (err) {
      store.toast(errText(err), 'err')
    }
  }

  // ---- Compresser, extraire, dupliquer, copier / couper / coller ----
  const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`
  async function refreshAfter(parent, select = null) {
    if (parent === path) { await load(path, false); if (select) sel = select } else touched(parent)
  }
  async function compress(list, parent) {
    if (!list.length) return
    working = 'Compression en cours…'
    try {
      const r = await postJson('/api/files/compress', { paths: list.map((e) => join(parent, e.name)) })
      store.toast(`« ${r.name} » créé (${plural(r.files, 'fichier', 'fichiers')})`)
      await refreshAfter(parent, r.name)
    } catch (err) {
      store.toast(`Compression impossible : ${errText(err)}`, 'err')
    } finally { working = '' }
  }
  async function extract(e, parent) {
    working = 'Extraction en cours…'
    try {
      const r = await postJson('/api/files/extract', { path: join(parent, e.name) })
      store.toast(`« ${r.name} » extrait (${plural(r.files, 'fichier', 'fichiers')}${r.skipped ? `, ${r.skipped} ignoré${r.skipped > 1 ? 's' : ''}` : ''})`)
      await refreshAfter(parent, r.name)
    } catch (err) {
      store.toast(`Extraction impossible : ${errText(err)}`, 'err')
    } finally { working = '' }
  }
  async function duplicate(list, parent) {
    working = 'Duplication en cours…'
    let last = null
    try {
      for (const e of list) last = (await postJson('/api/files/copy', { path: join(parent, e.name), dest: parent })).name
      store.toast(list.length === 1 ? `« ${last} » créé` : `${list.length} éléments dupliqués`)
    } catch (err) {
      store.toast(`Duplication impossible : ${errText(err)}`, 'err')
    } finally { working = '' }
    await refreshAfter(parent, list.length === 1 ? last : null)
  }
  function setClip(mode, list, parent) {
    if (!list.length) return
    clip = { mode, parent, names: list.map((e) => e.name) }
    store.toast(`${plural(list.length, 'élément', 'éléments')} ${mode === 'copy' ? 'copié' : 'coupé'}${list.length > 1 ? 's' : ''}`)
  }
  async function paste(dest) {
    const c = clip
    if (!c) return
    working = 'Collage en cours…'
    let ok = 0
    for (const name of c.names) {
      const src = join(c.parent, name)
      try {
        if (c.mode === 'copy') await postJson('/api/files/copy', { path: src, dest })
        else if (c.parent !== dest) await postJson('/api/files/move', { path: src, dest })
        else continue
        ok++
      } catch (err) {
        store.toast(`${name} : ${errText(err)}`, 'err')
      }
    }
    working = ''
    if (c.mode === 'cut' && ok) clip = null
    if (ok) store.toast(`${plural(ok, 'élément collé', 'éléments collés')} dans « ${dest.split('/').at(-1) || data.root_name} »`)
    await load(path, false)
    touched(dest, c.parent)
  }
  async function reveal(e, parent) { query = ''; await goToFile(e, parent) }

  async function newFolderIn(folder) {
    if (folder !== path) await load(folder)
    newFolder()
  }
  async function renameAt(e, parent) {
    if (parent !== path) await load(parent)
    startRename(e.name)
  }
  async function startRename(name) {
    menu = null
    sel = name
    renaming = name
    renameValue = name
    await tick()
    const input = viewEl.querySelector('input.rn')
    input?.focus()
    const dot = name.lastIndexOf('.')
    input?.setSelectionRange(0, dot > 0 ? dot : name.length) // sélectionne le nom sans l'extension
    input?.scrollIntoView({ block: 'nearest' })
  }
  async function commitRename() {
    if (renaming === null) return
    const from = renaming
    const to = renameValue.trim()
    renaming = null
    if (!to || to === from) return
    try {
      await postJson('/api/files/rename', { path: join(path, from), name: to })
      await load(path, false)
      sel = to
    } catch (err) {
      store.toast(`${from} : ${errText(err)}`, 'err')
    }
  }
  const renameKey = (ev) => {
    ev.stopPropagation()
    if (ev.key === 'Enter') { ev.preventDefault(); commitRename() }
    else if (ev.key === 'Escape') { ev.preventDefault(); renaming = null; viewEl.focus() }
  }
  const focusOnMount = (node) => { node.focus() }

  // ---- Corbeille : suppression récupérable ----
  async function toTrash(list, parent) {
    if (!list.length) return
    menu = null
    let ok = 0
    for (const e of list) {
      try {
        await postJson('/api/files/trash', { path: join(parent, e.name) })
        ok++
      } catch (err) {
        store.toast(`${e.name} : ${errText(err)}`, 'err')
      }
    }
    if (ok) store.toast(ok === 1 ? `« ${list[0].name} » placé dans la corbeille` : `${ok} éléments placés dans la corbeille`)
    const gone = list.some((en) => { const f = join(parent, en.name); return path === f || path.startsWith(f + '/') })
    await load(gone ? parent : path, false)
    touched(parent)
  }
  async function restoreItem(item) {
    try {
      const r = await postJson(`/api/trash/${item.id}/restore`, {})
      store.toast(`« ${item.name} » restauré dans /${r.path.split('/').slice(0, -1).join('/')}`)
      tsel = null
      kids = {}
      await loadSpecial()
    } catch (err) { store.toast(`Restauration impossible : ${errText(err)}`, 'err') }
  }

  // ---- Liens de partage ----
  let sdlg = $state()
  let share = $state(null) // { path, name, dir, hours, password, maxdl, link, error, busy }
  function askShare(e, parent) {
    menu = null
    share = { path: join(parent, e.name), name: e.name, dir: e.dir, hours: 168, password: '', maxdl: '', link: null, error: '', busy: false, copied: false }
    sdlg.showModal()
  }
  const closeShare = () => { sdlg.close(); share = null }
  async function createShare(ev) {
    ev.preventDefault()
    if (share.link) return closeShare()
    const body = { path: share.path, hours: share.hours }
    if (share.password) body.password = share.password
    if (share.maxdl !== '' && share.maxdl !== null) body.max_downloads = Number(share.maxdl)
    share.busy = true
    share.error = ''
    try {
      const j = await postJson('/api/shares', body)
      share.link = shareUrl(location.origin, j.token)
      if (special === 'shares') loadSpecial()
    } catch (err) { share.error = errText(err) } finally { share.busy = false }
  }
  async function copyText(text, what = 'Lien copié') {
    try { await navigator.clipboard.writeText(text); store.toast(what) } catch { store.toast('Copie impossible dans ce navigateur', 'err') }
  }
  async function revoke(l) {
    try {
      const r = await fetch(`/api/shares/${l.token}`, { method: 'DELETE' })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'Révocation refusée.')
      store.toast('Lien révoqué')
      tsel = null
      await loadSpecial()
    } catch (err) { store.toast(errText(err), 'err') }
  }

  // ---- Supprimer / informations (boîte de dialogue) ----
  let dlg = $state()
  let action = $state(null) // { kind: 'delete' | 'info', entry, recursive? }
  let busy = $state(false)
  let formError = $state('')
  const ask = (kind, entry, parent = path, entries = [entry]) => {
    menu = null
    action = { kind, entry, entries, parent, recursive: false }
    formError = ''
    dlg.showModal()
  }
  const askDelete = (e, parent = path, entries = [e]) => ask('delete', e, parent, entries)
  const closeDlg = () => { dlg.close(); action = null }
  async function run(ev) {
    ev.preventDefault()
    if (action.kind === 'info') return closeDlg()
    busy = true
    formError = ''
    if (action.kind === 'purge' || action.kind === 'empty') {
      try {
        if (action.kind === 'purge') await postJson(`/api/trash/${action.entry.id}/purge`, { confirm: true })
        else await postJson('/api/trash/empty', { confirm: true })
        store.toast(action.kind === 'purge' ? `« ${action.entry.name} » supprimé définitivement` : 'Corbeille vidée')
        closeDlg()
        tsel = null
        await loadSpecial()
      } catch (err) { formError = errText(err) } finally { busy = false }
      return
    }
    const list = [...action.entries], parent = action.parent
    let done = 0
    try {
      for (const en of list) {
        await postJson('/api/files/delete', { path: join(parent, en.name), confirm: true, recursive: action.recursive })
        done++
      }
      store.toast(done === 1 ? `« ${list[0].name} » supprimé` : `${done} éléments supprimés`)
      closeDlg()
      const gone = list.some((en) => { const f = join(parent, en.name); return path === f || path.startsWith(f + '/') })
      await load(gone ? parent : path, false) // on supprimait peut-être le dossier affiché
      touched(parent)
    } catch (err) {
      formError = errText(err)
      if (done) { action.entries = list.slice(done); await load(path, false) } // ce qui reste à supprimer
      if (/pas vide/.test(formError)) action.recursive = true // propose « supprimer avec son contenu »
    } finally {
      busy = false
    }
  }

  // ---- Menu contextuel ----
  /** `parent` = dossier qui contient l'élément (null = racine d'un emplacement) ; `full` = chemin de l'élément. */
  function context(ev, entry, parent = path, full = entry ? join(path, entry.name) : path) {
    ev.preventDefault()
    ev.stopPropagation()
    if (special && parent === path) return // pas de menu de dossier dans la corbeille ni dans les liens
    if (renaming) commitRename()
    let multi = null
    if (parent === path) {
      if (!entry) sel = null
      else if (!picked.includes(entry.name)) { sel = entry.name; picked = [entry.name]; anchor = entry.name }
      else { sel = entry.name; if (picked.length > 1) multi = entries.filter((x) => picked.includes(x.name)) }
    }
    const r = root.getBoundingClientRect()
    menu = { entry, parent, full, multi, x: Math.max(4, Math.min(ev.clientX - r.left, r.width - 234)), y: Math.max(4, ev.clientY - r.top) }
    tick().then(() => {
      const el = root.querySelector('.cmenu')
      if (!el || !menu) return
      menu.y = Math.max(4, Math.min(menu.y, r.height - el.offsetHeight - 4)) // le menu reste dans la fenêtre
      el.querySelector('button:not(:disabled)')?.focus()
    })
  }
  function menuKeys(ev) {
    const items = [...ev.currentTarget.querySelectorAll('button:not(:disabled)')]
    const i = items.indexOf(document.activeElement)
    if (ev.key === 'ArrowDown') { ev.preventDefault(); items[(i + 1) % items.length].focus() }
    else if (ev.key === 'ArrowUp') { ev.preventDefault(); items[(i - 1 + items.length) % items.length].focus() }
    else if (ev.key === 'Escape') { ev.preventDefault(); menu = null; viewEl.focus() }
  }
  const pick = (fn) => () => { const m = menu; menu = null; fn(m) } // l'action reçoit l'état du menu (il est vidé avant)
  async function copyPath(full) {
    try {
      await navigator.clipboard.writeText('/' + full)
      store.toast('Chemin copié')
    } catch {
      store.toast('Copie impossible dans ce navigateur', 'err')
    }
  }
  const dirs = $derived(data?.entries.filter((e) => e.dir).length ?? 0)
  const ext = (name) => extOf(name).slice(0, 4).toUpperCase()
</script>

{#snippet node(p, e, depth, parent)}
  {@const open = !!expanded[p]}
  {@const list = e.dir ? kids[p] : null}
  {@const kind = entryKind(e)}
  {@const here = e.dir ? path === p : parent === path && picked.includes(e.name)}
  <div class="tn" class:on={here} role="treeitem" tabindex="-1" aria-selected={here} aria-expanded={e.dir && list?.length !== 0 ? open : undefined}
       style:padding-left="{depth * 14}px" use:dropzone={e.dir ? p : null}
       draggable={parent !== null && canIn(parent)} ondragstart={(ev) => dragStart(ev, e, parent)} ondragend={dragEnd}
       oncontextmenu={(ev) => context(ev, e, parent, p)}>
    <button class="chev" class:open class:none={!e.dir || list?.length === 0} tabindex="-1" aria-label="{open ? 'Replier' : 'Déplier'} {e.name}" onclick={() => toggle(p)}>
      <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true"><path d="m2 1 3 3-3 3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <button class="tl" class:file={!e.dir} title={e.name}
            onclick={() => (e.dir ? load(p) : goToFile(e, parent))} ondblclick={() => !e.dir && openAt(e, p)}>
      <span class="ti {kind}">{#if isZip(e)}<img class="zi" src={zipIcon} alt="">{:else}<Icon name={kind === 'dir' ? 'folder' : kind === 'image' ? 'image' : 'file'} size={15} />{/if}</span><span>{e.name}</span>
    </button>
  </div>
  {#if open && list?.length}
    <div role="group">
      {#each list as k (k.name)}
        {@render node(p ? `${p}/${k.name}` : k.name, k, depth + 1, p)}
      {/each}
    </div>
  {/if}
{/snippet}

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="app" bind:this={root} role="region" aria-label="Fichiers" {ondrop} {ondragover} ondragleave={() => (dragging = false)} onkeydown={winKeys}>
  <div class="split">
    <nav class="places" aria-label="Raccourcis">
      <h3>Emplacements</h3>
      <div role="tree" aria-label="Arborescence">
        {#each data?.places ?? [] as p (p.path)}
          {@render node(p.path, { name: p.name, dir: true }, 0, null)}
        {/each}
      </div>
      {#if data?.writable && canShare}
        <h3>Autres</h3>
        <button class="spec" class:on={special === 'trash'} onclick={() => openSpecial('trash')}><Icon name="trash" size={14} /> Corbeille{#if trash?.items.length} <span class="cnt">{trash.items.length}</span>{/if}</button>
        <button class="spec" class:on={special === 'shares'} onclick={() => openSpecial('shares')}><Icon name="link" size={14} /> Liens partagés</button>
      {/if}
      {#if session.enabled && !session.admin}
        <p class="note">Session invitée.<br><button class="link" onclick={() => (shell.login = true)}>Se connecter</button> pour parcourir tout le disque.</p>
      {/if}
    </nav>

    <div class="main">
    <div class="toolbar" data-drag>
      <div class="tgroup">
      <button class="tool" onclick={goBack} disabled={!back.length} aria-label="Précédent" title="Précédent">
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
      <button class="tool" onclick={() => load(data.parent)} disabled={!data || data.parent === null} aria-label="Dossier parent" title="Dossier parent (Ctrl+↑)">
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 10 8 5.5l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg></button>
      </div>
      <nav class="crumbs" aria-label="Emplacement">
        {#each crumbs(path, data?.root_name) as c, i}
          {#if i}<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="m3.5 2 3 3-3 3" fill="none" stroke="#8a9095" stroke-width="1.3"/></svg>{/if}
          <button class:cur={i === crumbs(path, data?.root_name).length - 1} use:dropzone={c.path} onclick={() => load(c.path)}
                  aria-current={i === crumbs(path, data?.root_name).length - 1 ? 'location' : undefined}>{c.name}</button>
        {/each}
      </nav>
      <div class="tgroup" role="group" aria-label="Présentation">
        <button class="tool" class:on={view === 'icons'} onclick={() => setView('icons')} aria-pressed={view === 'icons'} aria-label="Par icônes" title="Par icônes (Ctrl+1)">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="currentColor"><rect x="2" y="2" width="5" height="5" rx="1"/><rect x="9" y="2" width="5" height="5" rx="1"/><rect x="2" y="9" width="5" height="5" rx="1"/><rect x="9" y="9" width="5" height="5" rx="1"/></svg></button>
        <button class="tool" class:on={view === 'list'} onclick={() => setView('list')} aria-pressed={view === 'list'} aria-label="Par liste" title="Par liste (Ctrl+2)">
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="currentColor"><rect x="2" y="3" width="12" height="2" rx="1"/><rect x="2" y="7" width="12" height="2" rx="1"/><rect x="2" y="11" width="12" height="2" rx="1"/></svg></button>
      </div>
      {#if canEdit}
        <div class="tgroup">
        <button class="tool" onclick={newFolder} aria-label="Nouveau dossier" title="Nouveau dossier (Ctrl+Maj+N)"><Icon name="folder" size={14} /></button>
        <button class="tool" onclick={() => picker.click()} aria-label="Envoyer des fichiers" title="Envoyer des fichiers"><Icon name="upload" size={14} /></button>
        </div>
        <input bind:this={picker} type="file" multiple hidden onchange={(e) => { send([...e.currentTarget.files]); e.currentTarget.value = '' }}>
      {/if}
      <label class="search">
        <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="m10 10 4 4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
        <input bind:this={searchEl} bind:value={query} type="search" class="field" placeholder="Rechercher" aria-label="Rechercher dans ce dossier"
               onkeydown={(e) => { if (e.key === 'Escape') { query = ''; e.currentTarget.blur() } }}>
      </label>
    </div>

    {#if error}<div class="banner" role="alert">{error}</div>{/if}

    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <div class="view" bind:this={viewEl} tabindex="0" onkeydown={keys} role="grid" aria-label="Contenu du dossier"
         onclick={() => { sel = null; menu = null }}
         oncontextmenu={(e) => context(e, null)}>
      {#if special === 'trash'}
        <div class="sbar">
          <b>Corbeille</b><span class="mut">{trash ? `${trash.items.length} élément${trash.items.length > 1 ? 's' : ''} · ${formatSize(trash.total)} · purge automatique après ${trash.days} jours` : ''}</span><span class="grow"></span>
          <button class="btn" disabled={!trashSel} onclick={() => restoreItem(trashSel)}>Restaurer</button>
          <button class="btn" disabled={!trashSel} onclick={() => { action = { kind: 'purge', entry: trashSel, entries: [trashSel], parent: '' }; formError = ''; dlg.showModal() }}>Supprimer définitivement…</button>
          <button class="btn" disabled={!trash?.items.length} onclick={() => { action = { kind: 'empty', entry: {}, entries: [], parent: '' }; formError = ''; dlg.showModal() }}>Vider…</button>
        </div>
        {#if !trash}<p class="hint">Lecture de la corbeille…</p>
        {:else if !trash.items.length}<p class="hint">La corbeille est vide.</p>
        {:else}
          <table class="res">
            <thead><tr><th>Nom</th><th class="loc">Emplacement d’origine</th><th class="num">Taille</th><th class="date">Supprimé</th><th class="num">Reste</th></tr></thead>
            <tbody>
              {#each trash.items as it (it.id)}
                <tr class:sel={tsel === it.id} aria-selected={tsel === it.id} onclick={(ev) => { ev.stopPropagation(); tsel = it.id }} ondblclick={() => restoreItem(it)}>
                  <td class="name"><span class="ic {it.dir ? 'dir' : 'file'}"><Icon name={it.dir ? 'folder' : 'file'} size={16} /></span>{it.name}</td>
                  <td class="loc" title={'/' + it.parent}>{'/' + it.parent}</td>
                  <td class="num">{formatSize(it.size)}</td>
                  <td class="date">{formatDate(it.deleted_at * 1000)}</td>
                  <td class="num">{trashDaysLeft(it, trash.days)} j</td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
      {:else if special === 'shares'}
        <div class="sbar">
          <b>Liens partagés</b><span class="mut">Toute personne ayant le lien (et le mot de passe, s’il y en a un) peut télécharger.</span><span class="grow"></span>
          <button class="btn" disabled={!linkSel} onclick={() => copyText(shareUrl(location.origin, linkSel.token))}>Copier le lien</button>
          <button class="btn danger" disabled={!linkSel} onclick={() => revoke(linkSel)}>Révoquer</button>
        </div>
        {#if !links}<p class="hint">Lecture des liens…</p>
        {:else if !links.length}<p class="hint">Aucun lien. Clic droit sur un fichier ou un dossier → « Partager par lien… ».</p>
        {:else}
          <table class="res">
            <thead><tr><th>Élément</th><th>État</th><th class="num">Téléchargements</th><th class="date">Créé</th></tr></thead>
            <tbody>
              {#each links as l (l.token)}
                {@const st = shareState(l)}
                <tr class:sel={tsel === l.token} aria-selected={tsel === l.token} onclick={(ev) => { ev.stopPropagation(); tsel = l.token }}>
                  <td class="name"><span class="ic {l.dir ? 'dir' : 'file'}"><Icon name={l.dir ? 'folder' : 'file'} size={16} /></span>{l.name}<small class="sm">/{l.path}</small></td>
                  <td><span class="pill {st.tone}">{st.label}</span>{#if l.protected} <span class="pill">Mot de passe</span>{/if}</td>
                  <td class="num">{downloadsText(l)}</td>
                  <td class="date">{formatDate(l.created_at * 1000)}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
      {:else if !data && !error}
        <p class="hint">Lecture du dossier…</p>
      {:else if query.trim()}
        {#if searching && !found}
          <p class="hint">Recherche dans « {crumbs(path, data?.root_name).at(-1).name} » et ses sous-dossiers…</p>
        {:else if found?.failed}
          <p class="hint">La recherche a échoué.</p>
        {:else if found && !hits.length}
          <p class="hint">Aucun résultat pour « {query.trim()} » dans « {crumbs(path, data?.root_name).at(-1).name} » et ses sous-dossiers.</p>
        {:else if found}
          <table class="res">
            <thead><tr><th><button onclick={() => sortBy('name')}>Nom{#if sortKey === 'name'}<span class="arr" aria-hidden="true">{asc ? '▲' : '▼'}</span>{/if}</button></th><th class="loc">Emplacement</th><th class="num">Taille</th><th class="date">Modifié</th></tr></thead>
            <tbody>
              {#each hits as e (e.parent + '/' + e.name)}
                {@const kind = entryKind(e)}
                {@const full = join(e.parent, e.name)}
                <tr class:sel={rsel === full} aria-selected={rsel === full} onclick={(ev) => { ev.stopPropagation(); rsel = full; menu = null }}
                    ondblclick={() => openAt(e, full)} oncontextmenu={(ev) => { rsel = full; context(ev, e, e.parent, full) }}>
                  <td class="name"><span class="ic {kind}">{#if isZip(e)}<img class="zi" src={zipIcon} alt="">{:else}<Icon name={kind === 'dir' ? 'folder' : kind === 'image' ? 'image' : 'file'} size={16} />{/if}</span>{e.name}</td>
                  <td class="loc" title={'/' + e.parent}>{e.parent === path ? '—' : '/' + e.parent}</td>
                  <td class="num">{e.dir ? '' : formatSize(e.size)}</td>
                  <td class="date">{formatDate(e.modified)}</td>
                </tr>
              {/each}
            </tbody>
          </table>
          {#if found.truncated}<p class="hint">Résultats partiels : affine la recherche pour en voir davantage.</p>{/if}
        {/if}
      {:else if data && !data.entries.length}
        <p class="hint">Ce dossier est vide.{canEdit ? ' Glisse des fichiers ici, fais un clic droit ou utilise « Envoyer ».' : ''}</p>
      {:else if data && view === 'icons'}
        <div class="grid" role="presentation">
          {#each entries as e (e.name)}
            {@const kind = entryKind(e)}
            <!-- svelte-ignore a11y_click_events_have_key_events -->
            <div class="item" class:sel={picked.includes(e.name)} class:cut={clip?.mode === 'cut' && clip.parent === path && clip.names.includes(e.name)} role="row" tabindex="-1" aria-selected={picked.includes(e.name)}
                 draggable={canEdit && renaming !== e.name} ondragstart={(ev) => dragStart(ev, e)} ondragend={dragEnd} use:dropzone={e.dir ? join(path, e.name) : null}
                 onclick={(ev) => { ev.stopPropagation(); click(e, ev) }} ondblclick={() => !touch && open(e)} oncontextmenu={(ev) => context(ev, e)}>
              <div class="pic">
                {#if e.dir}
                  <svg viewBox="0 0 64 52" aria-hidden="true"><path d="M4 8a4 4 0 0 1 4-4h14l6 6h28a4 4 0 0 1 4 4v30a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" fill="#5fb4f2"/><path d="M4 16a4 4 0 0 1 4-4h48a4 4 0 0 1 4 4v28a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" fill="#3a9bea"/></svg>
                {:else if isZip(e)}
                  <img class="zip" src={zipIcon} alt="">
                {:else if kind === 'image'}
                  <img src={contentUrl(join(path, e.name))} alt="" loading="lazy" decoding="async">
                {:else}
                  <svg viewBox="0 0 48 60" aria-hidden="true"><path d="M6 4a3 3 0 0 1 3-3h20l13 13v42a3 3 0 0 1-3 3H9a3 3 0 0 1-3-3z" fill="#fff" stroke="#c9ccd1" stroke-width="1.5"/><path d="M29 1v10a3 3 0 0 0 3 3h10z" fill="#dfe2e6" stroke="#c9ccd1" stroke-width="1.5" stroke-linejoin="round"/>
                    {#if ext(e.name)}<text x="24" y="44" text-anchor="middle" font-size="{ext(e.name).length > 3 ? 9 : 11}" font-weight="700" fill={kind === 'text' ? '#27ae60' : '#6b7278'}>{ext(e.name)}</text>{/if}</svg>
                {/if}
              </div>
              {#if renaming === e.name}
                <input class="rn" bind:value={renameValue} onkeydown={renameKey} onblur={commitRename} onclick={(ev) => ev.stopPropagation()} ondblclick={(ev) => ev.stopPropagation()} aria-label="Nouveau nom" maxlength="255" autocomplete="off" use:focusOnMount>
              {:else}
                <span class="label">{e.name}</span>
              {/if}
            </div>
          {/each}
        </div>
      {:else if data}
        <table>
          <thead>
            <tr>
              {#each [['name', 'Nom', ''], ['size', 'Taille', 'num'], ['modified', 'Modifié', 'date']] as [k, label, cls]}
                <th class={cls} aria-sort={sortKey === k ? (asc ? 'ascending' : 'descending') : 'none'}>
                  <button onclick={() => sortBy(k)}>{label}{#if sortKey === k}<span class="arr" aria-hidden="true">{asc ? '▲' : '▼'}</span>{/if}</button>
                </th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each entries as e (e.name)}
              {@const kind = entryKind(e)}
              <tr class:sel={picked.includes(e.name)} class:cut={clip?.mode === 'cut' && clip.parent === path && clip.names.includes(e.name)} draggable={canEdit && renaming !== e.name} ondragstart={(ev) => dragStart(ev, e)} ondragend={dragEnd} use:dropzone={e.dir ? join(path, e.name) : null} onclick={(ev) => { ev.stopPropagation(); click(e, ev) }} ondblclick={() => !touch && open(e)} oncontextmenu={(ev) => context(ev, e)} aria-selected={picked.includes(e.name)}>
                <td class="name">
                  <span class="ic {kind}">{#if isZip(e)}<img class="zi" src={zipIcon} alt="">{:else}<Icon name={kind === 'dir' ? 'folder' : kind === 'image' ? 'image' : 'file'} size={16} />{/if}</span>
                  {#if renaming === e.name}
                    <input class="rn" bind:value={renameValue} onkeydown={renameKey} onblur={commitRename} onclick={(ev) => ev.stopPropagation()} ondblclick={(ev) => ev.stopPropagation()} aria-label="Nouveau nom" maxlength="255" autocomplete="off" use:focusOnMount>
                  {:else}{e.name}{/if}
                </td>
                <td class="num">{e.dir ? '' : formatSize(e.size)}</td>
                <td class="date">{formatDate(e.modified)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>

  {#if uploads.length}
    <ul class="ups" aria-label="Envois en cours">
      {#each uploads as u (u.id)}
        <li>
          <span class="n">{u.name}</span>
          {#if u.error}<span class="err">{u.error}</span>
          {:else if u.done}<span>Envoyé</span>
          {:else}<span class="meter" role="progressbar" aria-label="Envoi de {u.name}" aria-valuenow={Math.round(u.progress * 100)} aria-valuemin="0" aria-valuemax="100"><i style:width="{u.progress * 100}%"></i></span>{/if}
        </li>
      {/each}
    </ul>
  {/if}

  <footer class="statusbar">
    {#if query.trim()}
      <span>{searching && !found ? 'Recherche…' : `${hits.length} résultat${hits.length > 1 ? 's' : ''}${found?.truncated ? ' (partiel)' : ''}`}</span>
    {:else if picked.length > 1}
      <span>{picked.length} éléments sélectionnés</span><span>{formatSize(selection.reduce((n, e) => n + (e.size ?? 0), 0))}</span>
    {:else if selected}
      <span>{selected.name}</span><span>{selected.dir ? 'Dossier' : `${KIND_LABEL[entryKind(selected)]}, ${formatSize(selected.size)}`}</span>
    {:else if data}
      <span>{query ? `${entries.length} résultat${entries.length > 1 ? 's' : ''}` : `${dirs} dossier${dirs > 1 ? 's' : ''}, ${data.entries.length - dirs} fichier${data.entries.length - dirs > 1 ? 's' : ''}`}</span>
      {#if data.truncated}<span>Seuls les 2000 premiers éléments sont affichés</span>{/if}
    {/if}
    <span class="grow"></span>
    {#if working}<span class="work">{working}</span>{/if}
    {#if clip}<span title="Presse-papiers">{clip.names.length} {clip.mode === 'cut' ? 'à déplacer' : 'copié' + (clip.names.length > 1 ? 's' : '')}</span>{/if}
    {#if data?.scope === 'host'}<span>Disque entier · {session.user}</span>{/if}
    {#if data && !data.writable}<span>Lecture seule</span>{/if}
  </footer>
    </div>
  </div>

  {#if menu}
    {@const en = menu.entry}
    {@const par = menu.parent}
    {@const full = menu.full}
    {@const many = menu.multi}
    <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
    <div class="catch" onclick={() => (menu = null)} oncontextmenu={(e) => { e.preventDefault(); menu = null }}></div>
    <!-- svelte-ignore a11y_interactive_supports_focus -->
    <div class="cmenu" style:left="{menu.x}px" style:top="{menu.y}px" role="menu" tabindex="-1" aria-label={en ? en.name : 'Dossier'} onkeydown={menuKeys}>
      {#if en && many}
        {@const rw = par !== null && canIn(par)}
        <p>{many.length} éléments</p>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => compress(m.multi, m.parent))}>Compresser {many.length} éléments</button>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => duplicate(m.multi, m.parent))}>Dupliquer</button>
        <hr>
        <button role="menuitem" onclick={pick((m) => setClip('copy', m.multi, m.parent))}>Copier</button>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => setClip('cut', m.multi, m.parent))}>Couper</button>
        <hr>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => toTrash(m.multi, m.parent))}>Placer {many.length} éléments dans la corbeille</button>
        <button role="menuitem" disabled={!rw} onclick={() => ask('delete', en, par, many)}>Supprimer définitivement…</button>
      {:else if en}
        {@const rw = par !== null && canIn(par)}
        <button role="menuitem" onclick={pick((m) => openAt(m.entry, m.full))}>Ouvrir</button>
        {#if !en.dir}<a role="menuitem" class="mi" href={contentUrl(full, true)} download={en.name} onclick={() => (menu = null)}>Télécharger</a>
        {:else}<a role="menuitem" class="mi" href={zipUrl(full)} download="{en.name}.zip" onclick={() => (menu = null)}>Télécharger en .zip</a>{/if}
        {#if isZip(en)}<button role="menuitem" disabled={!rw} onclick={pick((m) => extract(m.entry, m.parent))}>Extraire ici</button>{/if}
        {#if en.dir}
          <hr>
          <button role="menuitem" disabled={!canIn(full)} onclick={pick((m) => newFolderIn(m.full))}>Nouveau dossier</button>
          <button role="menuitem" disabled={!clip || !canIn(full)} onclick={pick((m) => paste(m.full))}>Coller dans ce dossier</button>
        {/if}
        <hr>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => renameAt(m.entry, m.parent))}>Renommer</button>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => compress([m.entry], m.parent))}>Compresser « {en.name.length > 22 ? en.name.slice(0, 21) + '…' : en.name} »</button>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => duplicate([m.entry], m.parent))}>Dupliquer</button>
        <hr>
        <button role="menuitem" disabled={par === null} onclick={pick((m) => setClip('copy', [m.entry], m.parent))}>Copier</button>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => setClip('cut', [m.entry], m.parent))}>Couper</button>
        <hr>
        <button role="menuitem" disabled={!rw} onclick={pick((m) => toTrash([m.entry], m.parent))}>Placer dans la corbeille</button>
        <button role="menuitem" disabled={!rw} onclick={() => askDelete(en, par)}>Supprimer définitivement…</button>
        <hr>
        <button role="menuitem" disabled={par === null || !canShare} onclick={pick((m) => askShare(m.entry, m.parent))}>Partager par lien…</button>
        {#if en.dir && data?.scope === 'host'}
          <button role="menuitem" disabled={!canShare} onclick={pick((m) => wm.open('partages', { share: '/' + m.full.replace(/^\/+/, '') }))}>Partager sur le réseau…</button>
        {/if}
        <button role="menuitem" disabled={par === null} onclick={() => ask('info', en, par)}>Lire les informations</button>
        <button role="menuitem" onclick={pick((m) => copyPath(m.full))}>Copier le chemin</button>
        {#if par !== null && (par !== path || query.trim())}<button role="menuitem" onclick={pick((m) => reveal(m.entry, m.parent))}>Afficher dans le dossier</button>{/if}
      {:else}
        <button role="menuitem" disabled={!canEdit} onclick={pick(newFolder)}>Nouveau dossier</button>
        <button role="menuitem" disabled={!canEdit} onclick={pick(newFile)}>Nouveau fichier texte</button>
        <button role="menuitem" disabled={!canEdit} onclick={pick(() => picker.click())}>Envoyer des fichiers…</button>
        <hr>
        <button role="menuitem" disabled={!clip || !canEdit} onclick={pick(() => paste(path))}>Coller{clip ? ` (${clip.names.length})` : ''}</button>
        <button role="menuitem" disabled={!entries.length} onclick={pick(() => { picked = entries.map((e) => e.name); sel = entries.at(-1)?.name ?? null })}>Tout sélectionner</button>
        <hr>
        <p>Présentation</p>
        <button role="menuitem" class="chk" class:on={view === 'icons'} onclick={pick(() => setView('icons'))}>Par icônes</button>
        <button role="menuitem" class="chk" class:on={view === 'list'} onclick={pick(() => setView('list'))}>Par liste</button>
        <hr>
        <p>Trier par</p>
        {#each Object.entries(SORTS) as [k, label]}
          <button role="menuitem" class="chk" class:on={sortKey === k} onclick={pick(() => { sortKey = k })}>{label}</button>
        {/each}
        <button role="menuitem" class="chk" class:on={!asc} onclick={pick(() => { asc = !asc })}>Ordre décroissant</button>
        <hr>
        <button role="menuitem" onclick={pick(() => load(path, false))}>Actualiser</button>
      {/if}
    </div>
  {/if}

  <dialog bind:this={sdlg} oncancel={() => (share = null)} aria-labelledby="sh-title" class="sharedlg">
    {#if share}
      <form onsubmit={createShare}>
        <h2 id="sh-title">Partager « {share.name} »</h2>
        {#if share.link}
          <p class="sub">Lien créé. Il fonctionne pour toute personne qui peut joindre ce serveur{share.password ? ', avec le mot de passe choisi' : ''}.</p>
          <input class="field" readonly value={share.link} aria-label="Lien de partage" onfocus={(e) => e.currentTarget.select()}>
          <div class="row"><button type="button" class="btn" onclick={() => copyText(share.link)}>Copier le lien</button><button class="btn primary">Terminé</button></div>
        {:else}
          <p class="sub">{share.dir ? 'Le dossier sera téléchargé en .zip.' : 'Le fichier sera téléchargeable.'} Chaque lien est révocable et inscrit au journal d'audit.</p>
          <label>Valable
            <select class="field" bind:value={share.hours}>{#each SHARE_DURATIONS as d}<option value={d.hours}>{d.label}</option>{/each}</select></label>
          <label>Mot de passe (facultatif)
            <input class="field" type="password" bind:value={share.password} autocomplete="new-password" maxlength="200"></label>
          <label>Limite de téléchargements (facultatif)
            <input class="field" type="number" min="1" max="100000" bind:value={share.maxdl} placeholder="Illimité"></label>
          {#if share.error}<p class="err" role="alert">{share.error}</p>{/if}
          <div class="row"><button type="button" class="btn" onclick={closeShare}>Annuler</button><button class="btn primary" disabled={share.busy}>Créer le lien</button></div>
        {/if}
      </form>
    {/if}
  </dialog>

  <dialog bind:this={dlg} oncancel={() => (action = null)} aria-labelledby="fa-title">
    {#if action}
      <form onsubmit={run}>
        {#if action.kind === 'delete'}
          <svg width="52" height="52" viewBox="0 0 56 56" aria-hidden="true"><rect x="4" y="4" width="48" height="48" rx="12" fill="#ff453a"/><path d="M19 21h18M24 21v-3h8v3M21 21l1 17h12l1-17" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>
          <h2 id="fa-title">{action.entries.length > 1 ? `Supprimer ${action.entries.length} éléments ?` : `Supprimer « ${action.entry.name} » ?`}</h2>
          <p class="sub">{#if action.recursive}Un dossier n'est pas vide : tout son contenu sera supprimé.{:else}{action.entries.length > 1 ? 'Les éléments seront supprimés' : 'L\'élément sera supprimé'} définitivement, sans passer par la corbeille.{/if} L'action est inscrite au journal d'audit.</p>
        {:else if action.kind === 'purge' || action.kind === 'empty'}
          <svg width="52" height="52" viewBox="0 0 56 56" aria-hidden="true"><rect x="4" y="4" width="48" height="48" rx="12" fill="#ff453a"/><path d="M19 21h18M24 21v-3h8v3M21 21l1 17h12l1-17" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>
          <h2 id="fa-title">{action.kind === 'purge' ? `Supprimer « ${action.entry.name} » définitivement ?` : 'Vider la corbeille ?'}</h2>
          <p class="sub">{action.kind === 'purge' ? 'L\'élément' : `Les ${trash?.items.length ?? 0} éléments`} sera{action.kind === 'purge' ? '' : 'ont'} supprimé{action.kind === 'purge' ? '' : 's'} sans retour possible. L'action est inscrite au journal d'audit.</p>
        {:else}
          <h2 id="fa-title">{action.entry.name}</h2>
          <dl class="info">
            <dt>Type</dt><dd>{action.entry.dir ? 'Dossier' : KIND_LABEL[entryKind(action.entry)]}</dd>
            {#if !action.entry.dir}<dt>Taille</dt><dd>{formatSize(action.entry.size)}</dd>{/if}
            <dt>Modifié</dt><dd>{new Date(action.entry.modified).toLocaleString('fr-FR')}</dd>
            <dt>Emplacement</dt><dd>/{action.parent}</dd>
          </dl>
        {/if}
        {#if formError}<p class="err" role="alert">{formError}</p>{/if}
        <div class="row">
          {#if action.kind !== 'info'}<button type="button" class="btn" onclick={closeDlg}>Annuler</button>{/if}
          <button class="btn" class:primary={action.kind === 'info'} class:danger={action.kind !== 'info'} disabled={busy}>
            {action.kind === 'info' ? 'OK' : action.kind === 'empty' ? 'Vider' : action.recursive ? 'Tout supprimer' : 'Supprimer'}
          </button>
        </div>
      </form>
    {/if}
  </dialog>

  {#if dragging}<div class="drop" aria-hidden="true">Dépose pour envoyer dans « {crumbs(path).at(-1).name} »</div>{/if}
</div>

<style>
  .app { position: relative; }
  .note { margin: 14px 8px 0; font-size: 12px; color: var(--muted); line-height: 1.45; }
  .link { border: 0; background: transparent; padding: 0; color: var(--accent); cursor: var(--cur-arrow); font: inherit; text-decoration: underline; }
  dialog { width: min(300px, calc(100vw - 24px)); }
  dialog::backdrop { background: rgba(0,0,0,.18); }
  dialog form { display: flex; flex-direction: column; align-items: stretch; gap: 10px; padding: 20px 22px 18px; }
  dialog svg { align-self: center; } dialog h2 { margin: 0; text-align: center; font-size: 14px; overflow-wrap: anywhere; }
  dialog .sub { margin: 0; text-align: center; font-size: 12px; color: var(--muted); line-height: 1.4; }
  dialog .err { margin: 0; color: #d1343b; font-size: 12px; text-align: center; }
  dialog .row { display: flex; gap: 8px; } dialog .row .btn { flex: 1; height: 28px; }
  .info { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; margin: 0; font-size: 12px; }
  .info dt { color: var(--muted); text-align: right; } .info dd { margin: 0; overflow-wrap: anywhere; }
  .grow { flex: 1; }
  .search { position: relative; display: flex; align-items: center; flex: none; }
  .search svg { position: absolute; left: 8px; color: var(--muted); pointer-events: none; }
  .search .field { width: 150px; padding-left: 26px; }
  .crumbs { flex: 1; min-width: 0; display: flex; align-items: center; gap: 0; padding: 0 2px; overflow: hidden; height: 32px; }
  .crumbs button { flex: none; border: 0; background: transparent; padding: 2px 6px; border-radius: 3px; cursor: var(--cur-arrow); }
  .crumbs button:hover { background: var(--accent-soft); }
  .crumbs .cur { font-weight: 700; font-size: 15px; }
  .split { flex: 1; min-height: 0; display: flex; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .places { width: 210px; flex: none; padding: 48px 6px 8px; margin: 8px; border-radius: calc(var(--radius) - 8px); background: var(--side-solid); box-shadow: var(--glass-rim); overflow: auto; }
  h3 { margin: 4px 6px 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
  .tn { display: flex; align-items: center; min-width: max-content; border-radius: 6px; }
  .tn:hover { background: rgba(0,0,0,.05); }
  .tn.on { background: rgba(0,0,0,.1); }
  .tn button { display: flex; align-items: center; border: 0; background: transparent; cursor: var(--cur-arrow); color: inherit; font: inherit; padding: 0; }
  .chev { flex: none; width: 16px; height: 26px; justify-content: center; color: var(--muted); border-radius: 4px; }
  .chev svg { transition: transform .12s; } .chev.open svg { transform: rotate(90deg); }
  .chev.none { visibility: hidden; }
  .chev:hover { color: var(--text); }
  .tl { flex: 1; gap: 7px; height: 26px; padding-right: 8px; text-align: left; white-space: nowrap; }
  .ti { flex: none; display: flex; color: #3d8fd9; }
  .ti.file { color: #6b7278; } .ti.image { color: #8e44ad; } .ti.text { color: #27ae60; }
  .tl span:last-child { overflow: hidden; text-overflow: ellipsis; }
  .view:focus-visible { outline-offset: -2px; }

  /* Vue par icônes */
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); grid-auto-rows: max-content; gap: 6px 4px; padding: 12px 10px; min-height: 100%; align-content: start; }
  .item { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 4px 2px; border-radius: 8px; cursor: var(--cur-arrow); min-width: 0; }
  .pic { width: 64px; height: 64px; display: flex; align-items: center; justify-content: center; border-radius: 6px; }
  .pic svg { width: 100%; height: 100%; filter: drop-shadow(0 1px 1.5px rgba(0,0,0,.18)); }
  .pic img { max-width: 100%; max-height: 100%; object-fit: contain; background: #fff; border: 2px solid #fff; border-radius: 3px; box-shadow: 0 0 0 .5px rgba(0,0,0,.25), 0 1px 3px rgba(0,0,0,.25); }
  .item.sel .pic { background: rgba(0,0,0,.1); }
  .label { max-width: 100%; padding: 1px 5px; border-radius: 4px; font-size: 12px; line-height: 1.25; text-align: center; overflow-wrap: anywhere;
           display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .item.sel .label { background: var(--accent); color: #fff; }
  .item.sel:focus-within .pic { background: rgba(0,0,0,.14); }
  input.rn { width: 100%; min-width: 0; height: 22px; padding: 0 4px; border: 0; border-radius: 4px; background: var(--view); color: var(--text); font: inherit; font-size: 12px; text-align: center; outline: 0;
             box-shadow: 0 0 0 2px var(--accent); }
  td.name input.rn { text-align: left; width: 240px; max-width: 100%; }

  /* Vue par liste */
  table { width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
  th { position: sticky; top: 0; height: 26px; padding: 0; background: var(--view); border-bottom: .5px solid var(--frame); box-shadow: inset -.5px 0 0 var(--line);
       text-align: left; font-weight: 500; font-size: 12px; color: var(--muted); }
  th button { width: 100%; height: 100%; padding: 0 8px; border: 0; background: transparent; text-align: inherit; font: inherit; color: inherit; cursor: var(--cur-arrow); }
  th button:hover { color: var(--text); }
  th.num { width: 100px; text-align: right; } th.num button { padding-right: 16px; } th.date { width: 130px; }
  .arr { margin-left: 5px; font-size: 8px; }
  td { height: 30px; padding: 0 8px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: var(--cur-arrow); }
  tbody tr:nth-child(even) td { background: var(--zebra); }
  tr.sel td:first-child { border-radius: 6px 0 0 6px; } tr.sel td:last-child { border-radius: 0 6px 6px 0; }
  tr.sel td { background: var(--accent) !important; color: #fff; }
  tr.sel .ic { color: #fff !important; }
  .name { display: flex; align-items: center; gap: 8px; }
  .ic { flex: none; display: flex; color: #6b7278; } .ic.dir { color: #3d8fd9; } .ic.image { color: #8e44ad; } .ic.text { color: #27ae60; }
  .num { text-align: right; font-variant-numeric: tabular-nums; padding-right: 16px; }
  .date { color: var(--muted); } tr.sel .date { color: #fff; }

  /* Cible de dépôt (déplacement) */
  :global(.item.dz) { background: var(--accent-soft); box-shadow: 0 0 0 2px var(--accent); }
  :global(tr.dz td) { background: var(--accent-soft) !important; color: var(--text) !important; }
  :global(.tn.dz), :global(.crumbs button.dz) { background: var(--accent-soft); box-shadow: 0 0 0 2px var(--accent); }
  .item[draggable='true'] { -webkit-user-drag: element; }
  .cut { opacity: .5; }
  .pic img.zip { border: 0; background: none; box-shadow: none; max-width: 100%; max-height: 100%; }
  .zi { width: 16px; height: 16px; display: block; }
  .work { color: var(--accent); }
  .res .loc, th.loc { width: 38%; color: var(--muted); overflow: hidden; text-overflow: ellipsis; }
  tr.sel .loc { color: #fff; }

  /* Menu contextuel */
  .catch { position: absolute; inset: 0; z-index: 40; }
  .cmenu { position: absolute; z-index: 41; width: 230px; max-height: calc(100% - 8px); overflow-y: auto; padding: 5px; display: flex; flex-direction: column;
           background: var(--glass-solid); color: var(--text); border-radius: 8px; box-shadow: var(--glass-rim), var(--glass-lift); }
  @supports (backdrop-filter: blur(1px)) { .cmenu { background: var(--glass-strong); backdrop-filter: var(--glass-filter); } }
  .cmenu p { margin: 0; padding: 3px 10px 2px 24px; font-size: 11px; font-weight: 600; color: var(--muted); }
  .cmenu hr { margin: 4px 6px; border: 0; border-top: .5px solid var(--frame); }
  .cmenu button, .cmenu .mi { display: block; height: 22px; line-height: 22px; padding: 0 10px 0 24px; border: 0; border-radius: 4px; background: transparent; text-align: left; cursor: var(--cur-arrow); color: inherit; text-decoration: none; font: inherit; }
  .cmenu button:hover:not(:disabled), .cmenu button:focus-visible, .cmenu .mi:hover, .cmenu .mi:focus-visible { background: var(--accent); color: #fff; outline: 0; }
  .cmenu button:disabled { color: var(--faint); }
  .cmenu button { position: relative; }
  .cmenu .chk.on::before { content: '✓'; position: absolute; left: 12px; }

  .ups { flex: none; list-style: none; margin: 0; padding: 4px 10px; background: var(--win); border-top: 1px solid var(--line); }
  .ups li { display: flex; align-items: center; gap: 12px; height: 26px; }
  .n { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .meter { width: 140px; height: 8px; border: 1px solid var(--frame); border-radius: 2px; background: var(--view); overflow: hidden; }
  .meter i { display: block; height: 100%; background: var(--accent); }
  .err { color: var(--bad); }
  .drop { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; border: 2px dashed var(--accent);
          background: rgba(47,125,225,.12); color: #1d5fae; font-weight: 600; pointer-events: none; z-index: 50; }
  .spec { display: flex; align-items: center; gap: 7px; width: 100%; border: 0; background: transparent; padding: 4px 8px; border-radius: 6px; cursor: var(--cur-arrow); font: inherit; text-align: left; color: inherit; }
  .spec:hover { background: rgba(0,0,0,.05); } .spec.on { background: rgba(0,0,0,.1); }
  .cnt { margin-left: auto; font-size: 11px; color: var(--muted); }
  .sbar { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-bottom: .5px solid var(--line); flex-wrap: wrap; }
  .sbar .btn { height: 24px; } .sbar .mut { color: var(--muted); font-size: 12px; }
  .sm { display: block; font-size: 11px; color: var(--muted); } tr.sel .sm { color: #fff; }
  .pill { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 11.5px; background: var(--soft); color: var(--text); }
  .pill.ok { background: var(--tone-ok-bg); color: var(--tone-ok-fg); } .pill.warn { background: var(--tone-warn-bg); color: var(--tone-warn-fg); }
  dialog.sharedlg { width: min(360px, calc(100vw - 24px)); } dialog label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
  dialog .field { height: 28px; }
  @media (max-width: 767px) { .places { display: none; } th.date, td.date { display: none; } td { height: 44px; } .search .field { width: 100px; } }
</style>
