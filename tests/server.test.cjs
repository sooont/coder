'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')

test('suspended pages keep the host alive and only the last disconnect starts the grace period', async (t) => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-windows-'))
  const original = process.env.CODER_HOME
  const engine = process.env.CODER_ENGINE
  process.env.CODER_HOME = path.join(temp, 'settings')
  delete process.env.CODER_ENGINE
  t.after(() => {
    if (original === undefined) delete process.env.CODER_HOME
    else process.env.CODER_HOME = original
    if (engine !== undefined) process.env.CODER_ENGINE = engine
    fs.rmSync(temp, { recursive: true, force: true, maxRetries: 3 })
  })
  t.mock.timers.enable({ apis: ['setInterval', 'Date'], now: Date.now() })
  const { start } = require('../lib/server.cjs')
  const app = await start(temp)
  t.after(app.close)
  const post = (op, token = app.bootstrap.split('#')[1]) =>
    fetch(app.origin + '/api/' + op, {
      method: 'POST',
      headers: { origin: app.origin, 'content-type': 'application/json', 'x-coder-session': token },
      body: '{}',
    })
  const advance = (seconds) => {
    for (let n = 0; n < seconds; n += 5) t.mock.timers.tick(5000)
  }
  async function open() {
    const dropped = new Promise((resolve) =>
      app.srv.once('request', (_req, res) => res.once('close', resolve))
    )
    const response = await post('window')
    assert.equal(response.status, 200)
    return async () => {
      await response.body.cancel()
      await dropped
    }
  }
  assert.equal((await post('window', 'invalid')).status, 403)
  const first = await open(),
    second = await open()
  advance(3600)
  assert(app.srv.listening)
  await first()
  await (await post('leave')).json()
  advance(3600)
  assert(app.srv.listening)
  await (await post('state')).json()
  await second()
  advance(220)
  assert(app.srv.listening)
  // Windows can jump forward hours across sleep. Give the UI time to resume.
  t.mock.timers.setTime(Date.now() + 7200000)
  t.mock.timers.tick(5000)
  assert(app.srv.listening)
  const reopened = await open()
  await reopened()
  await (await post('leave')).json()
  advance(40)
  assert(app.srv.listening)
  advance(15)
  assert(!app.srv.listening)
})

test('local window, header checks, isolated projects and stale actions', async () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-web-'))
  const other = path.join(temp, 'second')
  fs.mkdirSync(other)
  process.env.CODER_HOME = path.join(temp, 'settings')
  delete process.env.CODER_ENGINE
  const app = await require('../lib/server.cjs').start(temp)
  try {
    const request = (op, data = {}, headers = {}) =>
      fetch(app.origin + '/api/' + op, {
        method: 'POST',
        headers: {
          origin: app.origin,
          'content-type': 'application/json',
          'x-coder-session': app.bootstrap.split('#')[1],
          ...headers,
        },
        body: JSON.stringify({ generation: 1, ...data }),
      })
    const html = await fetch(app.origin)
    assert.equal(html.status, 200)
    const page = await html.text()
    assert.ok(page.includes('Coder') && !page.includes(app.bootstrap.split('#')[1]))
    assert.equal((await request('state', {}, { 'x-coder-session': 'wrong' })).status, 403)
    assert.equal((await request('state', {}, { origin: 'null' })).status, 403)
    assert.equal((await request('state')).status, 200)
    const old = (await (await request('state')).json()).result
    app.bench.add('assistant', 'pair')
    const diff = (await (await request('poll', { revision: old.revision, delta: true })).json()).result
    assert.equal(diff.changes[0].item.text, 'pair')
    assert.equal(diff.items, undefined)
    assert.equal((await fetch(app.origin + '/stream.js')).status, 200)
    const noModel = (await (await request('settings')).json()).result
    assert.equal(noModel.ready, false)
    const state = (await (await request('project', { root: other })).json()).result
    assert.equal(state.generation, 2)
    assert.equal((await request('tree', { rel: '' })).status, 400)
    assert.equal((await request('tree', { generation: 2, rel: '' })).status, 200)
  } finally {
    app.close()
    if (path.dirname(temp) === os.tmpdir() && path.basename(temp).startsWith('coder-web-'))
      fs.rmSync(temp, { recursive: true, force: true })
  }
})
test('GUI session selection accepts a project plus one ID and fails closed outside that project', async () => {
  process.env.CODER_HOME = path.join(os.tmpdir(), 'coder-empty-' + require('node:crypto').randomUUID())
  delete process.env.CODER_ENGINE
  const { parse } = require('../bin/coder.cjs')
  const parsed = parse(['gui', '--session', 'ses_example', '--project', __dirname])
  assert.equal(parsed.opts.session, 'ses_example')
  assert.throws(() => parse(['gui', '--session']), /session/)
  assert.throws(() => parse(['gui', '--session', '--last']), /session/)
  assert.throws(() => parse(['gui', '--session', 'one', '--session', 'two']), /session/)
  await assert.rejects(require('../lib/server.cjs').start(__dirname, { session: 'ses_example' }), /当前项目/)
})
