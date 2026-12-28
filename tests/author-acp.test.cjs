'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { fixture } = require('./fixture.cjs')

test(
  'isolated advice sees only the draft, with no tools or project writes',
  { skip: !process.env.CODER_ENGINE, timeout: 60000 },
  async (t) => {
    const sent = []
    const box = await fixture({
      git: false,
      inspectAdvice: (body) => {
        sent.push(JSON.stringify(body.messages))
        return 'Check both operands.\n```suggestion 2-2\nreturn a + b\n```'
      },
    })
    const { Bench } = require('../lib/bench.cjs')
    const ws = require('../lib/workspace.cjs')
    const b = new Bench(box.root)
    t.after(async () => {
      b.dispose()
      await box.close()
    })
    const original = '// context_not_sent\nold_disk_line\n// tail_not_sent\n'
    fs.writeFileSync(box.file, original)
    const version = ws.fileInfo(box.root, 'sum.js').version
    const args = {
      ref: { rel: 'sum.js', start: 2, end: 2, version },
      draft: 'return a - b',
      focus: 'Check the sign.',
      generation: b.generation,
    }
    const result = await b.invoke('advise', args)
    assert.equal(result.change.before, 'return a - b')
    assert.equal(result.change.after, 'return a + b')
    assert(sent.some((s) => s.includes(args.draft) && s.includes(args.focus)))
    assert(sent.every((s) => !/(context_not_sent|tail_not_sent|old_disk_line)/.test(s)))
    assert(box.requests.length > 0 && box.requests.every((x) => !x.tools?.length))
    assert.equal(b.session, null)
    assert.equal(b.items.length, 0)
    assert.equal(b.journal.proposal, null)
    assert.equal(fs.readFileSync(box.file, 'utf8'), original)
    const n = sent.length
    const ctrl = new AbortController()
    ctrl.abort()
    await assert.rejects(b.invoke('advise', args, ctrl.signal), /取消/)
    assert.equal(sent.length, n)
  }
)
