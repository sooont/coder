'use strict'
const { randomUUID } = require('node:crypto')
const path = require('node:path')
const { EventEmitter } = require('node:events')
const { Client, errorText } = require('./acp.cjs')
const { ReplyStream, missingReply } = require('./replies.cjs')
const profile = require('./profile.cjs')
const ws = require('./workspace.cjs')
const remotes = require('./remote.cjs')
const browse = require('./browse.cjs')
const author = require('./author.cjs')
const focus = require('./focus-api.cjs')
const { check, normal } = require('./focus/core.cjs')
const changeLimit = 256
const cap = (s, n = 3000) => (typeof s === 'string' && s.length > n ? s.slice(0, n) + '\n…' : s)

function eventTool(root, update) {
  const data = update.rawInput || {}
  const result = { type: 'tool', id: update.toolCallId, status: update.status || 'pending' }
  if (update.name) result.name = update.name
  if (update.kind) result.kind = update.kind
  const loc = data.path || data.filePath || data.file_path || update.locations?.[0]?.path
  if (loc) {
    const rel = ws.relative(root, loc)
    if (rel) result.rel = rel
  }
  const line = data.offset || update.locations?.[0]?.line
  if (Number.isSafeInteger(line) && line > 0) result.line = line
  if (data.command || data.pattern || data.query)
    result.input = cap(data.command || data.pattern || data.query, 20000)
  if (update.title) result.title = cap(update.title, 400)
  if (update.content) {
    const output = update.content
      .filter((x) => x.type === 'content' && x.content?.type === 'text')
      .map((x) => x.content.text)
      .join('\n')
    if (output) result.output = cap(output, 12000)
  }
  const meta = update.rawOutput?.metadata
  if (Number.isInteger(meta?.exit)) result.exit = meta.exit
  return result
}
async function expand(root, connection, message, mode, effort, refs) {
  const text = message.trim()
  check(text.length && text.length <= 26000, '请填写问题，一次最多 26000 字。')
  const match = text.match(/^\/(focus|hotpath|compare|measure|recheck)(?:\s+([\s\S]*))?$/)
  let prompt = text
  if (match) {
    mode = 'discuss'
    const [, name, args = ''] = match
    if (name === 'focus') {
      const row = args.match(/^(\d+)(?:\s+([\s\S]+))?$/)
      check(!args || row, '请使用 /focus 编号 问题')
      prompt = await focus.focusPrompt(root, Number(row?.[1] || 1), row?.[2])
      if (connection.focusModel?.endsWith('#check')) effort = 'check'
    } else {
      const command = connection.config.commands?.[name]
      const template = command?.template || profile.defaultCommands[name][1]
      prompt = template.replaceAll('$ARGUMENTS', () => args)
      if (command?.model?.endsWith('#check')) effort = 'check'
    }
  }
  return { mode, effort, text: prompt + ws.quote(root, refs) }
}
class Bench extends EventEmitter {
  constructor(root) {
    super()
    this.setMaxListeners(0)
    this.revision = 0
    this.generation = 0
    this.pending = new Map()
    this.approved = new Map()
    this.focusBusy = false
    this.reset(root)
  }
  reset(root, remote = null) {
    this.root = profile.folder(root)
    this.remote = remote
    this.remoteChoices = null
    if (!remote) this.localRoot = this.root
    this.generation++
    this.closeClient()
    this.client = null
    this.starting = null
    this.history = []
    this.journal = new ws.Journal(this.root)
    this.agent = ''
    this.notice = ''
    this.connection = null
    profile.focusEnv()
    try {
      this.connection = profile.connection()
      if (this.remote && this.connection) this.connection.acpOverlay = remotes.readOnlyOverlay()
    } catch {
      this.notice = '当前连接不可用。打开设置以切换模型。'
    }
    this.blank()
  }
  blank() {
    check(!this.busy, '请先停止正在进行的任务。')
    this.advisor?.abort()
    this.authorId = ''
    this.session = null
    this.loadingId = null
    this.items = []
    this.lastRead = null
    this.reply = new ReplyStream()
    this.usage = null
    this.error = ''
    this.mode = 'discuss'
    this.busy = ''
    this.turn = null
    this.changed('reset')
  }
  // One entry per revision, including metadata-only changes. Never retain old
  // message bodies. A reset invalidates cursors even on a same-project reload.
  changed(index, offset) {
    this.revision++
    if (index === 'reset') this.changes = []
    else {
      this.changes.push({ index, offset })
      if (this.changes.length > changeLimit) this.changes.shift()
    }
    this.emit('changed')
  }
  closeClient() {
    clearTimeout(this.cancelTimer)
    this.denyPending()
    this.client?.finish('会话已关闭')
    this.client = null
  }
  dispose() {
    this.advisor?.abort()
    this.generation++
    this.closeClient()
  }
  async connect() {
    if (this.client && !this.client.closed) return this.client
    if (this.starting) return this.starting
    check(this.connection, '请先在设置里接入模型。')
    const gen = this.generation
    const client = new Client(this.root, this.connection)
    client.on('update', (id, u) => {
      if (gen === this.generation && (this.session?.id === id || this.loadingId === id)) this.update(u)
    })
    client.on('permission', (q, reply) => {
      if (
        gen === this.generation &&
        !this.remote &&
        this.session?.id === q?.sessionId &&
        this.mode === 'build' &&
        this.busy === 'working'
      ) {
        try {
          const review = ws.review(this.root, q.toolCall)
          const id = randomUUID()
          const timer = setTimeout(
            () => {
              if (this.pending.has(id)) this.answer(id, false)
            },
            12 * 60 * 1000
          )
          timer.unref()
          this.pending.set(id, { ...review, reply, id, timer, toolId: q.toolCall.toolCallId })
          this.changed()
          return
        } catch (e) {
          this.add('note', '已拒绝请求。' + errorText(e))
        }
      }
      reply(false)
    })
    client.on('closed', (reason) => {
      if (gen !== this.generation || this.client !== client) return
      this.denyPending()
      this.client = null
      if (this.session) this.session.reconnect = true
      this.agent = ''
      this.notice = reason
      this.changed()
    })
    this.starting = (async () => {
      try {
        await client.open()
        if (gen !== this.generation) {
          client.finish()
          throw new Error('已切换项目')
        }
        this.client = client
        this.agent = client.info.agentInfo?.version || 'ACP'
        this.notice = ''
        this.changed()
        return client
      } catch (e) {
        client.finish()
        throw e
      } finally {
        if (gen === this.generation) this.starting = null
      }
    })()
    return this.starting
  }
  async refreshHistory() {
    if (!this.connection || !profile.findEngine()) return []
    const gen = this.generation
    try {
      const list = await (await this.connect()).sessions()
      if (gen === this.generation) {
        this.history = list
        this.changed('history')
      }
      return list
    } catch (e) {
      if (gen === this.generation) {
        this.notice = errorText(e)
        this.changed()
      }
      return []
    }
  }
  async load(id) {
    check(!this.busy, '当前任务仍在进行。')
    check(
      this.history.some((h) => h.id === id),
      '当前项目没有这个会话。'
    )
    this.blank()
    this.busy = 'loading'
    this.loadingId = id
    this.changed()
    try {
      this.session = await (await this.connect()).session(id)
      this.finishReply()
      if (this.reply.checkpoint) this.error = this.reply.failed || missingReply(this.items, 0, true)
      this.mode = 'discuss'
    } catch (e) {
      this.session = null
      this.error = errorText(e)
      throw e
    } finally {
      this.loadingId = null
      this.busy = ''
      this.changed()
    }
  }
  add(type, text, id = randomUUID(), more = {}) {
    this.items.push({ type, text, id, ...more })
    this.changed(this.items.length - 1)
  }
  finishReply() {
    const id = this.reply.id
    const tail = this.reply.end()
    if (tail) this.add('assistant', tail, id || randomUUID())
  }
  update(u) {
    let index, offset
    switch (u.sessionUpdate) {
      case 'agent_message_chunk':
      case 'user_message_chunk': {
        if (u.content?.type !== 'text' || !u.content.text) return
        const type = u.sessionUpdate === 'agent_message_chunk' ? 'assistant' : 'user'
        if (type === 'user' && !this.loadingId) return
        let text = u.content.text
        if (type === 'assistant') {
          if (u.messageId && this.reply.id && this.reply.id !== u.messageId) this.finishReply()
          text = this.reply.feed(u.messageId, text)
          if (!text) return
          this.reply.failed = ''
        } else {
          this.finishReply()
          this.reply.reset()
        }
        const last = this.items.at(-1)
        if (last?.type === type && (!u.messageId || u.messageId === last.id)) {
          offset = last.text.length
          last.text += text
        } else this.items.push({ type, text, id: u.messageId || randomUUID() })
        index = this.items.length - 1
        break
      }
      case 'tool_call':
      case 'tool_call_update': {
        if (u.sessionUpdate === 'tool_call' && this.reply.mode !== 'skip') this.finishReply()
        const change = eventTool(this.root, u)
        index = this.items.findLastIndex((item) => item.type === 'tool' && item.id === change.id)
        if (index >= 0) Object.assign(this.items[index], change)
        else index = this.items.push(change) - 1
        const item = this.items[index]
        if (
          !this.remote &&
          !this.loadingId &&
          item.rel &&
          item.status === 'completed' &&
          (item.name === 'read' || item.kind === 'read')
        )
          this.lastRead = { id: item.id, rel: item.rel, line: item.line }
        if (['completed', 'failed'].includes(u.status)) {
          const files = this.approved.get(change.id)
          this.approved.delete(change.id)
          if (u.status === 'completed' && files)
            for (const f of files) {
              try {
                const actual = ws.fileInfo(this.root, f.rel)
                if (normal(actual.text) === normal(f.after)) this.journal.record(f.rel, f.before, actual.text)
              } catch {}
            }
        }
        break
      }
      case 'compaction_update':
        this.reply.checkpoint = true
        if (u.status === 'failed')
          this.reply.failed = /compaction summary reached the output token limit/i.test(u.error || '')
            ? errorText({ message: u.error })
            : '整理上下文失败。原会话仍保留，请缩小引用范围或带上问题重新讨论。'
        return
      case 'usage_update':
        this.usage = { used: u.used, size: u.size }
        break
      case 'plan':
        index = this.items.push({ type: 'plan', id: randomUUID(), entries: u.entries }) - 1
        break
      default:
        return
    }
    this.changed(index, offset)
  }
  answer(id, allowed) {
    const entry = this.pending.get(id)
    check(entry, '该请求已过期或已处理。')
    this.pending.delete(id)
    clearTimeout(entry.timer)
    let ok = false
    try {
      if (allowed === true) {
        check(this.busy === 'working' && this.mode === 'build', '当前已停止或处于只读模式。')
        check(ws.unchanged(this.root, entry.files), '文件已被修改，拒绝执行过期的改动。')
        ok = true
        if (entry.files.length) this.approved.set(entry.toolId, entry.files)
      }
    } finally {
      const index = this.items.findLastIndex((x) => x.type === 'tool' && x.id === entry.toolId)
      if (index >= 0) {
        const item = this.items[index]
        item.approval = ok ? 'allowed' : 'rejected'
        if (entry.display.files) item.patches = entry.display.files
      }
      entry.reply(ok)
      this.changed(index >= 0 ? index : undefined)
    }
  }
  denyPending() {
    for (const p of this.pending.values()) {
      clearTimeout(p.timer)
      p.reply(false)
    }
    this.pending.clear()
    this.approved.clear()
  }
  stop() {
    if (!this.turn) return
    this.turn.cancelled = true
    this.denyPending()
    const promptActive = this.busy === 'working'
    this.busy = 'stopping'
    if (promptActive && this.session && this.client) {
      this.client.cancel(this.session.id)
      const turn = this.turn
      this.cancelTimer = setTimeout(() => {
        if (this.turn === turn) this.client?.finish('已停止任务。')
      }, 6000)
    }
    this.changed()
  }
  send(args) {
    check(!this.busy, '请等待上一轮结束，或先停止它。')
    check(typeof args.text === 'string' && args.text.trim(), '请先输入问题。')
    check(['discuss', 'build'].includes(args.mode), '会话模式不正确。')
    check(!this.remote || args.mode === 'discuss', '远程目录只允许只读讨论。')
    check(this.connection && profile.findEngine(), '请先配置 OpenCode 和模型。')
    if (args.overview !== undefined) {
      check(this.remote && !args.refs?.length, '请核对当前项目的目录附件。')
      this.remote.context(args.overview)
    }
    check(
      !this.remote || !/^\/(focus|hotpath|measure|compare|recheck)\b/.test(args.text.trim()),
      '远程浏览仅支持引用源码讨论。'
    )
    check(
      this.remote || !Array.isArray(args.refs) || !args.refs.some((r) => r?.origin),
      '远程引用已失效，请重新选择。'
    )
    this.lastRead = null
    this.turn = { cancelled: false }
    this.reply.reset()
    this.busy = 'connecting'
    this.error = ''
    this.add('user', args.text.trim(), undefined, { refs: args.refs })
    this.running = this.run(this.turn, args)
  }
  async run(turn, args) {
    const gen = this.generation
    const root = this.root
    const alive = () => gen === this.generation && !turn.cancelled
    let started = false
    try {
      check(args.text.length <= 26000, '一次最多 26000 字。')
      const task = this.remote
        ? {
            mode: 'discuss',
            effort: args.effort,
            text:
              args.text.trim() + this.remote.context(args.overview) + (await this.remote.quote(args.refs)),
          }
        : await expand(root, this.connection, args.text, args.mode, args.effort, args.refs)
      if (!alive()) return
      this.mode = task.mode
      const sent = this.items.at(-1)
      if (sent?.type === 'user' && task.text !== sent.text) {
        sent.expanded = task.text
        this.changed(this.items.length - 1)
      } else this.changed()
      await profile.ensureOnline(this.connection)
      if (!alive()) return
      const client = await this.connect()
      if (!alive()) return
      if (!this.session) this.session = await client.session()
      else if (this.session.reconnect) this.session = await client.session(this.session.id)
      if (!alive()) return
      await client.configure(this.session, task.mode, task.effort)
      if (!alive()) return
      this.busy = 'working'
      this.changed()
      const count = this.items.length
      started = true
      const result = await client.prompt(this.session.id, task.text)
      if (!alive()) return
      this.finishReply()
      if (result.stopReason === 'max_tokens') this.add('note', '已到输出上限，可以继续追问。')
      else if (result.stopReason !== 'end_turn') this.add('note', '任务已停止 · ' + result.stopReason)
      else if (task.mode === 'discuss' || this.items.length === count || this.reply.checkpoint)
        this.error = this.reply.failed || missingReply(this.items, count, this.reply.checkpoint)
    } catch (e) {
      if (alive()) this.error = errorText(e)
    } finally {
      if (gen === this.generation) {
        clearTimeout(this.cancelTimer)
        this.denyPending()
        if (turn.cancelled) this.add('note', '已停止。已完成的文件改动仍保留。')
        this.busy = ''
        this.turn = null
        this.changed()
        if (started) this.refreshHistory()
      }
    }
  }
  state() {
    const head = this.pending.values().next().value
    return {
      revision: this.revision,
      generation: this.generation,
      root: this.root,
      name: this.remote?.info.name || path.basename(this.root) || this.root,
      ...(this.remote
        ? {
            remote: {
              ...this.remote.info,
              local: this.localRoot,
              includeOutline: this.remote.info.outline && this.connection?.kind === 'existing',
            },
          }
        : {}),
      ...(this.lastRead ? { lastRead: this.lastRead } : {}),
      id: this.session?.id || this.loadingId,
      mode: this.mode,
      usage: this.usage,
      efforts: this.session?.efforts || [],
      items: this.items,
      history: this.history,
      error: this.error,
      notice: this.notice,
      busy: this.busy,
      agent: this.agent,
      journal: this.journal.summary(),
      approval: head ? { ...head.display, id: head.id, count: this.pending.size } : null,
    }
  }
  snapshot(from, options = {}) {
    const state = this.state()
    const count = this.revision - from
    if (
      options.delta !== true ||
      options.generation !== this.generation ||
      !Number.isSafeInteger(from) ||
      count <= 0 ||
      count > this.changes.length
    )
      return state
    // Entries are append-only until blank(). An edit anywhere in the list
    // replaces that item. For pure text appends keep just the first offset.
    const touched = new Map()
    let history = false
    for (let i = this.changes.length - count; i < this.changes.length; i++) {
      const { index, offset } = this.changes[i]
      if (index === 'history') history = true
      else if (index !== undefined && (offset === undefined || !touched.has(index)))
        touched.set(index, offset)
    }
    const changes = []
    for (const [index, offset] of touched) {
      const item = this.items[index]
      changes.push(
        offset === undefined
          ? { index, item }
          : {
              index,
              id: item.id,
              offset,
              append: item.text.slice(offset),
            }
      )
    }
    const { items, history: list, ...meta } = state
    return { ...meta, from, length: items.length, changes, ...(history ? { history: list } : {}) }
  }
  async poll(revision, req, options = {}) {
    if (options.delta === true && options.generation !== this.generation) return this.state()
    if (revision === this.revision)
      await new Promise((resolve) => {
        const finish = () => {
          clearTimeout(timer)
          this.off('changed', finish)
          req?.off('close', finish)
          resolve()
        }
        const timer = setTimeout(finish, 20000)
        this.once('changed', finish)
        req?.once('close', finish)
      })
    if (revision === this.revision) return { revision }
    return this.snapshot(revision, options)
  }
  async invoke(op, a = {}, signal) {
    const root = this.root
    if (!['state', 'settings', 'poll'].includes(op))
      check(a.generation === this.generation, '项目已切换，请刷新。')
    if (
      this.remote &&
      (['apply', 'propose', 'scan', 'changes', 'permission', 'authorSave'].includes(op) ||
        (!this.remote.info.drafts && ['advise', 'authorPreview'].includes(op)))
    )
      throw new Error('远程目录只读，不支持此操作。')
    switch (op) {
      case 'state':
        return this.state()
      case 'settings': {
        const sites = remotes.list()
        return { ...profile.publicSettings(), remote: sites.find((x) => !x.choose) || null, remotes: sites }
      }
      case 'poll':
        return this.poll(a.revision, null, a)
      case 'new':
        this.blank()
        return this.state()
      case 'load':
        await this.load(a.id)
        return this.state()
      case 'history':
        return this.refreshHistory()
      case 'send':
        this.send(a)
        return this.state()
      case 'stop':
        this.stop()
        return this.state()
      case 'permission':
        this.answer(a.id, a.allowed)
        return this.state()
      case 'tree':
        return this.remote ? this.remote.tree(a.rel) : ws.tree(root, a.rel)
      case 'find':
        return this.remote ? this.remote.find(a.query) : ws.find(root, a.query)
      case 'file':
        return this.remote ? this.remote.file(a.rel) : ws.fileInfo(root, a.rel)
      case 'locate':
        return browse.locate(root, a, this.remote)
      case 'repo':
        return this.remote ? null : ws.repo(root)
      case 'changes':
        return ws.changes(root, a.rel)
      case 'advise': {
        check(!this.busy, '请等待当前讨论结束。')
        this.advisor?.abort()
        const ctrl = (this.advisor = new AbortController())
        try {
          // History and the isolated reviewer share an OpenCode data directory.
          // Let the first process finish initialization before starting the second.
          if (this.starting) await this.starting
          check(
            !signal?.aborted && !ctrl.signal.aborted && a.generation === this.generation,
            '本次建议已取消。'
          )
          return await author.advise(
            root,
            this.connection,
            a,
            signal ? AbortSignal.any([signal, ctrl.signal]) : ctrl.signal,
            this.remote
          )
        } finally {
          if (this.advisor === ctrl) this.advisor = null
        }
      }
      case 'authorPreview': {
        check(!this.busy && !this.advisor, '请先结束讨论或停止建议。')
        if (this.remote) {
          const { file, selection } = await author.remoteSection(this.remote, a.ref)
          check(a.generation === this.generation, '远程项目已切换。')
          const next = selection.replace(a.draft)
          return { diff: ws.patch(file.rel, file.text, next.text), readOnly: true }
        }
        const proposal = this.journal.propose(author.section(root, a.ref).replace(a.draft))
        this.authorId = proposal.id
        return proposal
      }
      case 'authorSave': {
        check(!this.busy && !this.advisor && this.authorId && a.id === this.authorId, '请重新预览选区差异。')
        this.authorId = ''
        const rel = this.journal.apply(a.id)
        this.add('note', '已手动保存选区 · ' + rel)
        return { rel }
      }
      case 'propose':
        check(!this.busy && a.mode === 'build', '请在空闲的 Build 模式下修改。')
        return this.journal.propose(a)
      case 'apply': {
        check(!this.busy && a.mode === 'build', '请先进入 Build。')
        const rel = this.journal.apply(a.id)
        this.add('note', '已确认修改 ' + rel)
        return { rel }
      }
      case 'remoteFolders': {
        check(!this.busy && !this.focusBusy, '请等待当前任务结束。')
        this.remoteChoices = null
        const folders = await remotes.Remote.folders(a.id)
        check(a.generation === this.generation, '项目已切换，请重试。')
        this.remoteChoices = { id: a.id, folders }
        return folders
      }
      case 'remote': {
        check(!this.busy && !this.focusBusy, '请等待当前任务结束。')
        if (a.folder !== undefined)
          check(
            this.remoteChoices?.id === a.id && this.remoteChoices.folders.includes(a.folder),
            '请选择刚列出的远程项目。'
          )
        const remote = new remotes.Remote(a.id, a.folder)
        const tree = await remote.tree()
        check(!this.busy && !this.focusBusy && a.generation === this.generation, '项目状态已变化，请重试。')
        this.reset(remote.sessionFolder(), remote)
        this.refreshHistory()
        return { ...this.state(), initialTree: tree }
      }
      case 'project':
      case 'saveSettings': {
        check(!this.busy && !this.focusBusy, '请等待当前任务结束。')
        const next = op === 'project' ? profile.folder(a.root) : root
        if (op === 'saveSettings') profile.saveConnection(a)
        const remote = op === 'saveSettings' ? this.remote : null
        if (!remote) profile.remember(next)
        this.reset(next, remote)
        this.refreshHistory()
        return this.state()
      }
      case 'preview':
        return this.remote ? null : focus.preview(root)
      case 'focus':
        return this.remote ? null : focus.load(root)
      case 'scan':
        check(!this.focusBusy && !this.busy, '当前已有任务运行。')
        this.focusBusy = true
        try {
          return await focus.scan(root, a)
        } finally {
          this.focusBusy = false
        }
      default:
        throw new Error('未知操作')
    }
  }
}
module.exports = { Bench, expand, eventTool }
