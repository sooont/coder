'use strict'
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const { EventEmitter } = require('node:events')
const { check, key } = require('./focus/core.cjs')
const { environment, findEngine } = require('./profile.cjs')

function errorText(error) {
  const s = String(error?.message || 'OpenCode 连接失败')
  if (/unauthorized|authenticat|401|403|api.?key/i.test(s)) return '模型认证失败，请核对 API Key 和服务地址。'
  if (/connection refused|ECONNREFUSED|fetch failed|connect timeout/i.test(s))
    return '模型服务没有响应，请检查服务地址和网络。'
  if (/compaction summary reached the output token limit/i.test(s))
    return '上下文摘要超过了模型的输出上限。原会话仍保留，请带上问题新开讨论，或减少引用。'
  if (/context.*(exceed|length|overflow)|too many tokens/i.test(s))
    return '上下文不足，请缩小引用范围或新建会话。'
  return s
    .replace(/(?:Bearer|token|api[_-]?key|password|authorization)[\s"'=:]+[^\s"',}]+/gi, '[隐藏]')
    .replace(/\bsk-[a-zA-Z0-9_-]{10,}/g, '[隐藏]')
    .slice(0, 420)
}
class Client extends EventEmitter {
  constructor(root, connection) {
    super()
    this.root = root
    this.connection = connection
    this.pending = new Map()
    this.nextId = 1
    this.closed = false
  }
  async open() {
    const exe = findEngine()
    check(exe, '未找到 OpenCode 可执行文件。请检查 CODER_ENGINE。')
    const child = (this.child = spawn(exe, ['acp'], {
      cwd: this.root,
      env: environment(this.connection, this.connection.acpOverlay),
      windowsHide: true,
      stdio: 'pipe',
    }))
    child.on('error', () => this.finish('无法启动 OpenCode'))
    child.stdin.on('error', () => this.finish('OpenCode 通道已关闭'))
    child.stderr.resume()
    child.on('close', () => this.finish('OpenCode 已退出，请检查版本或模型配置。'))
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity })
    lines.on('line', (line) => {
      try {
        this.receive(JSON.parse(line))
      } catch {
        this.finish('无法读取 OpenCode 的 ACP 消息。')
      }
    })
    const info = await this.call('initialize', {
      protocolVersion: 1,
      clientCapabilities: {
        fs: { readTextFile: false, writeTextFile: false },
        terminal: false,
        session: { compaction: {} },
      },
      clientInfo: { name: 'Coder', version: require('../package.json').version },
    })
    check(info.protocolVersion === 1, '当前 OpenCode 与 Coder 的 ACP 版本不兼容')
    this.info = info
    return this
  }
  finish(reason) {
    if (this.closed) return
    this.closed = true
    for (const p of this.pending.values()) {
      clearTimeout(p.timer)
      p.reject(new Error(reason))
    }
    this.pending.clear()
    this.child?.stdin.end()
    const child = this.child
    if (child && child.exitCode === null)
      setTimeout(() => {
        if (child.exitCode === null) child.kill()
      }, 2000).unref()
    this.emit('closed', reason)
  }
  send(data) {
    if (!this.closed && this.child?.stdin.writable)
      this.child.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...data }) + '\n')
  }
  receive(msg) {
    if (this.closed) return
    if (msg.method === 'session/update') {
      const update = msg.params?.update
      if (update && update.sessionUpdate !== 'agent_thought_chunk')
        this.emit('update', msg.params.sessionId, update)
      return
    }
    if (msg.method && msg.id !== undefined) {
      if (msg.method !== 'session/request_permission') {
        this.send({ id: msg.id, error: { code: -32601, message: 'Method unavailable' } })
        return
      }
      const req = msg.params
      let answered = false
      const reply = (allow) => {
        if (answered) return
        answered = true
        const selected = req?.options?.find((x) => x.kind === (allow ? 'allow_once' : 'reject_once'))
        this.send({
          id: msg.id,
          result: {
            outcome: selected
              ? { outcome: 'selected', optionId: selected.optionId }
              : { outcome: 'cancelled' },
          },
        })
      }
      if (!this.emit('permission', req, reply)) reply(false)
      return
    }
    const p = this.pending.get(msg.id)
    if (!p) return
    clearTimeout(p.timer)
    this.pending.delete(msg.id)
    if (msg.error) p.reject(new Error(errorText(msg.error)))
    else p.resolve(msg.result)
  }
  call(method, params, timeout = 40000) {
    check(!this.closed, 'OpenCode 已断开')
    const id = this.nextId++
    return new Promise((resolve, reject) => {
      const timer = timeout
        ? setTimeout(() => {
            this.pending.delete(id)
            reject(new Error('OpenCode 响应超时，请重试。'))
            this.finish('连接超时')
          }, timeout)
        : null
      this.pending.set(id, { resolve, reject, timer })
      this.send({ id, method, params })
    })
  }
  async sessions() {
    const sessions = []
    let cursor
    const path = require('node:path')
    for (let p = 0; p < 8; p++) {
      const data = await this.call('session/list', { cwd: this.root, ...(cursor ? { cursor } : {}) })
      for (const row of data.sessions || []) {
        if (!row.cwd || key(path.resolve(row.cwd)) !== key(this.root)) continue
        sessions.push({
          id: row.sessionId,
          title: String(row.title || '未命名会话').slice(0, 140),
          updated: row.updatedAt,
        })
      }
      if (!data.nextCursor || data.nextCursor === cursor || sessions.length >= 200) break
      cursor = data.nextCursor
    }
    return sessions
  }
  async session(id) {
    const options = { cwd: this.root, mcpServers: [] }
    const result = id
      ? await this.call('session/load', { ...options, sessionId: id }, 90000)
      : await this.call('session/new', options)
    const optionsById = Object.fromEntries((result.configOptions || []).map((x) => [x.id, x]))
    return {
      id: id || result.sessionId,
      mode: optionsById.mode?.currentValue || 'discuss',
      effort: optionsById.effort?.currentValue,
      efforts: optionsById.effort?.options?.map((t) => t.value) || [],
    }
  }
  async configure(session, mode, effort) {
    check(['discuss', 'build'].includes(mode), '请选择 Discuss 或 Build')
    if (mode !== session.mode) {
      await this.call('session/set_mode', { sessionId: session.id, modeId: mode })
      session.mode = mode
    }
    if (effort && session.efforts.includes(effort) && session.effort !== effort) {
      await this.call('session/set_config_option', {
        sessionId: session.id,
        configId: 'effort',
        value: effort,
      })
      session.effort = effort
    }
  }
  prompt(sessionId, text) {
    return this.call('session/prompt', { sessionId, prompt: [{ type: 'text', text }] }, 0)
  }
  cancel(sessionId) {
    this.send({ method: 'session/cancel', params: { sessionId } })
  }
}
module.exports = { Client, errorText }
