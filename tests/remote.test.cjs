'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { fixture } = require('./fixture.cjs')

test(
  'only selected remote text can enter an isolated, tool-free discussion',
  { timeout: 60000 },
  async (t) => {
    const box = await fixture({ git: false })
    const remote = require('../lib/remote.cjs')
    const { Bench } = require('../lib/bench.cjs')
    const { parse } = require('../bin/coder.cjs')
    const file = path.join(process.env.CODER_HOME, 'remote.json')
    const b = new Bench(box.root)
    t.after(async () => {
      b.dispose()
      await box.close()
    })
    const config = { name: 'Test', host: 'fixture-alias', root: 'code/project' }
    assert.equal(remote.settings(), null)
    fs.writeFileSync(file, JSON.stringify({ ...config, root: '../other' }))
    assert.equal(remote.settings(), null)
    fs.writeFileSync(file, JSON.stringify(config))
    const { id } = remote.settings()
    assert(!JSON.stringify(await b.invoke('settings')).includes(config.host))
    const selection = parse(['gui', '--remote', '--project', box.root])
    assert(selection.opts.remote)
    const calls = []
    let text = 'first\nsecond\nthird'
    class TestRemote extends remote.Remote {
      constructor(id) {
        super(id)
        this.request = async (data) => {
          calls.push(data)
          if (data.op === 'file') return { rel: data.rel, text, bytes: Buffer.byteLength(text) }
          if (data.op === 'find') return ['demo.js']
          if (data.op === 'locate') return { rel: data.rel, branches: [] }
          if (data.op === 'tree') return { items: [{ rel: 'demo.js', name: 'demo.js', dir: false }] }
          throw Error('unexpected method')
        }
      }
    }
    const original = remote.Remote
    remote.Remote = TestRemote
    t.after(() => {
      remote.Remote = original
    })
    const root = b.root
    const call = (op, data = {}) => b.invoke(op, { generation: b.generation, ...data })
    await assert.rejects(call('remote', { id: 'unknown' }), /已变更/)
    const opened = await call('remote', { id })
    assert.equal(opened.remote.name, 'Test')
    assert.notEqual(opened.root, root)
    assert.equal(opened.initialTree.items.length, 1)
    assert.equal(opened.remote.outline, false)
    const overview = opened.initialTree.overview
    assert.deepEqual(overview.entries, ['demo.js'])
    assert.equal(b.remote.context(), '')
    assert.match(b.remote.context(overview.id), /demo\.js/)
    assert.doesNotMatch(b.remote.context(overview.id), /fixture-alias|code\/project|first|second|third/)
    assert(!JSON.stringify(opened).includes(config.host))
    assert.equal((await call('locate', { text: '请看 demo.js 第 2 行' })).rel, 'demo.js')
    assert.equal(
      calls.some((x) => x.text || x.op === 'file'),
      false
    )
    for (const op of [
      'apply',
      'propose',
      'changes',
      'scan',
      'permission',
      'authorPreview',
      'authorSave',
      'advise',
    ])
      await assert.rejects(call(op), /远程目录只读/)
    await assert.rejects(call('file', { rel: '../outside.js' }), /有效/)
    assert.equal(await call('repo'), null)
    assert.equal(await call('focus'), null)
    const info = await call('file', { rel: 'demo.js' })
    const ref = { origin: id, rel: 'demo.js', start: 2, end: 2, version: info.version }
    const body = await b.remote.quote([ref])
    assert.match(body, /2 \| second/)
    assert.doesNotMatch(body, /first|third/)
    assert.equal(box.requests.length, 0)
    await assert.rejects(b.remote.quote([{ ...ref, origin: 'other' }]), /引用/)
    text += ' modified'
    await assert.rejects(b.remote.quote([ref]), /变化/)
    text = 'first\nsecond\nthird'
    if (process.env.CODER_ENGINE) {
      await b.refreshHistory()
      await assert.rejects(call('send', { mode: 'build', text: 'No edits' }), /只读/)
      b.send({ mode: 'discuss', text: 'Explain the selected line.', refs: [ref] })
      await b.running
      assert.equal(b.error, '')
      assert.ok(b.items.some((i) => i.type === 'assistant'))
      assert.ok(b.items[0].expanded.includes('2 | second'))
      assert.ok(box.requests.length > 0)
      assert.ok(box.requests.every((r) => !r.tools?.length))
      assert(!b.items[0].expanded.includes('目录摘要'))
      assert.throws(
        () => b.send({ mode: 'discuss', text: 'Overview', refs: [ref], overview: overview.id }),
        /目录附件/
      )
      assert.throws(() => b.send({ mode: 'discuss', text: 'Overview', overview: 'wrong' }), /目录已更新/)
      b.send({ mode: 'discuss', text: 'What is this project?', overview: overview.id })
      await b.running
      assert.equal(b.error, '')
      const recent = b.items.findLast((i) => i.type === 'user').expanded
      assert.match(recent, /目录摘要/)
      assert.match(recent, /demo\.js/)
      assert.doesNotMatch(recent, /first|second|third|fixture-alias/)
    }
    const requests = []
    b.remote.request = async (data) => {
      requests.push(data)
      return {
        items: [
          { name: 'src', dir: true },
          { name: 'README.md' },
          { name: 'main.py' },
          { name: 'compose.yaml' },
          { name: 'notes.log' },
          { name: 'data.json' },
          { name: '.env' },
          { name: 'file.key' },
          { name: 'secret.ts' },
          { name: 'auth.py' },
          { name: '../folder', dir: true },
          { name: 'weights.gguf' },
        ],
      }
    }
    const filtered = (await call('tree')).overview
    assert.deepEqual(filtered.entries, ['src/', 'README.md', 'main.py', 'compose.yaml'])
    assert.deepEqual(requests, [{ op: 'tree', rel: '' }])
    assert.throws(() => b.remote.context(overview.id), /目录已更新/)
    await call('project', { root })
    assert.equal(b.remote, null)
    assert.equal(b.root, root)
    await assert.rejects(b.invoke('file', { generation: opened.generation, rel: 'demo.js' }), /项目已切换/)
  }
)
