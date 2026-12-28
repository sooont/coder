'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const { fixture } = require('./fixture.cjs')

test(
  'folder choices are bound to one destination and allow drafts without any writes',
  { timeout: 60000 },
  async (t) => {
    const sent = []
    const box = await fixture({
      git: false,
      inspectAdvice: (body) => {
        sent.push(JSON.stringify(body.messages))
        return 'Consider the sum.\n```suggestion 2-2\na + b\n```'
      },
    })
    const remotes = require('../lib/remote.cjs')
    const { Bench } = require('../lib/bench.cjs')
    const b = new Bench(box.root)
    const Original = remotes.Remote
    t.after(async () => {
      remotes.Remote = Original
      b.dispose()
      await box.close()
    })
    const config = path.join(process.env.CODER_HOME, 'remote.json')
    const options = [
      { name: 'Default', host: 'fixture-code', root: 'code/src' },
      { name: 'Lab', host: 'fixture-chooser', choose: true, drafts: true, outline: ['alpha'] },
    ]
    fs.writeFileSync(config, JSON.stringify(options))
    const { parse } = require('../bin/coder.cjs')
    const { start } = require('../lib/server.cjs')
    const cli = parse(['gui', '--site', 'lab', '--project', box.root])
    assert.equal(cli.opts.site, 'lab')
    assert.throws(() => parse(['gui', '--site', 'lab', '--remote']), /单独/)
    await assert.rejects(start(box.root, { site: 'unknown' }), /连接名称/)
    const sites = remotes.list()
    assert.equal(sites.length, 2)
    assert.equal(remotes.settings().id, sites[0].id)
    assert.ok(!JSON.stringify(await b.invoke('settings')).includes('fixture-chooser'))
    let source = 'not_selected_head\nfirst\nnot_selected_tail\n'
    const ops = []
    const { id } = sites[1]
    const allowed = ['alpha', 'beta']
    remotes.Remote = class extends Original {
      static async folders(asked) {
        assert.equal(asked, id)
        return allowed
      }
      constructor(...args) {
        super(...args)
        this.request = async (data) => {
          ops.push(data.op)
          if (data.op === 'tree') return { items: [] }
          if (data.op === 'file') return { rel: data.rel, text: source }
          throw Error('unexpected operation')
        }
      }
    }
    const call = (op, args = {}) => b.invoke(op, { generation: b.generation, ...args })
    for (const folder of ['alpha', '../other', '.hidden', 'nested/name', '']) {
      await assert.rejects(call('remote', { id, folder }), /选择/)
    }
    await assert.rejects(call('remote', { id }), /选择/)
    assert.deepEqual(ops, [])
    assert.deepEqual(await call('remoteFolders', { id }), allowed)
    await assert.rejects(call('remote', { id: sites[0].id, folder: 'alpha' }), /选择/)
    await assert.rejects(call('remote', { id, folder: 'other' }), /选择/)
    const opened = await call('remote', { id, folder: 'alpha' })
    assert.equal(opened.remote.site, id)
    assert.equal(opened.remote.folder, 'alpha')
    assert.equal(opened.remote.outline, true)
    assert.equal(opened.remote.includeOutline, false)
    const file = await call('file', { rel: 'sum.js' })
    const ref = { origin: opened.remote.id, rel: file.rel, version: file.version, start: 2, end: 2 }
    const args = { ref, draft: 'a - b' }
    const preview = await call('authorPreview', args)
    assert.equal(preview.readOnly, true)
    assert.equal(preview.id, undefined)
    assert.match(preview.diff, /\+a - b/)
    assert.equal(b.journal.proposal, null)
    for (const op of ['authorSave', 'apply', 'propose', 'permission', 'changes', 'scan'])
      await assert.rejects(call(op, { mode: 'build' }), /只读/)
    assert.throws(() => b.send({ mode: 'build', text: 'write' }), /只读/)
    if (process.env.CODER_ENGINE) {
      const answer = await call('advise', args)
      assert.equal(answer.change.after, 'a + b')
      assert.ok(sent.some((x) => x.includes('a - b')))
      assert.ok(sent.every((x) => !x.includes('not_selected')))
      assert.ok(box.requests.every((req) => !req.tools?.length))
    }
    source += 'modified\n'
    await assert.rejects(call('advise', args), /变化/)
    await assert.rejects(call('authorPreview', args), /变化/)
    await assert.rejects(call('remote', { id, folder: 'beta' }), /选择/)
    await call('remoteFolders', { id })
    const other = await call('remote', { id, folder: 'beta' })
    assert.notEqual(other.remote.id, opened.remote.id)
    assert.equal(other.remote.outline, false)
    assert.throws(() => b.remote.context(opened.initialTree.overview.id), /目录已更新/)
    await assert.rejects(call('authorPreview', args), /选择/)
    await assert.rejects(call('advise', args), /选择/)
    assert.ok(ops.every((op) => ['tree', 'file'].includes(op)))
    assert.equal(b.journal.proposal, null)
    fs.writeFileSync(config, JSON.stringify([options[0], options[0]]))
    assert.deepEqual(remotes.list(), [])
    fs.writeFileSync(config, JSON.stringify([{ ...options[1], root: 'no' }]))
    assert.deepEqual(remotes.list(), [])
  }
)
