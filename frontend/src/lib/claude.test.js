import { describe, expect, it } from 'vitest'
import { prependEvents, ago, baseName, mergeEvents, modeTone, summarize, MAX_EVENTS, dayLabel, groupSessions, groupEvents, toolsSummary, renderMarkdown, modelName, fmtTokens, contextLimit, latestTodos } from './claude.js'

const tool = (id, category, target, extra = {}) => ({ id, kind: 'tool', tool_use_id: id, category, target, ...extra })

describe('prependEvents', () => {
  it('place les anciens avant, sans doublon', () => {
    expect(prependEvents([{ id: '3' }, { id: '4' }], [{ id: '1' }, { id: '2' }, { id: '3' }]).map((e) => e.id)).toEqual(['1', '2', '3', '4'])
  })
})

describe('mergeEvents', () => {
  it('ignore les doublons et borne la liste', () => {
    const a = [{ id: '1' }]
    expect(mergeEvents(a, [{ id: '1' }])).toBe(a)
    expect(mergeEvents(a, [{ id: '2' }]).map((e) => e.id)).toEqual(['1', '2'])
    const big = Array.from({ length: MAX_EVENTS }, (_, i) => ({ id: String(i) }))
    const out = mergeEvents(big, [{ id: 'z' }])
    expect(out).toHaveLength(MAX_EVENTS)
    expect(out.at(-1).id).toBe('z')
  })
})

describe('summarize', () => {
  it('compte fichiers, commandes et tests', () => {
    const s = summarize([
      tool('a', 'read', '/x.py'), tool('b', 'read', '/x.py'), tool('c', 'edit', '/y.py'),
      tool('d', 'command', 'ls'), tool('e', 'command', 'pytest', { test: true }),
      { id: 'r', kind: 'result', tool_use_id: 'e', ok: false },
    ])
    expect(s.read).toEqual(['/x.py'])
    expect(s.changed).toEqual(['/y.py'])
    expect(s.commands).toBe(2)
    expect(s.tests).toEqual({ runs: 1, failed: 1, last: false })
  })
  it("un test sans résultat n'est ni réussi ni échoué", () => {
    expect(summarize([tool('e', 'command', 'pytest', { test: true })]).tests).toEqual({ runs: 1, failed: 0, last: null })
  })
})

it('baseName, modeTone, ago', () => {
  expect(baseName('/home/u/projet/')).toBe('projet')
  expect(baseName('C:\\a\\b')).toBe('b')
  expect(modeTone('bypassPermissions')).toBe('danger')
  expect(modeTone('inconnu')).toBe('off')
  const now = Date.parse('2026-12-03T12:00:00Z')
  expect(ago('2026-12-03T11:57:00Z', now)).toBe('il y a 3 min')
  expect(ago('2026-12-01T12:00:00Z', now)).toBe('il y a 2 j')
  expect(ago('nope', now)).toBe('')
})

describe('barre latérale des sessions', () => {
  const now = Date.parse('2026-12-04T15:00:00')
  const mk = (title, cwd, last, extra = {}) => ({ title, cwd, last_activity: last, preview: '', branch: null, ...extra })
  const list = [
    mk('Pull depuis main', '/home/u/atoll', '2026-12-04T10:00:00'),
    mk('Lancer le serveur', '/home/u/atoll', '2026-12-03T23:00:00'),
    mk('Ergonomie', '/home/u/cuix', '2026-12-01T10:00:00'),
    mk('Vieux sujet', '/home/u/cuix', '2026-10-01T10:00:00', { branch: 'claude/vieux' }),
  ]
  it('classe par date', () => {
    expect(dayLabel('2026-12-04T01:00:00', now)).toBe("Aujourd'hui")
    expect(dayLabel('2026-12-03T23:59:00', now)).toBe('Hier')
    expect(dayLabel('2026-12-01T10:00:00', now)).toBe('7 derniers jours')
    expect(dayLabel('2026-10-01T10:00:00', now)).toBe('Plus ancien')
    expect(dayLabel('nimporte quoi', now)).toBe('Plus ancien')
  })
  it('groupe par date en gardant l’ordre', () => {
    const g = groupSessions(list, { now })
    expect(g.map((x) => x.label)).toEqual(["Aujourd'hui", 'Hier', '7 derniers jours', 'Plus ancien'])
    expect(g[0].items[0].title).toBe('Pull depuis main')
  })
  it('groupe par dossier', () => {
    const g = groupSessions(list, { by: 'project', now })
    expect(g.map((x) => [x.label, x.items.length])).toEqual([['atoll', 2], ['cuix', 2]])
  })
  it('filtre par titre, dossier ou branche', () => {
    expect(groupSessions(list, { query: 'serveur', now }).flatMap((g) => g.items)).toHaveLength(1)
    expect(groupSessions(list, { query: 'CUIX', now }).flatMap((g) => g.items)).toHaveLength(2)
    expect(groupSessions(list, { query: 'claude/vieux', now }).flatMap((g) => g.items)).toHaveLength(1)
    expect(groupSessions(list, { query: 'zzz', now })).toEqual([])
  })
})

describe('conversation', () => {
  const tool = (id, category, target, extra = {}) => ({ id, kind: 'tool', tool_use_id: id, tool: 'X', category, target, ...extra })
  it('replie les outils consécutifs en une série', () => {
    const blocks = groupEvents([
      { id: 'u', kind: 'user', text: 'Salut' }, tool('t1', 'read', '/a'), tool('t2', 'read', '/b'), tool('t3', 'command', 'ls'),
      { id: 'a', kind: 'assistant', text: 'Fini' }, tool('t4', 'edit', '/a'),
    ])
    expect(blocks.map((b) => b.type)).toEqual(['user', 'tools', 'assistant', 'tools'])
    expect(blocks[1].items).toHaveLength(3)
    expect(toolsSummary(blocks[1].items)).toBe('Lit 2 fichiers, exécute 1 commande')
  })
  it('garde les images comme blocs à part', () => {
    const blocks = groupEvents([{ id: 'u:1', kind: 'image', uuid: 'u', index: 1 }, { id: 'a', kind: 'assistant', text: 'Vu' }])
    expect(blocks).toEqual([{ type: 'image', id: 'u:1', uuid: 'u', index: 1, sub: undefined, tool: false }, { type: 'assistant', id: 'a', text: 'Vu', ts: undefined }])
  })
  it('marque les images que Claude a regardées', () => {
    expect(groupEvents([{ id: 'x', kind: 'image', uuid: 'u', index: 0, sub: 1, tool: true }])[0]).toMatchObject({ sub: 1, tool: true })
  })
  it('garde seulement les échecs, rattachés à leur série', () => {
    const blocks = groupEvents([
      tool('t1', 'command', 'pytest'), { id: 'r1', kind: 'result', tool_use_id: 't1', ok: false, text: '1 failed' },
      { id: 'r2', kind: 'result', tool_use_id: 't1', ok: true, text: 'ok' },
    ])
    expect(blocks).toHaveLength(1)
    expect(blocks[0].failures).toEqual([{ id: 'r1', tool: 'pytest', text: '1 failed' }])
  })
})

describe('texte de Claude', () => {
  it('échappe le HTML', () => {
    expect(renderMarkdown('<img src=x onerror=alert(1)> & "q"')).toBe('<p>&lt;img src=x onerror=alert(1)&gt; &amp; &quot;q&quot;</p>')
    expect(renderMarkdown('`<b>`')).toBe('<p><code>&lt;b&gt;</code></p>')
  })
  it('met en forme code, gras, listes et paragraphes', () => {
    expect(renderMarkdown('Un **gras** et `code`\nsuite\n\nAutre')).toBe('<p>Un <strong>gras</strong> et <code>code</code><br>suite</p><p>Autre</p>')
    expect(renderMarkdown('- a\n- b\n\n1. c')).toBe('<ul><li>a</li><li>b</li></ul><ol><li>c</li></ol>')
    expect(renderMarkdown('```js\nif (a < b) {}\n```')).toBe('<pre><code>if (a &lt; b) {}</code></pre>')
    expect(renderMarkdown('## Titre')).toBe('<p class="h">Titre</p>')
  })
  it('supporte un bloc de code non fermé et le texte vide', () => {
    expect(renderMarkdown('```\nx')).toBe('<pre><code>x</code></pre>')
    expect(renderMarkdown('')).toBe('')
  })
})

describe('modèle, tokens, tâches', () => {
  it('nomme le modèle', () => {
    expect(modelName('claude-opus-5-5')).toBe('Opus 5.5')
    expect(modelName('claude-haiku-5-5-20261001')).toBe('Haiku 5.5')
    expect(modelName('sonnet')).toBe('Sonnet')
    expect(modelName('')).toBe('')
  })
  it('abrège les tokens', () => {
    expect([fmtTokens(950), fmtTokens(4500), fmtTokens(45200), fmtTokens(1250000)]).toEqual(['950', '4,5 k', '45 k', '1,3 M'])
  })
  it('choisit la fenêtre de contexte', () => {
    expect(contextLimit('claude-opus-5-5', 1000)).toBe(200000)
    expect(contextLimit('sonnet[1m]')).toBe(1e6)
    expect(contextLimit('x', 300000)).toBe(1e6)
  })
  it('prend la dernière liste de tâches', () => {
    expect(latestTodos([{ todos: [{ text: 'a' }] }, { kind: 'tool' }, { todos: [{ text: 'b' }] }])).toEqual([{ text: 'b' }])
    expect(latestTodos([])).toBe(null)
  })
  it('met les sessions en cours en haut', () => {
    const now = Date.parse('2026-12-06T12:00:00Z')
    const list = [{ id: 'a', last_activity: '2026-12-06T11:00:00Z' }, { id: 'b', last_activity: '2026-12-01T11:00:00Z' }, { id: 'c', active: true, last_activity: '2026-12-06T11:59:00Z' }]
    const g = groupSessions(list, { now, running: new Map([['b', 'running']]) })
    expect(g.map((x) => [x.label, x.items.map((s) => s.id)])).toEqual([['En cours', ['b', 'c']], ["Aujourd'hui", ['a']]])
  })
})
