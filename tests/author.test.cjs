'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const home = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-author-'))
process.env.CODER_HOME = path.join(home, 'data')
delete process.env.CODER_API_URL
delete process.env.CODER_API_KEY
const author = require('../lib/author.cjs')
const ws = require('../lib/workspace.cjs')
const { Bench } = require('../lib/bench.cjs')
require('node:test').after(() => fs.rmSync(home, { recursive: true, force: true, maxRetries: 5 }))
const file = path.join(home, 'code.js')
const ref = (start, end) => ({ rel: 'code.js', version: ws.fileInfo(home, 'code.js').version, start, end })
test('terminal entry points require a bounded, existing local selection', () => {
  fs.writeFileSync(file, 'left\nright\n')
  assert.deepEqual(author.reference(home, 'code.js:1-2'), ref(1, 2))
  assert.deepEqual(author.reference(home, './code.js:2'), ref(2, 2))
  assert.deepEqual(author.reference(home, file + ':1-2'), ref(1, 2))
  for (const value of ['code.js', 'code.js:2-1', 'code.js:0', 'code.js:1-999', '../other.js:1', '.env:1']) {
    assert.throws(() => author.reference(home, value))
  }
})
test('selection assembly preserves BOM, mixed line endings, indentation and trailing newline', () => {
  fs.writeFileSync(file, '\ufeffA\r\nB\nC\r\nD\n')
  const section = author.section(home, ref(2, 3))
  assert.equal(section.text, 'B\nC')
  assert.equal(section.replace('  你\n改').text, '\ufeffA\r\n  你\n改\r\nD\n')
  assert.equal(section.replace('B\nC').text, fs.readFileSync(file, 'utf8'))
  assert.equal(author.section(home, ref(1, 1)).replace('x').text, '\ufeffx\r\nB\nC\r\nD\n')
  assert.equal(author.section(home, ref(4, 4)).replace('x\ny').text, '\ufeffA\r\nB\nC\r\nx\ny\n')
  const stale = ref(1, 1)
  fs.writeFileSync(file, 'one\rtwo')
  assert.throws(() => author.section(home, stale), /变化/)
  assert.throws(() => author.section(home, { ...ref(1, 1), origin: 'remote' }), /本机项目/)
  assert.throws(() => author.section(home, ref(2, 3)), /超出/)
  assert.throws(() => author.section(home, ref(2, 1)), /120/)
  assert.equal(author.section(home, ref(2, 2)).replace('2').text, 'one\r2')
  fs.writeFileSync(file, '')
  assert.equal(author.section(home, ref(1, 1)).replace('first').text, 'first')
})

test('only one small, unambiguous suggestion inside the current draft is actionable', () => {
  const body = 'left\n  middle\nright'
  const parse = (text) => author.suggestion(text, body, 41)
  const proposal = 'Check `middle`.\n```suggestion 42-42\n  revised\n```'
  assert.deepEqual(parse(proposal), {
    note: 'Check `middle`.',
    change: { from: 42, to: 42, before: '  middle', after: '  revised' },
  })
  for (const bad of [
    'An explanation alone',
    proposal + '\n' + proposal,
    proposal + '\nAdditional text',
    proposal.replace('42-42', '40-42'),
    proposal.replace('42-42', '41-44'),
    proposal.replace('42-42', '43-41'),
    proposal.replace('42-42', '../../other.js'),
    proposal.replace('revised', 'middle'),
    proposal.replace('revised', 'one\ntwo\nthree\nfour\nfive\nsix\nseven'),
    proposal.replace('revised', '\u202einvalid'),
  ])
    assert.equal(parse(bad).change, undefined, bad)
  assert.equal(
    author.suggestion('One spot\n```suggestion 1-7\nnew\n```', 'x\n'.repeat(10), 1).change,
    undefined
  )
  assert.throws(() => author.question({ start: 1 }, ' ', ''), /非空/)
})
test('a manual selection needs a fresh preview and separate confirmation, then supports undo', async (t) => {
  fs.writeFileSync(file, 'header\nbefore\ntail\n')
  const b = new Bench(home)
  t.after(() => b.dispose())
  const call = (op, a) => b.invoke(op, { ...a, generation: b.generation })
  const current = ref(2, 2)
  await assert.rejects(call('authorSave', { id: 'unknown' }), /重新预览/)
  const first = await call('authorPreview', { ref: current, draft: 'v1' })
  assert.equal(fs.readFileSync(file, 'utf8'), 'header\nbefore\ntail\n')
  const second = await call('authorPreview', { ref: current, draft: 'v2' })
  await assert.rejects(call('authorSave', { id: first.id }), /重新预览/)
  fs.writeFileSync(file, 'header\nnew human change\ntail\n')
  await assert.rejects(call('authorSave', { id: second.id }), /其他程序改动/)
  await assert.rejects(call('authorPreview', { ref: current, draft: 'v3' }), /变化/)
  assert.equal(fs.readFileSync(file, 'utf8'), 'header\nnew human change\ntail\n')
  const final = await call('authorPreview', { ref: ref(2, 2), draft: 'human version', text: 'ignored' })
  assert.match(final.diff, /\+human version/)
  await call('authorSave', { id: final.id })
  await assert.rejects(call('authorSave', { id: final.id }), /重新预览/)
  assert.equal(fs.readFileSync(file, 'utf8'), 'header\nhuman version\ntail\n')
  const undo = await call('propose', { mode: 'build', undo: b.journal.summary()[0].id })
  await call('apply', { mode: 'build', id: undo.id })
  assert.equal(fs.readFileSync(file, 'utf8'), 'header\nnew human change\ntail\n')
})
