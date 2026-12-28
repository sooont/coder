'use strict'
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const http = require('node:http')
const { execFileSync } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { once } = require('node:events')

async function fixture({ secret, git = true, inspectAdvice } = {}) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-fixture-'))
  const root = path.join(temp, 'tiny project')
  fs.mkdirSync(root)
  process.env.CODER_HOME = path.join(temp, 'state')
  process.env.CODER_FOCUS_HOME = path.join(temp, 'focus')
  delete process.env.CODER_API_URL
  delete process.env.CODER_API_KEY
  fs.writeFileSync(path.join(root, 'sum.js'), 'module.exports = (a,b)=>a-b\n')
  fs.writeFileSync(
    path.join(root, 'sum.test.js'),
    "const assert=require('node:assert/strict')\nassert.equal(require('./sum.js')(2,3),5)\n"
  )
  if (git) {
    const g = (...args) => execFileSync('git', args, { cwd: root, windowsHide: true, stdio: 'ignore' })
    g('init', '-b', 'main')
    g('add', 'sum.js', 'sum.test.js')
    g(
      '-c',
      'user.email=coder@example.invalid',
      '-c',
      'user.name=Coder Tests',
      '-c',
      'commit.gpgSign=false',
      'commit',
      '-m',
      'fixture'
    )
  }
  const actions = []
  const requests = []
  const server = http.createServer(async (req, res) => {
    if (req.method !== 'POST' || req.url !== '/v1/chat/completions') {
      res.writeHead(404).end()
      return
    }
    let buf = ''
    for await (const chunk of req) buf += chunk
    const body = JSON.parse(buf)
    const title = !body.tools?.length
    if (secret && req.headers.authorization !== 'Bearer ' + secret) {
      res.writeHead(401).end()
      return
    }
    const action = inspectAdvice
      ? inspectAdvice(body)
      : title
        ? 'Check addition'
        : actions.shift() || '**完成** · sum.js 已检查。'
    requests.push({
      title,
      tools: body.tools?.map((t) => t.function.name),
      model: body.model,
      stream: !!body.stream,
    })
    if (action === 'DELAY') return
    const id = randomUUID()
    const base = {
      id: 'chatcmpl-' + id,
      object: 'chat.completion.chunk',
      created: Math.round(Date.now() / 1000),
      model: body.model,
    }
    const tool = typeof action === 'object'
    const delta = tool
      ? {
          role: 'assistant',
          tool_calls: [
            {
              index: 0,
              id: 'call-' + id,
              type: 'function',
              function: { name: action.name, arguments: JSON.stringify(action.args) },
            },
          ],
        }
      : { role: 'assistant', content: action }
    if (!body.stream) {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(
        JSON.stringify({
          ...base,
          object: 'chat.completion',
          choices: [{ index: 0, message: delta, finish_reason: tool ? 'tool_calls' : 'stop' }],
        })
      )
      return
    }
    res.writeHead(200, { 'Content-Type': 'text/event-stream' })
    for (const part of [
      { choices: [{ index: 0, delta, finish_reason: null }] },
      { choices: [{ index: 0, delta: {}, finish_reason: tool ? 'tool_calls' : 'stop' }] },
      { choices: [], usage: { prompt_tokens: 100, completion_tokens: 4, total_tokens: 104 } },
    ])
      res.write('data: ' + JSON.stringify({ ...base, ...part }) + '\n\n')
    res.end('data: [DONE]\n\n')
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const address = 'http://127.0.0.1:' + server.address().port + '/v1'
  const profile = require('../lib/profile.cjs')
  profile.saveConnection({ kind: 'custom', baseURL: address, model: 'tiny-model', apiKey: secret })
  profile.focusEnv()
  const file = path.join(root, 'sum.js')
  return {
    temp,
    root,
    file,
    address,
    actions,
    requests,
    profile,
    read: { name: 'read', args: { path: file } },
    edit: { name: 'edit', args: { path: file, oldString: 'a-b', newString: 'a+b' } },
    test: { name: 'shell', args: { command: 'node --test sum.test.js', description: 'Run addition test' } },
    async close() {
      server.close()
      server.closeAllConnections()
      if (path.dirname(temp) === os.tmpdir() && path.basename(temp).startsWith('coder-fixture-'))
        await fs.promises.rm(temp, { recursive: true, force: true, maxRetries: 15, retryDelay: 125 })
    },
  }
}
module.exports = { fixture }
