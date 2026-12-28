'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const { promisify } = require('node:util')
const { execFile } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { fixture } = require('./fixture.cjs')
const run = promisify(execFile)
const skip =
  !process.env.CODER_ENGINE && 'Set CODER_ENGINE to the OpenCode executable to exercise the live transport.'
const cli = path.resolve(__dirname, '../bin/coder.cjs')

test(
  'real OpenCode, local model fixture, per-call approvals, fresh session load and CLI handoff',
  { skip, timeout: 110000 },
  async () => {
    const secret = process.platform === 'win32' ? randomUUID() : undefined
    const t = await fixture({ secret })
    const { Bench } = require('../lib/bench.cjs')
    const b = new Bench(t.root)
    const opts = { cwd: t.root, env: { ...process.env }, windowsHide: true, timeout: 24000 }
    const approved = []
    const answered = new Set()
    let allow = false
    b.on('changed', () => {
      const a = b.state().approval
      if (!a || answered.has(a.id)) return
      answered.add(a.id)
      const exact =
        a.kind === 'edit'
          ? a.files.length === 1 && a.files[0].rel === 'sum.js'
          : a.command === 'node --test sum.test.js'
      const yes = allow && exact
      approved.push([a.kind, yes])
      setImmediate(() => b.answer(a.id, yes))
    })
    try {
      await b.refreshHistory()
      assert.ok(b.agent, b.notice)
      t.actions.push(t.read, 'Ready')
      b.send({ text: 'Inspect sum.js', mode: 'discuss' })
      await b.running
      assert.equal(b.error, '')
      assert.deepEqual(t.requests.find((x) => !x.title).tools.sort(), ['glob', 'grep', 'read'])
      assert.ok(b.items.some((x) => x.text === 'Ready'))
      t.actions.push(t.edit)
      b.send({ text: 'Show the patch.', mode: 'build' })
      await b.running
      assert.match(fs.readFileSync(t.file, 'utf8'), /a-b/)
      allow = true
      t.actions.push(t.read, t.edit, t.test, 'Fixed.')
      b.send({ text: 'Apply one correction and run the test.', mode: 'build' })
      await b.running
      assert.equal(b.error, '')
      assert.deepEqual(approved, [
        ['edit', false],
        ['edit', true],
        ['execute', true],
      ])
      assert.match(fs.readFileSync(t.file, 'utf8'), /a\+b/)
      assert.equal(b.journal.summary().length, 1)
      assert.equal(b.items.find((x) => x.kind === 'execute').exit, 0)
      const id = b.session.id
      await b.refreshHistory()
      await b.load(id)
      assert.equal(b.mode, 'discuss')
      assert.ok(b.items.some((x) => x.text === 'Fixed.'))
      const list = await run(process.execPath, [cli, 'sessions'], opts)
      assert.ok(list.stdout.includes(id))
      const { start } = require('../lib/server.cjs')
      const app = await start(t.root, { session: id })
      try {
        assert.equal(app.bench.session.id, id)
        assert.equal(app.bench.mode, 'discuss')
        assert.ok(app.bench.items.some((x) => x.text === 'Fixed.'))
      } finally {
        app.close()
      }
      const known = await b.refreshHistory()
      for (const verb of ['ask', 'review']) {
        t.actions.push('CLI verified')
        const res = await run(process.execPath, [cli, verb, 'Check sum.js'], opts)
        assert.ok((res.stdout + res.stderr).includes('CLI verified'), verb + ' returned no reply')
      }
      const more = await b.refreshHistory()
      assert.ok(more.length >= known.length + 2)
      await b.load(more[0].id)
      assert.ok(b.items.some((x) => x.text?.includes('CLI verified')))
      if (secret) assert.ok(!JSON.stringify(b.state()).includes(secret))
    } finally {
      b.dispose()
      await t.close()
    }
  }
)
