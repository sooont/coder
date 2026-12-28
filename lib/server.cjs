'use strict'
const path = require('node:path')
const fs = require('node:fs')
const http = require('node:http')
const { randomBytes, timingSafeEqual } = require('node:crypto')
const { once } = require('node:events')
const { check } = require('./focus/core.cjs')
const { errorText } = require('./acp.cjs')
const { Bench } = require('./bench.cjs')
const { choose } = require('./desktop.cjs')
const web = path.resolve(__dirname, '../web')
const files = {
  '/': ['index.html', 'text/html'],
  '/app.js': ['app.js', 'text/javascript'],
  '/stream.js': ['stream.js', 'text/javascript'],
  '/file-panel.js': ['file-panel.js', 'text/javascript'],
  '/author.js': ['author.js', 'text/javascript'],
  '/author.css': ['author.css', 'text/css'],
  '/style.css': ['style.css', 'text/css'],
  '/coder.svg': ['coder.svg', 'image/svg+xml'],
  '/render.js': ['render.js', 'text/javascript'],
}

function tokenOK(token, input) {
  const b = Buffer.from(String(input || ''))
  return b.length === token.length && timingSafeEqual(token, b)
}
function reply(res, code, body, mime = 'application/json') {
  if (res.destroyed || res.writableEnded) return
  res.writeHead(code, { 'Content-Type': mime + '; charset=utf-8' })
  res.end(mime === 'application/json' ? JSON.stringify(body) : body)
}
async function bodyJSON(req) {
  check(req.headers['content-type'] === 'application/json', '无效的请求类型。')
  const parts = []
  let n = 0
  for await (const part of req) {
    n += part.length
    check(n <= 5 * 1024 * 1024, '请求超过大小限制。')
    parts.push(part)
  }
  return JSON.parse(Buffer.concat(parts).toString('utf8'))
}
async function start(root, options = {}) {
  check(
    !options.write || (!options.remote && !options.session && !options.site),
    '选区编辑仅支持单独打开本机文件。'
  )
  const initialSelection = options.write && require('./author.cjs').reference(root, options.write)
  let initialSite
  if (options.site) {
    check(!options.remote && !options.session, '请单独选择远程目标。')
    const targets = require('./remote.cjs')
      .list()
      .filter((x) => [x.name, ...x.aliases].some((n) => n.toLowerCase() === options.site.toLowerCase()))
    check(targets.length === 1, '请使用本机 remote.json 中唯一的连接名称或别名。')
    initialSite = targets[0].id
  }
  const bench = new Bench(root)
  if (options.remote) {
    const remote = require('./remote.cjs')
    const target = remote.settings()
    check(target, '请先在 Coder 数据目录配置 remote.json。')
    const source = new remote.Remote(target.id)
    bench.reset(source.sessionFolder(), source)
  }
  if (options.session) {
    try {
      await bench.refreshHistory()
      check(!bench.notice, bench.notice)
      await bench.load(options.session)
    } catch (error) {
      bench.dispose()
      throw error
    }
  }
  const token = Buffer.from(randomBytes(32).toString('hex'))
  let origin,
    seen = Date.now(),
    lastTick = seen,
    lastClient = false,
    windows = 0,
    choosing = false,
    closed = false
  const srv = http.createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store')
    res.setHeader('X-Content-Type-Options', 'nosniff')
    res.setHeader('X-Frame-Options', 'DENY')
    res.setHeader('Cross-Origin-Resource-Policy', 'same-origin')
    res.setHeader('Referrer-Policy', 'no-referrer')
    res.setHeader(
      'Content-Security-Policy',
      "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
    )
    const deny = () => reply(res, 403, { error: '连接已失效，请重新运行 coder gui。' })
    if ('http://' + req.headers.host !== origin) return deny()
    if (req.method === 'GET' && Object.hasOwn(files, req.url)) {
      const [file, type] = files[req.url]
      try {
        reply(res, 200, fs.readFileSync(path.join(web, file)), type)
      } catch {
        reply(res, 404, { error: '缺少窗口资源。' })
      }
      return
    }
    if (
      req.method !== 'POST' ||
      !/^\/api\/[A-Za-z]+$/.test(req.url) ||
      req.headers.origin !== origin ||
      !tokenOK(token, req.headers['x-coder-session'])
    )
      return deny()
    try {
      const op = req.url.slice(5)
      const a = await bodyJSON(req)
      seen = Date.now()
      lastClient = true
      // A suspended document can stop timers and polling while the browser
      // still owns its HTTP connection. Keep one authenticated response open
      // per document and release it on disconnect, even after a browser crash.
      if (op === 'window') {
        if (res.destroyed) return
        windows++
        res.once('close', () => {
          windows--
          seen = Date.now()
        })
        res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' })
        res.flushHeaders()
        return
      }
      let result
      if (op === 'poll') result = await bench.poll(a.revision, res, a)
      else if (op === 'advise') {
        const ctrl = new AbortController()
        res.once('close', () => ctrl.abort())
        result = await bench.invoke(op, a, ctrl.signal)
      } else if (op === 'pick') {
        check(!choosing, '已有一个选择窗口。')
        choosing = true
        try {
          result = await choose(bench.root, a.file === true)
        } finally {
          choosing = false
          seen = Date.now()
        }
      } else if (op === 'leave') {
        lastClient = false
        result = true
      } else result = await bench.invoke(op, a)
      if (op === 'settings' && initialSelection && bench.generation === 1)
        result.initialSelection = initialSelection
      if (op === 'settings' && initialSite && bench.generation === 1) result.initialSite = initialSite
      reply(res, 200, { result })
    } catch (e) {
      reply(res, 400, { error: errorText(e) })
    }
  })
  srv.on('clientError', (_e, socket) => socket.destroy())
  srv.listen(0, '127.0.0.1')
  await once(srv, 'listening')
  origin = 'http://127.0.0.1:' + srv.address().port
  const bootstrap = origin + '/#' + token.toString()
  const close = () => {
    if (closed) return
    closed = true
    clearInterval(timer)
    bench.dispose()
    srv.close()
    srv.closeAllConnections()
  }
  const timer = setInterval(() => {
    const now = Date.now()
    // Sleep or a large clock adjustment must not consume the reconnect grace.
    if (now < lastTick || now - lastTick > 30000) seen = now
    lastTick = now
    if (options.persistent || choosing || bench.focusBusy || windows > 0) return
    const elapsed = now - seen
    const ttl = lastClient ? 4 * 60000 : bench.busy ? 90000 : 45000
    if (elapsed > ttl) close()
  }, 5000)
  timer.unref()
  if (!options.session) bench.refreshHistory()
  return { bench, srv, origin, bootstrap, close }
}
module.exports = { start }
