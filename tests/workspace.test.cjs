'use strict'
const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs'),
  path = require('node:path')
const { fixture } = require('./fixture.cjs')
const ws = require('../lib/workspace.cjs')
const { randomUUID } = require('node:crypto')
let t
before(async () => {
  t = await fixture()
})
after(async () => {
  await t?.close()
})

test('file tree, narrow search and root-bound references', async () => {
  const root = t.root
  fs.writeFileSync(path.join(root, '.env.sample'), 'unavailable')
  fs.writeFileSync(path.join(root, 'local.key'), 'unavailable')
  assert.deepEqual(
    ws.tree(root).items.map((e) => e.name),
    ['sum.js', 'sum.test.js']
  )
  assert.deepEqual(await ws.find(root, 'sum.'), ['sum.js', 'sum.test.js'])
  for (const name of [
    '..',
    '../sample.js',
    '.env.sample',
    '.git/config',
    'nested/.ssh/config',
    'local.key',
    'foo:bar',
  ])
    assert.throws(() => ws.fileInfo(root, name))
  const info = ws.fileInfo(root, 'sum.js')
  const ref = { rel: 'sum.js', start: 1, end: 1, version: info.version }
  assert.match(ws.quote(root, [ref]), /1 \| module\.exports/)
  assert.throws(() => ws.quote(root, [{ ...ref, start: 2 }]), /120/)
  assert.throws(() => ws.quote(root, [{ ...ref, version: 'old' }]), /变化/)
})
test('Git discovery, preview, guarded writes, explicit undo, preserved unrelated changes', async () => {
  const journal = new ws.Journal(t.root)
  const orig = ws.fileInfo(t.root, 'sum.js')
  const text = orig.text.replace('a-b', 'a+b')
  const p = journal.propose({ ...orig, text })
  assert.match(p.diff, /\+module\.exports.*a\+b/)
  assert.equal(ws.fileInfo(t.root, 'sum.js').text, orig.text)
  assert.throws(() => journal.apply(randomUUID()))
  journal.apply(p.id)
  assert.throws(() => journal.apply(p.id))
  const repo = await ws.repo(t.root)
  assert.equal(repo.branch, 'main')
  assert.ok(repo.changes.some((x) => x.rel === 'sum.js'))
  assert.ok(repo.changes.every((x) => !x.rel.startsWith('.env') && !x.rel.endsWith('.key')))
  assert.match(await ws.changes(t.root, 'sum.js'), /\+module\.exports/)
  const undo = journal.propose({ undo: journal.summary()[0].id })
  journal.apply(undo.id)
  assert.equal(ws.fileInfo(t.root, 'sum.js').text, orig.text)
  assert.equal(journal.summary().length, 0)
  const pre = journal.propose({ ...orig, text })
  fs.writeFileSync(t.file, 'newer work\n')
  assert.throws(() => journal.apply(pre.id), /其他程序/)
  assert.equal(fs.readFileSync(t.file, 'utf8'), 'newer work\n')
  fs.writeFileSync(t.file, orig.text)
})
test('tool review shows expected patch and refuses stale or incomplete proposals', () => {
  const text = fs.readFileSync(t.file, 'utf8')
  const tool = {
    kind: 'edit',
    content: [{ type: 'diff', path: t.file, oldText: text, newText: text.replace('a-b', 'a+b') }],
  }
  const result = ws.review(t.root, tool)
  assert.equal(result.display.files[0].rel, 'sum.js')
  assert.ok(ws.unchanged(t.root, result.files))
  fs.writeFileSync(t.file, 'new\n')
  assert.equal(ws.unchanged(t.root, result.files), false)
  assert.throws(() => ws.review(t.root, tool))
  fs.writeFileSync(t.file, text)
  assert.throws(() => ws.review(t.root, { kind: 'edit', content: [] }))
  assert.throws(() =>
    ws.review(t.root, { kind: 'execute', rawInput: { cwd: t.temp, command: 'node --version' } })
  )
})
test('new file preview does not create anything', () => {
  const out = path.join(t.root, 'added.js')
  const tool = {
    kind: 'edit',
    content: [{ type: 'diff', path: out, oldText: null, newText: 'const value=1\n' }],
  }
  const result = ws.review(t.root, tool)
  assert.equal(result.display.files[0].create, true)
  assert.equal(fs.existsSync(out), false)
  assert.equal(ws.unchanged(t.root, result.files), true)
})
test('profile, storage and provider configuration do not cross endpoints', () => {
  const p = t.profile
  assert.throws(() => p.validateCustom({ model: 'bad id', baseURL: 'http://localhost:8000' }))
  assert.throws(() => p.validateCustom({ model: 'x', baseURL: 'http://localhost:8000/v1?key=value' }))
  assert.throws(() => p.validateCustom({ model: 'x', baseURL: 'http://localhost:8000/v1/chat/completions' }))
  const a = p.connection()
  assert.equal(a.config.default_agent, 'discuss')
  assert.equal(a.config.agents.build.permissions.find((r) => r.action === 'shell').effect, 'ask')
  const env = p.environment(a)
  assert.equal(env.OPENCODE_DISABLE_PROJECT_CONFIG, '1')
  assert.equal(env.OPENCODE_DISABLE_AUTOUPDATE, '1')
  assert.ok(env.XDG_DATA_HOME.startsWith(t.temp))
  p.saveConnection({ kind: 'custom', baseURL: t.address, model: 'next-model' })
  assert.notEqual(p.connection().root, a.root)
  assert.equal(p.publicSettings().custom.hasKey, false)
})
test(
  'Windows encrypted key stays out of the UI, engine config and CLI arguments',
  { skip: process.platform !== 'win32' },
  () => {
    const token = randomUUID()
    const p = t.profile
    const spec = { kind: 'custom', baseURL: t.address, model: 'private-model' }
    p.saveConnection({ ...spec, apiKey: token })
    const inspect = JSON.stringify([p.settings(), p.publicSettings(), p.connection().config])
    assert.ok(!inspect.includes(token))
    assert.equal(p.publicSettings().custom.hasKey, true)
    const vault = require('../lib/vault.cjs')
    assert.equal(vault.resolve(p.SETTINGS, p.signature(spec)), token)
    p.saveConnection({ ...spec, model: 'separate-model' })
    assert.equal(p.publicSettings().custom.hasKey, false)
    assert.throws(() => vault.resolve(p.SETTINGS, p.signature(spec)))
  }
)
