'use strict'
;(() => {
  const { icon, esc, md, diff, syntax, basename, number, pct } = UI
  const $ = (id) => document.getElementById(id)
  const $$ = (s, p = document) => [...p.querySelectorAll(s)]
  let session,
    settings,
    project = null,
    hot = null,
    tab = 'files',
    sessionId = '',
    generation = 0
  let mode = 'discuss',
    refs = [],
    overview = null,
    shareOverview = false,
    source = null,
    authoring = null,
    editing = false,
    proposal = null,
    budget = 0,
    scanBusy = false
  let errorFocus = '',
    focusLoading = false,
    focusSeq = 0,
    treeSeq = 0,
    searchIndex = 0,
    lastMenu = -1
  let holdIntro = '',
    lastUsage = '',
    toastTimer,
    queryTimer,
    connection,
    isSending = false
  let activeFile = null,
    navigation = 0,
    holdReads = false,
    manualPanel = false,
    selectingProject = false,
    fileTimer,
    progressSeq = 0,
    localReturn = null
  const root = $('workbench'),
    dialog = $('dialog')
  const fragment = location.hash.slice(1).split('!')
  const token = fragment[0] || sessionStorage.getItem('coder-window') || ''
  if (fragment[0]) {
    sessionStorage.setItem('coder-window', token)
    history.replaceState(null, '', location.pathname)
  }
  const attr = (key, text) => ' data-' + key + '="' + esc(text) + '"'
  const logo = '<img src="/coder.svg" width="20" height="20" alt="">'
  const badge = (id, text) => '<span class="badge ' + id + '">' + esc(text) + '</span>'
  const pathLabel = (rel, line) =>
    esc(basename(rel)) + (line ? ' <span class="loc">:' + Number(line) + '</span>' : '')
  const refLabel = ({ rel, start, end }) => basename(rel) + ':' + start + (end === start ? '' : '–' + end)
  const join = (arr, render) => arr.map(render).join('')
  const hint = (message, k = 'info') =>
    '<p class="hint">' + icon(k, 15) + '<span>' + esc(message) + '</span></p>'
  const smallScreen = () => innerWidth <= 1080
  const action = (act, text, k = '', cls = 'btn', attributes = '') =>
    '<button type="button" class="' +
    cls +
    '" data-act="' +
    act +
    '"' +
    attributes +
    '>' +
    (k ? icon(k, 15) : '') +
    esc(text) +
    '</button>'
  function note(message) {
    $('toast').textContent = message
    $('toast').hidden = false
    clearTimeout(toastTimer)
    toastTimer = setTimeout(() => {
      $('toast').hidden = true
    }, 3600)
  }
  function fault(e) {
    const target = $('modalError')
    if (dialog.open && target) {
      target.hidden = false
      target.textContent = e.message
    } else note(e.message)
  }
  async function rpc(name, args = {}) {
    const label =
      name === 'remote'
        ? '连接远程项目'
        : session?.remote &&
          {
            tree: '加载目录',
            find: '查找文件',
            locate: '定位文件',
            file: '读取文件',
          }[name]
    if (!label) return request(name, args)
    const seq = ++progressSeq
    const timer = setTimeout(() => {
      if (seq !== progressSeq) return
      $('file-progress').textContent = label + '…'
      $('file-activity').hidden = false
    }, 240)
    try {
      return await request(name, args)
    } finally {
      clearTimeout(timer)
      if (seq === progressSeq) $('file-activity').hidden = true
    }
  }
  async function request(name, args, signal) {
    const res = await fetch('/api/' + name, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-coder-session': token },
      body: JSON.stringify({ generation, ...args }),
      signal,
    })
    if (name === 'window' && res.ok) return res.text()
    const data = await res.json()
    if (!res.ok) throw new Error(data.error || '操作失败。')
    return data.result
  }
  async function trackWindow(signal) {
    while (!signal.aborted) {
      try {
        await request('window', {}, signal)
      } catch {
        // The state poll owns the reconnect notice. Never replay user actions.
      }
      if (!signal.aborted) await new Promise((resolve) => setTimeout(resolve, 2500))
    }
  }
  function connectWindow() {
    if (!session || (connection && !connection.signal.aborted)) return
    connection = new AbortController()
    trackWindow(connection.signal)
    poll(connection.signal)
  }
  async function poll(signal) {
    let missed = 0
    while (!signal.aborted) {
      try {
        const next = await request('poll', { revision: session.revision, delta: true }, signal)
        if (signal.aborted) return
        if (next.root && update(next) === false) update(await rpc('state'))
        if (missed > 3) showNotice()
        missed = 0
        await new Promise((resolve) => setTimeout(resolve, next.busy ? 65 : 180))
      } catch {
        if (signal.aborted) return
        if (++missed > 3) {
          $('notice').textContent =
            '与本机 Coder 断开，正在重连。若未恢复，请先复制草稿，再双击桌面 Coder 或运行 ' +
            (session.remote ? 'coder gui --remote --last' : 'coder gui --last') +
            '。'
          $('notice').hidden = false
        }
        await new Promise((resolve) => setTimeout(resolve, 1800))
      }
    }
  }
  function welcome() {
    const top = hot?.budgets[0]?.selected[0]
    const hash = [mode, top?.symbol, project?.total, settings?.ready, session.root, !!errorFocus].join(':')
    if (holdIntro === hash) return
    holdIntro = hash
    const cards = session.remote
      ? [
          ['folder', '浏览远程文件', '在右侧展开目录，点文件名预览', 'BROWSE'],
          ['at', '选择代码讨论', '先选择行号，引用后再发送', '@'],
        ]
      : settings?.ready
        ? [
            top
              ? [
                  'activity',
                  '拆解 ' + top.symbol,
                  hot.observed ? '从采样证据里找一个需要判断的取舍' : '静态候选，先讨论如何验证',
                  '/focus ' + top.number + ' 这段代码最值得人工判断的是什么？',
                ]
              : [
                  'layers',
                  '理解项目结构',
                  '找到入口、主要模块和关键调用链',
                  '先查阅这个仓库。用具体文件和行号解释项目入口、模块边界和核心调用链。',
                ],
            ['code', '追踪执行路径', '逐步核对实现细节和性能开销', '/hotpath '],
            project?.total
              ? ['git', '检查工作区改动', project.total + ' 个文件有变化，讨论潜在回归', 'REVIEW']
              : ['target', '设计一次对照实验', '明确正确性边界、基线和测量方法', '/measure '],
          ]
        : [
            ['settings', '接入你的模型', '填写 OpenAI 兼容的 API 地址和模型名', 'SETUP'],
            ['activity', '先分析本地代码', '无需模型即可生成候选清单', 'SCAN'],
          ]
    $('intro').innerHTML =
      '<div class="welcome">' +
      '<div class="hero-mark"><img src="/coder.svg" width="44" height="44" alt=""></div>' +
      '<h1>' +
      (session.remote
        ? esc(session.remote.name) + ' · ' + esc(session.remote.folder)
        : settings?.ready
          ? '想从哪里开始？'
          : '打开你的代码工作台') +
      '</h1>' +
      '<p class="subtitle">' +
      (session.remote
        ? session.remote.drafts
          ? '选中代码后点「我来写」，在本机起草。远程文件保持只读。'
          : '远程只读。提到文件名即可定位，选中并引用代码后再发给模型。'
        : mode === 'build'
          ? '修改文件和执行命令前，我会请你确认。'
          : '一起读代码、看证据，讨论值得动手的地方。') +
      '</p>' +
      '<div class="starters">' +
      join(
        cards,
        ([k, t, d, p]) =>
          '<button data-act="starter"' +
          attr('prompt', p) +
          '><span class="starter-icon ' +
          k +
          '">' +
          icon(k, 18) +
          '</span><span class="stack"><strong>' +
          esc(t) +
          '</strong><small>' +
          esc(d) +
          '</small></span>' +
          icon('arrow', 16) +
          '</button>'
      ) +
      '</div></div>'
  }
  function sidebar() {
    const q = $('query').value.trim().toLowerCase()
    const list = session.history.filter((r) => r.title.toLowerCase().includes(q))
    const age = (stamp) => {
      if (!stamp) return ''
      const date = new Date(stamp),
        today = new Date()
      const ago = Math.floor((+today - +date) / 60000)
      if (ago < 1) return '刚刚'
      if (ago < 60) return ago + ' 分钟'
      if (date.toDateString() === today.toDateString())
        return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
      return date.getMonth() + 1 + '/' + date.getDate()
    }
    const html = join(
      list,
      (row) =>
        '<button data-act="load"' +
        attr('id', row.id) +
        ' class="history-row ' +
        (row.id === session.id ? 'current' : '') +
        '" title="' +
        esc(row.title) +
        '">' +
        icon('chat', 14) +
        '<span>' +
        esc(row.title) +
        '</span><time>' +
        age(row.updated) +
        '</time></button>'
    )
    const empty = q ? '没有匹配的会话' : '会话会保存在本机'
    const found = html || '<div class="muted blank">' + empty + '</div>'
    if ($('history').innerHTML !== found) $('history').innerHTML = found
    $('session-title').textContent =
      session.history.find((h) => h.id === session.id)?.title ||
      session.items.find((i) => i.type === 'user')?.text?.slice(0, 55) ||
      '新会话'
    $('model-label').textContent = settings.label
    $('service').innerHTML =
      '<span class="dot ' +
      (session.agent ? 'live' : '') +
      '"></span>' +
      (session.agent ? 'OpenCode ' + esc(session.agent) : settings.ready ? '正在连接引擎' : '需要设置')
    $('project-name').textContent = $('crumb').textContent = session.name
    $('project').title = session.remote
      ? session.remote.name + ' · ' + session.remote.folder + ' · 只读'
      : session.root
    document.title = session.name + ' · Coder'
  }
  function tool(i) {
    const type = i.name || i.kind || 'tool'
    const name =
      {
        read: '读取',
        edit: '修改',
        write: '写入',
        shell: '执行',
        execute: '执行',
        grep: '检索',
        glob: '查找',
      }[type] || type
    const status =
      i.approval === 'rejected'
        ? '已拒绝'
        : i.status === 'completed'
          ? '完成'
          : i.status === 'failed'
            ? '失败'
            : i.status === 'pending'
              ? '等待'
              : '进行中'
    const label = i.input || i.rel || i.title || type
    const content =
      (i.input ? '<pre>' + esc(i.input) + '</pre>' : '') +
      (i.patches?.map((f) => diff(f.diff)).join('') || '') +
      (i.output ? '<pre>' + esc(i.output) + '</pre>' : '') +
      (i.rel ? action('source', '查看 ' + basename(i.rel), 'file', 'text-btn', attr('rel', i.rel)) : '')
    return (
      '<details class="tool"><summary>' +
      icon('right', 14) +
      icon(i.kind === 'execute' ? 'terminal' : i.kind === 'edit' ? 'edit' : 'file', 15) +
      '<span class="tool-kind">' +
      esc(name) +
      '</span><code>' +
      esc(label) +
      '</code><span class="end ' +
      (i.status === 'failed' ? 'red' : '') +
      '">' +
      esc(status) +
      (Number.isInteger(i.exit) ? ' · ' + i.exit : '') +
      '</span></summary><div>' +
      content +
      '</div></details>'
    )
  }
  function drawItem(item) {
    if (item.type === 'tool') return tool(item)
    if (item.type === 'note')
      return '<div class="message-note">' + icon('info', 15) + '<span>' + esc(item.text) + '</span></div>'
    if (item.type === 'plan')
      return join(
        item.entries || [],
        (e) =>
          '<div class="message-note">' +
          icon(e.status === 'completed' ? 'check' : 'clock') +
          esc(e.content) +
          '</div>'
      )
    const user = item.type === 'user'
    const links = join(item.refs || [], (r) =>
      action('source', refLabel(r), 'file', 'chip', attr('rel', r.rel) + attr('line', r.start))
    )
    const context = item.expanded
      ? '<details class="attached"><summary>查看附带的源码与证据</summary><pre>' +
        esc(item.expanded) +
        '</pre></details>'
      : ''
    return (
      '<article class="' +
      (user ? 'human' : 'bot') +
      '"><header>' +
      (user ? '<span class="user-icon">你</span>' : logo + '<strong>Coder</strong>') +
      action('copy-turn', '', 'copy', 'icon end', attr('id', item.id) + ' title="复制消息"') +
      '</header><div class="prose">' +
      (user ? '<span class="usertext">' + esc(item.text) + '</span>' : md(item.text)) +
      '</div>' +
      links +
      context +
      '</article>'
    )
  }
  function messages(reset, changes, follow, previous) {
    const list = $('messages'),
      scroller = $('conversation')
    const newItems = session.items
    $('intro').hidden = Boolean(newItems.length || session.busy)
    if (!$('intro').hidden) welcome()
    if (reset) list.replaceChildren()
    const partial = !reset && changes
    for (let pos = 0; pos < (partial ? changes.length : newItems.length); pos++) {
      const idx = partial ? changes[pos].index : pos
      const item = newItems[idx]
      let el = list.children[idx]
      if (!el) {
        el = document.createElement('div')
        list.append(el)
      }
      const cache = partial ? null : JSON.stringify(item)
      if (!partial && el.cache === cache) continue
      if (partial && item.type === 'assistant' && changes[pos].append !== undefined) {
        const body = el.querySelector('.bot .prose')
        if (body) {
          body.innerHTML = md(item.text)
          el.cache = null
          continue
        }
      }
      const wasOpen = el.querySelector('details')?.open
      el.innerHTML = drawItem(item)
      el.cache = cache
      if (wasOpen && el.querySelector('details')) el.querySelector('details').open = true
    }
    while (list.children.length > newItems.length) list.lastElementChild.remove()
    if (!partial || previous.busy !== session.busy || !!previous.approval !== !!session.approval) {
      $('pulse').hidden = !session.busy
      $('pulse').innerHTML =
        '<span class="spin"></span>' +
        ({
          loading: '恢复会话',
          connecting: '准备上下文',
          working: session.approval ? '等待确认' : '正在处理',
          stopping: '正在停止',
        }[session.busy] || '')
    }
    if (!partial || previous.error !== session.error) {
      $('fail').hidden = !session.error
      const canRetry = session.error && session.items.some((i) => i.type === 'user')
      $('fail').innerHTML = session.error
        ? hint(session.error, 'alert') +
          (canRetry
            ? action('retry', '重新编辑问题', 'undo', 'text-btn') +
              action('retry-new', '带问题新聊', 'chat', 'text-btn')
            : '')
        : ''
    }
    if (follow || reset || (newItems.at(-1)?.type === 'user' && session.busy))
      scroller.scrollTop = scroller.scrollHeight
  }
  function approval() {
    const req = session.approval,
      out = $('approval')
    out.hidden = !req
    if (!req) {
      out.innerHTML = ''
      out.request = null
      return
    }
    const signature = req.id + '/' + req.count
    if (out.request === signature) return
    out.request = signature
    const execute = req.kind === 'execute'
    const preview = execute
      ? '<b>' +
        esc(req.description || '终端命令') +
        '</b><code class="cwd">' +
        esc(req.cwd) +
        '</code><pre class="command">' +
        esc(req.command) +
        '</pre>'
      : join(
          req.files,
          (f) => '<strong>' + esc(f.rel) + (f.create ? ' · 新文件' : '') + '</strong>' + diff(f.diff)
        )
    out.innerHTML =
      '<header>' +
      icon('shield', 18) +
      '<strong>' +
      (execute ? '允许运行此命令？' : '允许修改以下文件？') +
      '</strong><span class="end">仅本次' +
      (req.count > 1 ? ' · 还有 ' + (req.count - 1) + ' 项' : '') +
      '</span></header>' +
      '<div class="preview">' +
      preview +
      '</div><footer><span>' +
      (execute ? '命令以你的系统权限运行，请核对全部参数。' : '确认后将直接写入工作区。') +
      '</span>' +
      action('reject', '拒绝', '', 'btn', attr('id', req.id)) +
      action('allow', '允许一次', 'check', 'btn primary', attr('id', req.id)) +
      '</footer>'
    if (dialog.open && !editing) dialog.close()
  }
  function showNotice() {
    const warning = session.notice || settings.warning
    $('notice').hidden = !warning
    $('notice').textContent = warning || ''
  }
  function update(next) {
    if (!next?.root || (session && next.revision < session.revision)) return
    const prev = session
    const delta = next.from !== undefined ? next : null
    if (delta) {
      if (next.revision === prev?.revision) return
      next = mergeDelta(prev, delta)
      if (!next) return false
    }
    const pane = $('conversation')
    const follow = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 115
    const reset = !session || next.generation !== generation || sessionId !== next.id
    if (!session || next.generation !== generation) {
      overview = null
      shareOverview =
        !!next.remote?.includeOutline && sessionStorage.getItem('omit-outline-' + next.remote.id) !== 'yes'
    }
    session = next
    sessionId = next.id
    generation = next.generation
    if (reset) holdIntro = ''
    const full = reset || !delta
    if (full || prev.notice !== next.notice) showNotice()
    if (full || delta.history || prev.agent !== next.agent || !next.id) sidebar()
    if (full || prev.approval || next.approval) approval()
    messages(reset, delta?.changes, follow, prev)
    if (
      full ||
      prev.busy !== next.busy ||
      prev.usage?.used !== next.usage?.used ||
      prev.usage?.size !== next.usage?.size ||
      prev.efforts.join() !== next.efforts.join()
    )
      compose()
    if (next.lastRead && next.lastRead.id !== prev?.lastRead?.id && !holdReads && !dialog.open && !editing) {
      locateFile({ rel: next.lastRead.rel, line: next.lastRead.line }).catch(fault)
    }
    if (prev?.busy && !next.busy) {
      refreshRepo().catch(fault)
      if (tab === 'files' && mode === 'build' && !manualPanel) files().catch(fault)
      if (
        hot &&
        mode === 'build' &&
        next.items.some((i) => i.type === 'tool' && ['edit', 'execute'].includes(i.kind))
      )
        loadFocus().catch(fault)
    }
  }
  function setMode(next) {
    if (session.busy || (session.remote && next === 'build')) return
    mode = next
    compose()
    welcome()
  }
  function compose() {
    const busy = Boolean(session.busy)
    $('write-current').hidden = !!session.remote && !session.remote.drafts
    $('write-current').disabled = busy
    for (const k of ['discuss', 'build']) {
      $(k).setAttribute('aria-pressed', String(k === mode))
      $(k).disabled = busy || (!!session.remote && k === 'build')
    }
    $('mode-note').innerHTML =
      icon(mode === 'build' ? 'shield' : 'lock', 13) +
      (session.remote ? '远程只读' : mode === 'build' ? '逐项确认' : '只读讨论')
    $('prompt').placeholder = session.remote
      ? '想看哪个文件，或者想讨论哪一段？'
      : mode === 'discuss'
        ? '讨论实现、定位瓶颈，或输入 / 查看命令'
        : '描述要修改的代码或要运行的测试'
    $('send').classList.toggle('stop', busy)
    $('send').innerHTML = icon(busy ? 'stop' : 'up', 18)
    $('send').setAttribute('aria-label', ($('send').title = busy ? '停止' : '发送'))
    $('send').disabled =
      session.busy === 'loading' || session.busy === 'stopping' || (!busy && !$('prompt').value.trim())
    const available = session.remote && overview && !refs.length
    $('refs').hidden = !refs.length && !available
    $('refs').innerHTML = available
      ? action(
          'show-outline',
          shareOverview ? '将附项目名和目录 · ' + overview.entries.length + ' 项' : '查看目录摘要',
          'folder',
          'chip'
        ) +
        action(
          'toggle-outline',
          shareOverview ? '不附目录' : '附上目录',
          shareOverview ? 'close' : 'plus',
          'text-btn'
        )
      : join(refs, (r, i) => action('unref', refLabel(r), 'close', 'chip', attr('index', i)))
    const effort =
      settings.kind === 'existing'
        ? session.efforts?.length
          ? session.efforts
          : ['low', 'default', 'check']
        : []
    const sig = effort.join(',')
    if (sig !== lastUsage) {
      lastUsage = sig
      $('effort').innerHTML = join(
        effort,
        (k) =>
          '<option value="' +
          esc(k) +
          '">' +
          esc({ default: '标准', check: '复核', low: '快速', medium: '中等', high: '深入' }[k] || k) +
          '</option>'
      )
    }
    $('effort-label').hidden = !effort.length
    $('effort').disabled = busy
    $('usage').textContent = session.usage?.size
      ? '上下文 ' + number(session.usage.used) + ' / ' + number(session.usage.size)
      : ''
  }
  function enter(text = '', focus = true) {
    clearChoices()
    $('prompt').value = text
    resize()
    if (focus) {
      $('prompt').focus()
      $('prompt').setSelectionRange(text.length, text.length)
    }
  }
  function resize() {
    const el = $('prompt')
    el.style.height = 'auto'
    el.style.height = Math.min(220, Math.max(56, el.scrollHeight)) + 'px'
    compose()
  }
  let carriedText = ''
  function clearChoices() {
    const bar = $('site-choices')
    bar.hidden = true
    bar.replaceChildren()
    bar.onclick = null
  }
  function showCoderSource() {
    clearChoices()
    const bar = $('site-choices')
    const current = session.remote ? session.remote.name + ' · ' + session.remote.folder : session.name
    bar.innerHTML =
      '<div class="source-location"><span>当前项目 · ' +
      esc(current) +
      '</span>' +
      '<strong>本机 Coder 源码</strong><code>' +
      esc(settings.source) +
      '</code></div>' +
      action('coder-source', '打开源码', 'folder', 'chip') +
      action('copy-source', '复制路径', 'copy', 'chip') +
      action('discuss-only', '只讨论原话', 'chat', 'chip') +
      action('clear-choices', '收起', 'close', 'text-btn')
    bar.hidden = false
    $('prompt').focus()
  }
  async function openCoderSource(inline) {
    const path = settings.source
    if (!path) throw new Error('请先在项目选择器打开本机源码目录。')
    const text = inline ? $('prompt').value.trim() : ''
    if (session.remote || session.root !== path) await changeProject({ root: path })
    else if (dialog.open) dialog.close()
    manualNavigation()
    setMode('discuss')
    showTools('files')
    if (inline) {
      carriedText = sourceQuestion(text) === 'location' ? '' : text
      enter(carriedText)
    }
    await locateFile({ rel: 'bin/coder.cjs', line: 1 })
    note('本机 Coder 源码 · 已定位命令行入口 bin/coder.cjs')
  }
  function routeChoices(route, text) {
    const choices = route.choices
    const bar = $('site-choices')
    bar.innerHTML =
      '<span>' +
      (route.unknown ? '还没定位到目标，可继续补充。' : '你想在哪里继续？') +
      '</span>' +
      join(choices, (site) =>
        action(
          'choose-site',
          '打开' + site.name + (site.folder ? ' · ' + site.folder : ''),
          'folder',
          'chip',
          attr('site', site.id)
        )
      ) +
      action('discuss-only', '只讨论原话', 'chat', 'chip') +
      action('clear-choices', '收起', 'close', 'text-btn')
    bar.hidden = false
    bar.onclick = (e) => {
      const site = choices.find((x) => x.id === e.target.closest('button')?.dataset.site)
      if (!site || $('prompt').value.trim() !== text) return
      openSite(site, { text, task: text, path: remotePath(text) }, true).catch(fault)
    }
    $('prompt').focus()
  }
  async function pickFolder(site, route) {
    modal(
      site.name + ' · 选择项目',
      '<div id="folder-list"><p class="hint"><span class="spin"></span> 正在读取项目目录…</p></div>',
      action('dismiss', '取消')
    )
    const list = $('folder-list')
    const current = () => dialog.open && list.isConnected
    try {
      const folders = await rpc('remoteFolders', { id: site.id })
      if (!current()) return
      // Put project names mentioned anywhere in the request first, without
      // hiding the other folders or opening a guessed folder.
      const text = route?.text?.toLowerCase() || ''
      const mentioned = (name) => text.includes(name.toLowerCase())
      folders.sort((a, b) => Number(mentioned(b)) - Number(mentioned(a)))
      list.innerHTML =
        hint('只列出家目录下的可见文件夹。选定后只读浏览该目录。') +
        '<div class="searchbar">' +
        icon('search', 15) +
        '<input id="filter-folders" type="search" aria-label="筛选项目" placeholder="筛选项目"></div>' +
        '<div id="project-choices" class="recent"></div>'
      const filter = $('filter-folders'),
        choices = $('project-choices')
      const display = () => {
        const q = filter.value.trim().toLowerCase()
        choices.innerHTML =
          join(
            folders.filter((f) => f.toLowerCase().includes(q)),
            (folder) => action('choose-folder', folder, 'folder', 'btn', attr('folder', folder))
          ) || hint('没有匹配的项目。')
      }
      filter.oninput = display
      choices.onclick = (e) => {
        const folder = e.target.closest('button')?.dataset.folder
        if (folder && folders.includes(folder)) switchSite(site, route, folder).catch(fault)
      }
      display()
      filter.focus()
    } catch (error) {
      if (!current()) return
      list.innerHTML = hint(error.message, 'alert') + action('retry-folders', '重试', 'refresh')
      list.querySelector('button').onclick = () => pickFolder(site, route).catch(fault)
    }
  }
  async function openSite(site, route, choose = false) {
    const same = site.id === session.remote?.site
    if (site.choose && (choose || !same)) return pickFolder(site, route)
    await switchSite(site, route)
  }
  async function switchSite(site, route, folder) {
    const same = site.id === session.remote?.site && (!folder || session.remote.folder === folder)
    const entries = $$('.file-row[data-rel]').map((row) => row.dataset.rel)
    let visible = entries
    if (!same) {
      const tree = await changeProject({ id: site.id, folder }, 'remote', route?.text)
      visible = tree?.items.map((x) => x.rel) || []
    } else {
      if (dialog.open) dialog.close()
      manualNavigation()
      activeFile = null
      selectTab('files')
    }
    root.classList.remove('hide-tools')
    if (smallScreen()) root.classList.add('mobile-tools')
    if (!route) return
    const { task } = route
    const path = route.path || visible.find((name) => name === task || name + '目录' === task)
    carriedText = task
    enter(task)
    hideMenu()
    if (path) {
      const hit = await locateFile({ text: '打开 ' + path })
      if (!hit) note('已打开项目。没有找到这个文件，你可以在右侧选择。')
      else if (hit.matches) note('右侧有同名文件，请选择。')
    } else if (task) note('已保留你的任务。在右侧选择文件即可继续。')
  }
  async function submit(discussOnly = false) {
    if (isSending || selectingProject) return
    if (session.busy) {
      update(await rpc('stop'))
      return
    }
    const text = $('prompt').value.trim()
    if (!text) return
    isSending = true
    try {
      if (discussOnly) return await sendMessage(text, true)
      const carried = !!carriedText && text === carriedText
      const remote = !carried && remoteRequest(text, settings.remotes)
      const sourceIntent = !carried && settings.source && !refs.length && sourceQuestion(text)
      if (!remote && sourceIntent && (sourceIntent === 'location' || session.root !== settings.source))
        return showCoderSource()
      if (remote?.choices) return routeChoices(remote, text)
      if (remote) {
        await openSite(remote.site, { ...remote, text })
        return
      }
      if (session.remote && /^(?:回到|返回|打开|切换到|切到)本机(?:项目)?[。！!]*$/.test(text)) {
        await returnLocal()
        return
      }
      const ref = refs.at(-1)
      const navigating = !carried && openVerb.test(text)
      const pick = text.match(/^\/focus(?:\s+(\d+))?(?:\s|$)/)
      const candidate =
        pick && hot?.budgets.flatMap((b) => b.selected).find((x) => x.number === Number(pick[1] || 1))
      const line = text.match(/(?:第\s*|(?:^|\s)L)(\d+)(?:\s*行)?/i)?.[1]
      const origin = generation
      const original = session.id
      manualPanel = false
      holdReads = false
      let hit = await locateFile(
        candidate
          ? { rel: candidate.rel, line: Number(line) || candidate.start }
          : { text: carried ? remotePath(text) : text }
      )
      if (ref && !navigating && (hit === null || (hit?.rel === ref.rel && !hit.line)))
        hit = await locateFile({ rel: ref.rel, line: ref.start })
      if (
        origin !== generation ||
        session.id !== original ||
        $('prompt').value.trim() !== text ||
        hit === undefined
      )
        return
      holdReads = !!hit
      if (hit?.matches) {
        note('有多个同名文件，请在右侧选择。问题已保留。')
        return
      }
      const needsQuote =
        session.remote &&
        hit &&
        !refs.some((r) => r.rel === hit.rel && (!hit.line || (r.start <= hit.line && r.end >= hit.line)))
      if (hit && (hit.open || (navigating && ref) || needsQuote)) {
        if (hit.open || (navigating && ref)) enter('')
        hideMenu()
        if (needsQuote && !hit.dir) note('已定位。点文件预览，选择要引用的代码后再发送。')
        return
      }
      if (!hit && navigating) {
        if (remotePath(text)) note('没有在当前项目找到这个文件，原话已保留。')
        routeChoices({ choices: settings.remotes, unknown: true }, text)
        return
      }
      await sendMessage(text)
    } finally {
      isSending = false
    }
  }
  async function sendMessage(text, discussOnly = false) {
    if (!settings.ready) return config()
    if (/^\/(focus|measure|compare|hotpath|recheck)\b/.test(text)) mode = 'discuss'
    const next = await rpc('send', {
      text,
      mode: session.remote || discussOnly ? 'discuss' : mode,
      effort: $('effort').value,
      refs,
      overview: !discussOnly && session.remote && shareOverview && !refs.length ? overview?.id : undefined,
    })
    refs = []
    carriedText = ''
    enter('')
    hideMenu()
    update(next)
  }

  const makeField = (id, label, value = '', placeholder = '', type = 'text') =>
    '<label class="field"><span>' +
    esc(label) +
    '</span><input id="' +
    id +
    '" type="' +
    type +
    '" value="' +
    esc(value) +
    '" placeholder="' +
    esc(placeholder) +
    '" spellcheck="false" autocomplete="off"></label>'
  function modal(title, body, footer = '', cls = '') {
    if (dialog.open && editing) throw new Error('请先预览或取消当前编辑。')
    dialog.className = cls
    $('modal').innerHTML =
      '<header><h2>' +
      esc(title) +
      '</h2>' +
      action('dismiss', '', 'close', 'icon end', ' title="关闭"') +
      '</header>' +
      '<div class="modal-body">' +
      body +
      '</div><div hidden id="modalError" role="alert"></div>' +
      (footer ? '<footer>' + footer + '</footer>' : '')
    if (!dialog.open) dialog.showModal()
  }
  function dismiss() {
    if (authoring?.locked()) return
    if (editing && (authoring ? authoring.dirty() : $('editor').value !== source.original)) {
      if (!confirm('放弃未保存的编辑？')) return
    }
    editing = false
    dialog.close()
    $('prompt').focus()
  }
  function config() {
    const s = settings.custom
    const selected = settings.kind
    const hasExisting = Boolean(settings.existing)
    modal(
      '模型设置',
      (!settings.engine ? hint('未找到 OpenCode。请安装 2.6.7 或设置 CODER_ENGINE。', 'alert') : '') +
        '<div class="connection-choices">' +
        (hasExisting
          ? '<label><input type="radio" name="connection" value="existing" ' +
            (selected === 'existing' ? 'checked' : '') +
            '>' +
            icon('cpu') +
            esc(settings.existing) +
            '</label>'
          : '') +
        '<label><input type="radio" name="connection" value="custom" ' +
        (selected !== 'existing' ? 'checked' : '') +
        '>' +
        icon('settings') +
        '自定义 API</label></div>' +
        '<section id="existing-settings">' +
        hint('使用已接入的 OpenCode 连接和会话。Coder 不会改写这份模型配置。', 'shield') +
        '</section>' +
        '<section id="custom-settings">' +
        makeField('url', 'Base URL', s.baseURL, 'http://127.0.0.1:8000/v1') +
        makeField('model', '模型 ID', s.model, '与服务端模型名保持一致') +
        makeField('context', '上下文长度（tokens）', s.context || 8192, '8192', 'number') +
        (settings.windows
          ? makeField(
              'key',
              'API Key（可选）',
              '',
              s.hasKey ? '已加密保存，留空保持' : '本地无认证服务可留空',
              'password'
            ) +
            (s.hasKey
              ? '<label class="check"><input type="checkbox" id="clear-key">移除已保存的密钥</label>'
              : '') +
            hint('密钥使用 Windows 当前账户加密。更换地址或模型后，请重新输入。', 'lock')
          : hint('通过环境变量 CODER_API_KEY 和 CODER_API_URL 提供密钥，地址须与上方一致。', 'lock')) +
        '<p class="muted explain">服务需兼容 OpenAI Chat Completions，支持流式输出和工具调用。你选中的代码、提示与工具结果会发送给该服务。仅连接可信地址。</p></section>',
      action('dismiss', '取消') + action('save', '保存并切换', 'check', 'btn primary')
    )
    configFields()
  }
  function configFields() {
    const custom = document.querySelector('input[name=connection]:checked')?.value === 'custom'
    $('existing-settings').hidden = custom
    $('custom-settings').hidden = !custom
  }
  async function changeProject(args, name = 'project', consumed) {
    if (selectingProject) throw new Error('正在切换项目，请稍候。')
    selectingProject = true
    const previous =
      name === 'remote' && !session.remote
        ? {
            root: session.root,
            id: session.id,
            file: activeFile,
            text: $('prompt').value.trim() === consumed ? '' : $('prompt').value,
            refs,
          }
        : null
    let next
    try {
      next = await rpc(name, args)
    } finally {
      selectingProject = false
    }
    if (previous) localReturn = previous
    if (!next.remote) localReturn = null
    progressSeq++
    $('file-activity').hidden = true
    settings = await rpc('settings')
    carriedText = ''
    sessionId = ''
    mode = 'discuss'
    refs = []
    source = null
    navigation++
    activeFile = null
    manualPanel = false
    holdReads = false
    treeSeq++
    focusSeq++
    searchIndex++
    hot = null
    project = null
    budget = 0
    tab = 'files'
    errorFocus = ''
    $('query').value = ''
    $('history-filter').hidden = true
    if (dialog.open) dialog.close()
    root.classList.remove('mobile-nav', 'mobile-tools')
    update(next)
    enter('')
    initialPanels(next.initialTree)
    if (name === 'remote') note('已打开 ' + next.name + ' · 远程只读')
    return next.initialTree
  }
  async function returnLocal() {
    const previous = localReturn
    await changeProject({ root: session.remote.local })
    if (!previous || previous.root !== session.root) return
    const gen = generation
    if (previous.id) {
      const list = await rpc('history')
      if (gen !== generation) return
      if (list.some((x) => x.id === previous.id)) update(await rpc('load', { id: previous.id }))
    }
    if (gen !== generation) return
    refs = previous.refs
    enter(previous.text)
    if (previous.file) await locateFile(previous.file)
  }
  function projects() {
    const local = session.remote?.local || session.root
    const quick = [...new Set([local, ...settings.recent])]
    modal(
      '打开项目',
      '<div class="fileInput">' +
        makeField('folder', '项目目录', local, '输入本机完整路径') +
        (settings.windows ? action('pick', '浏览', 'folder', 'btn', attr('target', 'folder')) : '') +
        '</div>' +
        (settings.source
          ? '<div class="recent">' + action('coder-source', '本机 Coder 源码', 'code', 'btn') + '</div>'
          : '') +
        (session.remote || settings.remotes.length
          ? '<div class="minor recentLabel">远程只读</div><div class="recent">' +
            (session.remote ? action('local-project', '返回本机', 'folder', 'btn') : '') +
            join(settings.remotes, (site) =>
              action(
                'remote-project',
                site.name + ' · ' + (site.folder || '选择项目'),
                'folder',
                'btn',
                attr('site', site.id)
              )
            ) +
            '</div>'
          : '') +
        '<div class="minor recentLabel">最近项目</div><div class="recent">' +
        join(
          quick,
          (x) =>
            '<button data-act="recent"' +
            attr('root', x) +
            '>' +
            icon('folder') +
            '<span class="stack"><strong>' +
            esc(basename(x)) +
            (x === settings.demo ? ' · 性能案例' : '') +
            '</strong><small title="' +
            esc(x) +
            '">' +
            esc(x) +
            '</small></span>' +
            (x === session.root ? icon('check') : '') +
            '</button>'
        ) +
        '</div>',
      action('dismiss', '取消') + action('open-project', '打开项目', 'arrow', 'btn primary')
    )
    $('folder').select()
  }
  async function refreshRepo() {
    const gen = generation
    const next = await rpc('repo')
    if (gen !== generation) return
    project = next
    $('branch').hidden = !project
    $('branch').innerHTML = project ? icon('git', 13) + esc(project.branch) : ''
    $('count').hidden = !project?.total
    $('count').textContent = String(project?.total || 0)
    if (tab === 'changes') changeList()
    welcome()
  }
  function initialPanels(initialTree) {
    for (const button of $$('.tabs [data-tab]'))
      button.disabled = !!session.remote && button.dataset.tab !== 'files'
    refreshRepo().catch(fault)
    files(null, initialTree).catch(fault)
    if (!session.remote) loadFocus(true).catch(fault)
  }
  function selectTab(next) {
    if (session.remote && next !== 'files') return
    tab = next
    $$('.tabs [data-tab]').forEach((x) => x.classList.toggle('active', x.dataset.tab === tab))
    if (tab === 'focus') focusPanel()
    if (tab === 'changes') changeList()
    if (tab === 'files') files().catch(fault)
  }
  function manualNavigation() {
    navigation++
    holdReads = true
    manualPanel = true
  }
  async function restoreLocation() {
    if (!session.id || session.remote) return
    const start = session.items.findLastIndex((x) => x.type === 'user')
    if (start < 0) return
    const read = session.items
      .slice(start + 1)
      .findLast(
        (x) =>
          x.type === 'tool' && x.status === 'completed' && x.rel && (x.name === 'read' || x.kind === 'read')
      )
    if (!read) return
    const text = session.items[start].text
    if (text.includes(basename(read.rel))) {
      const result = await locateFile({ text })
      if (result !== null) return
    }
    await locateFile({ rel: read.rel, line: read.line })
  }
  async function locateFile(request) {
    const seq = ++navigation,
      gen = generation
    if (request.rel && tab === 'files' && !$('file-query')?.value && $('tree')?.cache) {
      const row = $$('.file-row[data-act=source]', $('tree')).find((x) => x.dataset.rel === request.rel)
      if (row) {
        root.classList.remove('hide-tools')
        markFile(request, row)
        return request
      }
    }
    const hit = await rpc('locate', request)
    if (seq !== navigation || gen !== generation) return
    if (!hit) return null
    root.classList.remove('hide-tools')
    if (smallScreen() && (hit.open || hit.matches)) root.classList.add('mobile-tools')
    tab = 'files'
    activeFile = hit.rel ? { rel: hit.rel, line: hit.line } : null
    await files(hit)
    return hit
  }
  const branchUI = { icon, esc, attr, hint }
  function markFile(hit, row) {
    activeFile = { rel: hit.rel, line: hit.line, dir: !!hit.dir }
    const tree = $('tree')
    const old = tree.querySelector('.current-file')
    if (old && old !== row) {
      old.removeAttribute('aria-current')
      old.classList.remove('current-file')
      old.querySelector('.file-line')?.remove()
      delete old.dataset.line
    }
    if (row) {
      row.classList.add('current-file')
      row.setAttribute('aria-current', 'true')
      row.querySelector('.file-line')?.remove()
      delete row.dataset.line
      if (hit.line && !hit.dir) {
        const line = document.createElement('small')
        line.className = 'file-line'
        line.textContent = 'L' + Number(hit.line)
        row.dataset.line = hit.line
        row.append(line)
      }
    }
    $('located').hidden = false
    $('located').innerHTML = hit.dir
      ? esc(hit.rel)
      : action(
          'source',
          hit.rel + (hit.line ? ':' + Number(hit.line) : ''),
          'file',
          'file-target',
          attr('rel', hit.rel) + attr('line', hit.line || 0) + ' title="预览并选择源码"'
        )
    const panel = $('panel')
    if (row) {
      const rect = row.getBoundingClientRect(),
        bounds = panel.getBoundingClientRect()
      if (rect.top < $('located').getBoundingClientRect().bottom + 8 || rect.bottom > bounds.bottom)
        panel.scrollTop += rect.top - bounds.top - panel.clientHeight * 0.42
    }
    tree.cache = tree.innerHTML
  }
  async function files(hit, initialTree) {
    const seq = ++treeSeq
    searchIndex++
    clearTimeout(fileTimer)
    $$('.tabs [data-tab]').forEach((x) => x.classList.toggle('active', x.dataset.tab === tab))
    if (tab !== 'files') return
    const remote = session.remote
    $('panel').innerHTML =
      '<div class="file-head">' +
      (remote
        ? '<div class="file-origin">' +
          icon('lock', 13) +
          '<strong title="' +
          esc(remote.folder) +
          '">' +
          esc(remote.name) +
          ' · ' +
          esc(remote.folder) +
          '</strong>' +
          action('local-project', '返回本机', '', 'text-btn') +
          '</div>'
        : '') +
      '<div class="searchbar">' +
      icon('search', 15) +
      '<input id="file-query" placeholder="查找文件" type="search" aria-label="查找文件"></div>' +
      '<div id="located" aria-live="polite" hidden></div></div><div id="tree" class="file-tree"></div>'
    let data
    try {
      if (!hit && !initialTree && activeFile) hit = await rpc('locate', activeFile)
      if (seq !== treeSeq || tab !== 'files') return
      if (!hit?.matches) data = hit?.branches?.[0] || initialTree || (await rpc('tree', { rel: '' }))
    } catch (error) {
      if (seq !== treeSeq || tab !== 'files' || $('file-query').value.trim()) return
      const tree = $('tree')
      tree.innerHTML =
        '<div class="blank" role="alert">' +
        hint(error.message, 'alert') +
        action('retry-files', '重试加载目录', 'refresh') +
        '</div>'
      tree.cache = tree.innerHTML
      return
    }
    if (seq !== treeSeq || tab !== 'files' || $('file-query').value.trim()) return
    if (remote && data?.overview) {
      overview = data.overview
      compose()
    }
    if (hit?.matches) {
      $('located').hidden = false
      $('located').textContent = '有 ' + hit.matches.length + ' 个同名文件，选择要看的路径'
      $('tree').innerHTML = join(hit.matches, (rel) =>
        action('choose-file', rel, 'file', 'match', attr('rel', rel) + attr('line', hit.line))
      )
      $('tree').cache = $('tree').innerHTML
      $('panel').scrollTop = 0
      return
    }
    $('tree').innerHTML = fileBranch(data, hit, branchUI)
    if (hit?.rel) markFile(hit, $('tree').querySelector('.current-file'))
    else {
      $('tree').cache = $('tree').innerHTML
      $('panel').scrollTop = 0
    }
  }
  async function filterFiles(q) {
    const n = ++searchIndex
    const tree = $('tree')
    if (!q.trim()) {
      if (tree.cache) tree.innerHTML = tree.cache
      else files().catch(fault)
      return
    }
    const names = await rpc('find', { query: q })
    if (n !== searchIndex || tree !== $('tree')) return
    tree.innerHTML =
      join(
        names,
        (x) =>
          '<button data-act="source" class="match"' +
          attr('rel', x) +
          '>' +
          icon('file', 14) +
          '<span>' +
          esc(x) +
          '</span></button>'
      ) || hint('没有匹配的文件。')
  }
  function changeList() {
    $('panel').innerHTML =
      '<div class="padded">' +
      (project
        ? '<div class="between"><strong>工作区</strong>' +
          badge('neutral', project.total + ' 个文件') +
          '</div>' +
          (project.total ? '<p class="muted explain">点击查看与 HEAD 的差异，包含未暂存的改动。</p>' : '') +
          (join(
            project.changes,
            (c) =>
              '<button class="change-row" data-act="changes"' +
              attr('rel', c.rel) +
              '><span class="status">' +
              esc(c.status) +
              '</span><span>' +
              esc(c.rel) +
              '</span></button>'
          ) || hint('当前工作区没有改动。', 'check')) +
          (project.total > project.changes.length ? hint('仅显示前 500 项。') : '') +
          (project.total ? action('review', '讨论这些改动', 'chat', 'btn wide-btn') : '')
        : hint('当前目录不是 Git 仓库根目录，仍可浏览源码与讨论。', 'git')) +
      (session.journal.length
        ? '<div class="groupLabel">本窗口可撤回的编辑</div>' +
          join(
            session.journal,
            (x) =>
              '<button class="change-row" data-act="undo"' +
              attr('id', x.id) +
              '>' +
              icon('undo', 14) +
              '<span>' +
              esc(x.rel) +
              '</span></button>'
          ) +
          hint('撤回前会展示反向差异。如果文件已被其他人改动，Coder 会停止。', 'shield')
        : '') +
      '</div>'
  }
  async function review() {
    if (!project?.total) {
      note('没有可审查的改动。')
      return
    }
    const gen = generation
    const data = []
    let left = 6200
    for (const c of project.changes.slice(0, 6)) {
      if (left < 150) break
      try {
        const d = await rpc('changes', { rel: c.rel })
        data.push(d.slice(0, left) + (d.length > left ? '\n[已截断]' : ''))
        left -= d.length
      } catch {}
    }
    if (gen !== generation) return
    if (!data.length) throw new Error('没有可展示的文本差异。')
    setMode('discuss')
    enter(
      '请审查以下工作区差异，先核对源码，再指出最重要的正确性风险和缺少的测试。共 ' +
        project.total +
        ' 个改动文件，以下仅含 ' +
        data.length +
        ' 个文件的全部或部分内容。\n\n' +
        data.join('\n')
    )
    root.classList.remove('mobile-tools')
  }
  async function loadFocus(auto = false) {
    const seq = ++focusSeq
    focusLoading = true
    if (tab === 'focus') focusPanel()
    try {
      const cached = await rpc('preview')
      if (seq !== focusSeq) return
      if (!cached) {
        hot = null
        errorFocus = ''
        return
      }
      hot = cached
      if (
        auto &&
        tab === 'files' &&
        !manualPanel &&
        !activeFile &&
        !$('file-query')?.value &&
        !$('tree')?.querySelector('.expanded')
      )
        selectTab('focus')
      const next = await rpc('focus')
      if (seq !== focusSeq) return
      hot = next
      errorFocus = ''
    } catch (e) {
      if (seq !== focusSeq) return
      hot = null
      errorFocus = e.message
    } finally {
      if (seq === focusSeq) {
        focusLoading = false
        if (tab === 'focus') focusPanel()
        welcome()
      }
    }
  }
  function focusPanel() {
    const controls = action('scan', '分析项目', 'bars', 'btn wide-btn')
    if (scanBusy || (focusLoading && !hot)) {
      $('panel').innerHTML =
        '<div class="padded">' +
        hint(scanBusy ? '正在分析源文件，可以继续浏览项目。' : '正在核对源码摘要…', 'clock') +
        '</div>'
      return
    }
    if (!hot) {
      $('panel').innerHTML =
        '<div class="padded startFocus"><div class="starter-icon activity">' +
        icon('activity', 22) +
        '</div><h3>定位值得看的代码</h3><p class="explain">导入实际采样，按核心函数缩小阅读范围。没有采样时，先查找循环和重复操作，列出待测项。</p>' +
        (errorFocus ? hint(errorFocus, 'alert') : '') +
        controls +
        '</div>'
      return
    }
    const b = hot.budgets[budget] || hot.budgets[0]
    const rows = b.selected
    const label = focusLoading
      ? '正在校验'
      : !hot.observed
        ? '静态待测'
        : hot.compare
          ? '历史采样'
          : hot.matchedDigest
            ? '已绑定源码'
            : '版本未核验'
    const meter = hot.observed
      ? '<div class="meter" title="' +
        esc(hot.metric) +
        '">' +
        join(
          rows,
          (f, i) =>
            '<i style="width:' +
            Math.max(0, Math.min(100, Number(f.share))) +
            '%; opacity:' +
            Math.max(0.38, 1 - i * 0.12) +
            '"></i>'
        ) +
        '</div>'
      : ''
    $('panel').innerHTML =
      '<section class="budget-head"><div class="between"><strong>阅读预算</strong><div class="select-budget">' +
      join(hot.budgets, (item, i) =>
        action(
          'budget',
          item.percent ? item.percent + '%' : item.maxLines + ' 行',
          '',
          i === budget ? 'selected' : '',
          attr('index', i)
        )
      ) +
      '</div></div>' +
      '<div class="metric"><div class="between"><span>' +
      (hot.observed ? '选中项占比' : '建议阅读') +
      '</span>' +
      badge('metric-label', label) +
      '</div>' +
      '<div class="metric-big">' +
      (hot.observed
        ? Number(b.share || 0).toFixed(2) + '<span>%</span>'
        : number(b.used) + '<span> 行</span>') +
      '</div>' +
      meter +
      '<p>' +
      rows.length +
      ' 个函数 <span>·</span> ' +
      number(b.used) +
      ' / ' +
      number(hot.lines) +
      ' 行</p></div>' +
      '<div class="tiny-caption">' +
      esc(hot.metric || '尚未测量运行耗时') +
      '</div>' +
      '<button class="text-btn signal" data-act="basis">' +
      icon('info', 14) +
      (hot.observed ? '统计口径与验证范围' : '筛选依据') +
      icon('right', 14) +
      '</button></section>' +
      (focusLoading
        ? '<div class="checking">' +
          hint('正在核对快照。上述数字来自上次报告，校验后可查看函数。', 'clock') +
          '</div>'
        : '<div class="focus-list"><div class="between"><strong>候选函数</strong><span class="muted">' +
          (hot.observed ? hot.windows + ' 个窗口' : '待验证') +
          '</span></div>' +
          (join(
            rows,
            (f) =>
              '<button class="candidate" data-act="candidate"' +
              attr('index', f.number) +
              ' title="' +
              esc(f.rel) +
              '"><span class="ordinal">' +
              String(f.number).padStart(2, '0') +
              '</span><span class="stack"><strong>' +
              esc(f.symbol) +
              '</strong><small>' +
              pathLabel(f.rel, f.start) +
              '</small></span><span class="end share">' +
              (hot.observed ? pct(f.share) : icon('right', 14)) +
              '</span></button>'
          ) || hint('没有符合当前行数预算的完整函数。小项目可在分析时直接指定行数。')) +
          '</div>') +
      '<div class="panel-foot">' +
      controls +
      '</div>'
  }
  function basis() {
    const b = hot.budgets[budget]
    modal(
      '统计口径与验证范围',
      '<div class="fact-grid">' +
        join(
          [
            ['源文件', number(hot.files)],
            ['具名定义', number(hot.definitions)],
            ['总行数', number(hot.lines)],
            ['行数上限', number(b.maxLines)],
          ],
          ([k, v]) => '<div><small>' + k + '</small><b>' + v + '</b></div>'
        ) +
        '</div>' +
        '<h3>' +
        esc(hot.metric || '静态筛查') +
        '</h3><p class="explain">' +
        esc(hot.warning) +
        '</p>' +
        (hot.observed
          ? '<h3>可定位范围</h3><p class="explain">成功归属到函数的权重占 ' +
            pct(hot.mapped) +
            '。有 ' +
            number(hot.eligible) +
            ' 个候选满足筛选条件，另有 ' +
            number(hot.skipped) +
            ' 个暂不参与排序。</p>' +
            join(
              (hot.reasons || []).slice(0, 4),
              (r) => '<div class="between muted"><span>' + esc(r.name) + '</span>' + pct(r.share) + '</div>'
            )
          : '') +
        (b.holdout
          ? '<h3>保留窗口检查</h3><p class="explain">只使用前 ' +
            (hot.windows - 1) +
            ' 个窗口选出 ' +
            b.holdout.count +
            ' 个函数，最后一个窗口命中 ' +
            b.holdout.found +
            ' 个，占比 ' +
            pct(b.holdout.validation) +
            '。' +
            (b.holdout.same ? '与全部窗口选出的成员一致。' : '与全部窗口选出的成员有差异。') +
            '</p>'
          : '') +
        '<p class="muted explain">分析于 ' +
        esc(new Date(hot.created).toLocaleString('zh-CN')) +
        '。候选编号在不同预算间保持不变。每次发送 /focus 都会检查源码是否仍与分析时相同。</p>',
      action('dismiss', '知道了', '', 'btn primary')
    )
  }
  function decisions(f) {
    return join(f.trials, (t) => {
      const go = t.at
        ? action(
            'source',
            'L' + t.at + ' · ' + t.scope,
            'code',
            'text-btn site',
            attr('rel', f.rel) + attr('line', t.at)
          )
        : ''
      return (
        '<section class="decision"><div class="between"><strong>' +
        esc(t.verdict) +
        '</strong>' +
        badge('neutral', '独立微基准') +
        '</div>' +
        '<p class="explain">' +
        esc(t.question) +
        '</p>' +
        go +
        '<div class="caption">' +
        esc(t.shape) +
        ' · ' +
        Number(t.width) +
        ' 列 · ' +
        Number(t.count) +
        ' 组配对</div>' +
        '<div class="trial-pair">' +
        join(
          [
            [t.control, t.controlUs],
            [t.variant, t.variantUs],
          ],
          ([params, time]) =>
            '<div><code>' + esc(params) + '</code><strong>' + Number(time).toFixed(2) + ' μs</strong></div>'
        ) +
        '</div>' +
        '<p class="explain">候选中位耗时' +
        (t.reduction >= 0 ? '降低 ' : '增加 ') +
        Math.abs(t.reduction).toFixed(2) +
        '%。' +
        number(t.different) +
        ' / ' +
        number(t.elements) +
        ' 个输出元素逐位不同，最大绝对误差 ' +
        esc(t.maxAbs) +
        '。仅对应本次输入。</p>' +
        action(
          'question-trial',
          '讨论这个取舍',
          'chat',
          'text-btn',
          attr('index', f.number) + attr('line', t.at || f.start)
        ) +
        '</section>'
      )
    })
  }
  function candidate(i) {
    const f = hot.budgets.flatMap((b) => b.selected).find((x) => x.number === i)
    if (!f) return
    const refs = [...(f.anchors || []), ...(f.crossChecks || [])]
    modal(
      '#' + i + '  ' + f.symbol,
      '<button data-act="source" class="full-path"' +
        attr('rel', f.rel) +
        attr('line', f.start) +
        '>' +
        icon('code') +
        esc(f.rel) +
        ':' +
        f.start +
        '–' +
        f.end +
        '</button>' +
        '<p class="explain">' +
        (hot.observed
          ? (hot.compare ? '历史样本' : '样本') +
            '中占 ' +
            pct(f.share) +
            '，出现于 ' +
            f.support +
            ' / ' +
            hot.windows +
            ' 个窗口。占比不能推算为提速。'
          : '暂无采样。这一项来自源码结构，尚未证实耗时。') +
        '</p>' +
        decisions(f) +
        '<h3>' +
        (f.trials.length ? '其他待验证问题' : '需要人工判断') +
        '</h3><p class="explain">' +
        esc(f.advice?.[0]) +
        '</p><p class="explain muted">' +
        esc(f.advice?.[1]) +
        '</p>' +
        (refs.length
          ? '<details class="anchors" ' +
            (f.trials.length ? '' : 'open') +
            '><summary>源码证据 · ' +
            refs.length +
            ' 处</summary><div class="evidence">' +
            join(
              refs,
              (a) =>
                '<button data-act="source"' +
                attr('rel', f.rel) +
                attr('line', a.line) +
                '><code>L' +
                Number(a.line) +
                '</code><span>' +
                esc(a.kind) +
                (a.scope ? ' · ' + esc(a.scope) : '') +
                '</span>' +
                icon('right', 13) +
                '</button>'
            ) +
            '</div></details>'
          : ''),
      action('source', '查看代码', 'code', 'btn', attr('rel', f.rel) + attr('line', f.start)) +
        action('discuss-hot', '讨论此处', 'chat', 'btn primary', attr('index', i)),
      'medium'
    )
  }
  function scanDialog() {
    modal(
      '分析项目',
      '<div class="fileInput">' +
        makeField('profile', '采样文件（留空执行静态分析）', '', 'pprof、V8、Nsight、folded、JSON') +
        (settings.windows ? action('pick', '浏览', 'folder', 'btn', attr('target', 'profile')) : '') +
        '</div>' +
        '<div class="cols">' +
        makeField('width', '并发宽度（可选）', '', '自动', 'number') +
        makeField('lines', '阅读行数上限（可选）', '', '0.1% 和 1%', 'number') +
        '</div>' +
        '<details class="advanced"><summary>采样路径与范围</summary>' +
        makeField('reference', '采样时的源码目录（可选）', '', '仅映射未改变的函数体') +
        makeField('prefix', '采样机上的源码根路径（可选）', '', '用于路径映射') +
        '<label class="check"><input id="all" type="checkbox">纳入测试与第三方代码</label></details>' +
        hint('小项目可指定 200 行。分析在本机执行，报告保存在项目外。', 'info') +
        (hot?.observed || errorFocus
          ? '<label class="check warning"><input id="replace" type="checkbox">我确认替换此项目已有的报告</label>'
          : ''),
      action('dismiss', '取消') + action('do-scan', '开始分析', 'bars', 'btn primary')
    )
  }
  async function scan() {
    const value = (k) => $(k).value.trim()
    const options = {
      profile: value('profile'),
      lines: value('lines'),
      width: value('width'),
      reference: value('reference'),
      prefix: value('prefix'),
      all: $('all').checked,
      replace: $('replace')?.checked,
    }
    if ($('replace') && !options.replace) throw new Error('请先确认是否替换现有报告。')
    if (!options.profile && (options.width || options.prefix || options.reference))
      throw new Error('并发与采样路径需要配合采样文件使用。')
    dialog.close()
    focusSeq++
    focusLoading = false
    scanBusy = true
    selectTab('focus')
    try {
      hot = await rpc('scan', options)
      errorFocus = ''
      budget = 0
      note('分析完成，已更新候选函数。')
    } finally {
      scanBusy = false
      if (tab === 'focus') focusPanel()
      holdIntro = ''
      welcome()
    }
  }

  async function openSource(rel, at = 1, selection = null) {
    const origin = generation
    const seq = ++navigation
    const data = await rpc('file', { rel })
    if (seq !== navigation || origin !== generation) return
    data.original = data.text.replace(/\r\n?/g, '\n').replace(/^\ufeff/, '')
    data.lines = data.original.split('\n')
    data.start = data.end = Math.max(1, Math.min(Number(at) || 1, data.lines.length))
    source = data
    if (selection) {
      if (selection.version && selection.version !== data.version)
        throw new Error('引用文件已变化，请重新选择。')
      data.end = Math.max(data.start, Math.min(selection.end || data.start, data.lines.length))
      writePart()
      return
    }
    viewCode()
  }
  function viewCode() {
    editing = false
    const f = source
    modal(
      f.rel,
      '<div class="source-bar"><span>' +
        number(f.lines.length) +
        ' 行</span><span>UTF-8</span><input id="goto" type="number" min="1" placeholder="跳转行" aria-label="跳转到行号">' +
        action('goto', '转到', '', 'text-btn') +
        '<span class="end">点击行号选取，Shift 多选</span></div><div id="code" tabindex="0"></div>',
      '<span class="selected-range" id="line-count"></span>' +
        (session.remote ? '' : action('edit-file', '编辑全文件', '', 'text-btn')) +
        action('quote', '引用到对话', 'at', session.remote ? 'btn primary' : 'btn') +
        (session.remote && !session.remote.drafts
          ? ''
          : action(
              'write-part',
              session.remote ? '我来写 · 本机草稿' : '我来写',
              'edit',
              'btn primary',
              ' title="编辑选区，按需查看 Coder 的建议"'
            )),
      'source'
    )
    renderLines(f.start)
  }
  function renderLines(at) {
    const f = source
    const begin = (f.from = Math.max(1, at - 380))
    const end = (f.to = Math.min(f.lines.length, at + 700))
    let html = begin > 1 ? action('more-up', '加载前面的代码', 'up', 'text-btn') : ''
    for (let n = begin; n <= end; n++) {
      const line = f.lines[n - 1]
      html +=
        '<div class="line" id="line-' +
        n +
        '"><button data-act="line" data-index="' +
        n +
        '">' +
        n +
        '</button><code>' +
        syntax(line.slice(0, 8000)) +
        (line.length > 8000 ? ' …' : '') +
        '</code></div>'
    }
    html += end < f.lines.length ? action('more-down', '加载后面的代码', 'down', 'text-btn') : ''
    $('code').innerHTML = html
    selection()
    $('line-' + at)?.scrollIntoView({ block: 'center' })
  }
  function selection() {
    const { start, end } = source
    $$('#code .selected').forEach((el) => el.classList.remove('selected'))
    for (let n = start; n <= end; n++) $('line-' + n)?.classList.add('selected')
    $('line-count').textContent =
      start === end ? 'L' + start : 'L' + start + ' – ' + end + '  ·  ' + (end - start + 1) + ' 行'
  }
  function quoteSelection() {
    const { start, end, rel, version } = source
    if (end - start >= 120) throw new Error('请把选区缩小到 120 行以内。')
    if (refs.length >= 5) throw new Error('一次最多引用 5 段。')
    if (!refs.some((x) => x.rel === rel && x.start === start && x.end === end))
      refs.push({ start, end, rel, version, ...(session.remote ? { origin: session.remote.id } : {}) })
    dialog.close()
    hideMenu()
    root.classList.remove('mobile-tools')
    enter($('prompt').value.replace(/(^|\s)@[^\s]*$/, '$1'))
    locateFile({ rel, line: start }).catch(fault)
  }
  async function afterWrite() {
    editing = false
    dialog.close()
    await refreshRepo()
    if (hot) {
      hot = null
      errorFocus = '项目已修改，请刷新或重新分析。'
      holdIntro = ''
      if (tab === 'focus') focusPanel()
    }
    note('文件已更新。')
  }
  function writePart() {
    if (session.busy || (session.remote && !session.remote.drafts)) throw new Error('这个项目暂不支持草稿。')
    if (source.end - source.start >= 120) throw new Error('请把选区缩小到 120 行以内。')
    setMode('discuss')
    authoring = openAuthor(source, {
      modal,
      request,
      saved: afterWrite,
      origin: session.remote?.id,
      fault,
      close: dismiss,
      effort: $('effort').value,
    })
    editing = true
  }
  function editFile() {
    if (session.remote) throw new Error('远程目录为只读。')
    if (session.busy) throw new Error('等当前任务结束后再手动编辑。')
    setMode('build')
    modal(
      '编辑 · ' + source.rel,
      '<textarea id="editor" spellcheck="false" wrap="off" aria-label="源文件"></textarea>',
      '<span class="selected-range">未写入磁盘</span>' +
        action('back-code', '取消') +
        action('preview', '预览差异', 'code', 'btn primary'),
      'source'
    )
    $('editor').value = source.draft ?? source.original
    const pos = source.lines.slice(0, source.start - 1).reduce((n, s) => n + s.length + 1, 0)
    $('editor').setSelectionRange(pos, pos)
    $('editor').scrollTop = Math.max(0, (source.start - 6) * 22)
    $('editor').focus()
    editing = true
  }
  async function preview(undo) {
    const p = { undo, mode: 'build' }
    if (!undo) {
      source.draft = $('editor').value
      const bom = source.text.startsWith('\ufeff') ? '\ufeff' : ''
      const crlf = source.text.includes('\r\n') && !/(^|[^\r])\n/.test(source.text)
      p.text = bom + (crlf ? source.draft.replace(/\n/g, '\r\n') : source.draft)
      p.rel = source.rel
      p.version = source.version
    }
    if (session.busy) throw new Error('请等当前任务结束。')
    setMode('build')
    proposal = await rpc('propose', p)
    editing = false
    modal(
      (undo ? '撤回 · ' : '确认修改 · ') + proposal.rel,
      diff(proposal.diff),
      action(undo ? 'dismiss' : 'edit-file', undo ? '取消' : '返回编辑') +
        action('apply', undo ? '确认撤回' : '确认写入', 'check', 'btn primary', attr('id', proposal.id)),
      'source patch'
    )
  }
  const slashItems = [
    ['focus', '讨论某个候选函数', '/focus 1 '],
    ['hotpath', '追踪执行路径', '/hotpath '],
    ['compare', '比较两种实现', '/compare '],
    ['measure', '设计实验', '/measure '],
    ['recheck', '复核结论', '/recheck '],
  ]
  function hideMenu() {
    $('menu').hidden = true
    $('menu').replaceChildren()
    lastMenu = -1
  }
  function menu(html) {
    if (!html) return hideMenu()
    $('menu').innerHTML = html
    $('menu').hidden = false
    highlight(0)
  }
  function highlight(n) {
    const rows = $$('#menu button')
    if (!rows.length) return
    lastMenu = (n + rows.length) % rows.length
    rows.forEach((el, i) => el.classList.toggle('active', i === lastMenu))
    rows[lastMenu].scrollIntoView({ block: 'nearest' })
  }
  async function suggest() {
    const gen = generation
    const text = $('prompt').value
    const slash = text.match(/^\/([a-z]*)$/)
    const mention = text.match(/(?:^|\s)@(\S*)$/)
    if (slash) {
      if (session.remote) return hideMenu()
      menu(
        join(
          slashItems.filter(([name]) => name.startsWith(slash[1])),
          ([k, label, x]) =>
            '<button data-act="insert"' +
            attr('prompt', x) +
            '><code>/' +
            k +
            '</code><span>' +
            label +
            '</span>' +
            icon('enter', 14) +
            '</button>'
        )
      )
    } else if (mention) {
      const names = mention[1]
        ? await rpc('find', { query: mention[1] })
        : (await rpc('tree', { rel: '' })).items.filter((e) => !e.dir).map((e) => e.rel)
      if (generation !== gen || $('prompt').value !== text) return
      menu(
        join(names.slice(0, 7), (r) => action('source', r, 'file', '', attr('rel', r))) +
          action('search-file', '查找其他文件', 'search', '')
      )
    } else hideMenu()
  }
  function palette() {
    const tasks = [
      ['project', '打开项目', 'folder'],
      ...(settings.source ? [['coder-source', '打开本机 Coder 源码', 'code']] : []),
      ['new', '新建会话', 'plus'],
      ['search-file', '查找并引用代码', 'search'],
      ...(session.remote
        ? [['local-project', '返回本机项目', 'folder']]
        : [
            ['show-changes', '查看改动', 'git'],
            ['show-hot', '查看热点', 'activity'],
            ['scan', '分析项目', 'bars'],
          ]),
      ...settings.remotes.map((site) => [
        'remote-project',
        '打开' + site.name,
        'folder',
        attr('site', site.id),
      ]),
      ['settings', '模型设置', 'settings'],
    ]
    modal(
      '命令面板',
      '<div class="searchbar">' +
        icon('search') +
        '<input id="palette" placeholder="查找命令或会话" autocomplete="off"></div><div id="commands" class="recent"></div>'
    )
    function filter() {
      const q = $('palette').value.trim().toLowerCase()
      $('commands').innerHTML =
        join(
          tasks.filter(([a, b]) => (a + ' ' + b).toLowerCase().includes(q)),
          ([a, b, c, attrs]) => action(a, b, c, '', attrs)
        ) +
        join(session.history.filter((x) => x.title.toLowerCase().includes(q)).slice(0, 8), (x) =>
          action('load', x.title, 'chat', '', attr('id', x.id))
        )
    }
    $('palette').addEventListener('input', filter)
    filter()
    $('palette').focus()
  }
  function showTools(which) {
    root.classList.remove('hide-tools', 'mobile-nav')
    if (smallScreen()) root.classList.add('mobile-tools')
    selectTab(which)
  }
  async function handle(btn, event) {
    const d = btn.dataset
    const i = Number(d.index)
    if (
      [
        'expand',
        'choose-file',
        'tab',
        'toggle-tools',
        'close-tools',
        'refresh',
        'retry-files',
        'search-file',
        'show-hot',
        'show-changes',
        'source',
        'new',
        'load',
      ].includes(d.act)
    )
      manualNavigation()
    if (dialog.open && btn.closest('#commands')) dialog.close()
    switch (d.act) {
      case 'toggle-nav':
        if (innerWidth <= 800) root.classList.remove('mobile-nav')
        else root.classList.add('hide-nav')
        break
      case 'show-nav':
        root.classList.remove('hide-nav', 'mobile-tools')
        if (innerWidth <= 800) root.classList.add('mobile-nav')
        break
      case 'toggle-tools':
        root.classList.remove('mobile-nav')
        root.classList.toggle(smallScreen() ? 'mobile-tools' : 'hide-tools')
        break
      case 'shade':
      case 'close-tools':
        root.classList.remove('mobile-nav', 'mobile-tools')
        break
      case 'commands':
        palette()
        break
      case 'dismiss':
        dismiss()
        break
      case 'settings':
        config()
        break
      case 'save': {
        const kind = document.querySelector('input[name=connection]:checked').value
        const values = {
          kind,
          baseURL: $('url').value,
          model: $('model').value,
          context: $('context').value,
          apiKey: $('key')?.value,
          clearKey: $('clear-key')?.checked,
        }
        btn.disabled = true
        try {
          await changeProject(values, 'saveSettings')
          note('已保存连接。')
        } finally {
          btn.disabled = false
        }
        break
      }
      case 'project':
        projects()
        break
      case 'coder-source':
        await openCoderSource(!!btn.closest('#site-choices'))
        break
      case 'copy-source':
        await navigator.clipboard.writeText(settings.source)
        note('已复制本机源码路径。')
        break
      case 'pick': {
        btn.disabled = true
        try {
          const selected = await rpc('pick', { file: d.target === 'profile' })
          if (selected && $(d.target)) $(d.target).value = selected
        } finally {
          btn.disabled = false
        }
        break
      }
      case 'remote-project': {
        const site = settings.remotes.find((x) => x.id === d.site)
        if (site) await openSite(site, null, true)
        break
      }
      case 'discuss-only':
        clearChoices()
        await submit(true)
        break
      case 'clear-choices':
        clearChoices()
        $('prompt').focus()
        break
      case 'local-project':
        await returnLocal()
        break
      case 'recent':
        await changeProject({ root: d.root })
        break
      case 'open-project':
        await changeProject({ root: $('folder').value })
        break
      case 'new':
      case 'load': {
        const next = await rpc(d.act, { id: d.id })
        refs = []
        activeFile = null
        if (tab === 'files') files().catch(fault)
        mode = 'discuss'
        root.classList.remove('mobile-nav')
        update(next)
        hideMenu()
        enter('')
        if (d.act === 'load') restoreLocation().catch(fault)
        break
      }
      case 'search-session':
        $('history-filter').hidden = !$('history-filter').hidden
        $('query').value = ''
        sidebar()
        $('query').focus()
        break
      case 'tab':
        selectTab(d.tab)
        break
      case 'retry-files':
        await files()
        break
      case 'refresh':
        btn.classList.add('refreshing')
        try {
          await Promise.all([
            rpc('history'),
            refreshRepo(),
            tab === 'focus' ? loadFocus() : tab === 'files' ? files() : Promise.resolve(),
          ])
        } finally {
          btn.classList.remove('refreshing')
        }
        break
      case 'expand': {
        const parent = btn.parentElement
        if (parent.lastElementChild !== btn) {
          parent.lastElementChild.remove()
          btn.classList.remove('expanded')
          btn.setAttribute('aria-expanded', 'false')
          break
        }
        const data = await rpc('tree', { rel: d.rel })
        if (parent.lastElementChild !== btn) return
        const el = document.createElement('div')
        el.className = 'nest'
        el.innerHTML = fileBranch(data, null, branchUI)
        btn.classList.add('expanded')
        btn.setAttribute('aria-expanded', 'true')
        parent.append(el)
        break
      }
      case 'choose-file': {
        clearTimeout(toastTimer)
        $('toast').hidden = true
        const hit = await locateFile({ rel: d.rel, line: Number(d.line || 0) })
        if (!hit) return
        const file = basename(d.rel)
        const question = $('prompt').value
        const qualified = d.rel.includes('/') ? d.rel : './' + d.rel
        if (question.includes(file))
          enter(
            question.replace(file, () => qualified),
            false
          )
        if (session.remote) await openSource(d.rel, Number(d.line || 1))
        break
      }
      case 'source':
        hideMenu()
        if (btn.closest('#messages,#refs,#menu,#tree,#located')) {
          if (activeFile?.rel !== d.rel || Number(d.line || 0) !== activeFile?.line)
            if (!(await locateFile({ rel: d.rel, line: Number(d.line || 0) }))) break
        }
        await openSource(d.rel, Number(d.line || 1))
        break
      case 'changes': {
        const patch = await rpc('changes', { rel: d.rel })
        modal(
          d.rel,
          diff(patch),
          action('dismiss', '关闭') + action('source', '查看文件', 'code', 'btn primary', attr('rel', d.rel)),
          'source patch'
        )
        break
      }
      case 'review':
        await review()
        break
      case 'line': {
        const anchor = event.shiftKey ? source.anchor || source.start : i
        source.anchor = anchor
        source.start = Math.min(anchor, i)
        source.end = Math.max(anchor, i)
        selection()
        break
      }
      case 'goto': {
        const n = Number($('goto').value)
        if (!Number.isInteger(n) || n <= 0 || n > source.lines.length) throw new Error('行号超出范围。')
        source.start = source.end = source.anchor = n
        renderLines(n)
        break
      }
      case 'more-up':
        renderLines(Math.max(1, source.from - 2))
        break
      case 'more-down':
        renderLines(Math.min(source.lines.length, source.to + 2))
        break
      case 'quote':
        quoteSelection()
        break
      case 'write-part':
        writePart()
        break
      case 'write-current': {
        hideMenu()
        const picked = refs.at(-1)
        if (picked) await openSource(picked.rel, picked.start, picked)
        else if (activeFile?.rel && !activeFile.dir)
          await openSource(activeFile.rel, activeFile.line || 1, activeFile.line ? {} : null)
        else {
          showTools('files')
          note('请点文件，选中要写的行，再点「我来写」。')
        }
        break
      }
      case 'edit-file':
        editFile()
        break
      case 'back-code':
        source.draft = null
        viewCode()
        break
      case 'preview':
        await preview()
        break
      case 'undo':
        await preview(d.id)
        break
      case 'apply':
        await rpc('apply', { mode, id: d.id })
        await afterWrite()
        break
      case 'show-changes':
        showTools('changes')
        break
      case 'show-hot':
        showTools('focus')
        break
      case 'budget':
        budget = i
        focusPanel()
        break
      case 'basis':
        basis()
        break
      case 'candidate':
        candidate(i)
        break
      case 'question-trial':
        dialog.close()
        root.classList.remove('mobile-tools')
        setMode('discuss')
        enter(
          '/focus ' +
            i +
            ' 先查第 ' +
            d.line +
            ' 行附近的调度条件。哪些语义必须保留？在速度和数值一致性间，你建议如何选择，还需要哪些验证？'
        )
        break
      case 'scan':
        scanDialog()
        break
      case 'do-scan':
        await scan()
        break
      case 'discuss-hot':
        dialog.close()
        root.classList.remove('mobile-tools')
        setMode('discuss')
        enter('/focus ' + i + ' 这段代码最值得人工判断的是什么？')
        break
      case 'search-file':
        hideMenu()
        showTools('files')
        $('file-query')?.focus()
        break
      case 'discuss':
      case 'build':
        setMode(d.act)
        $('prompt').focus()
        break
      case 'attach':
        enter($('prompt').value + ($('prompt').value ? ' @' : '@'))
        await suggest()
        break
      case 'slash':
        if (!$('prompt').value) {
          enter('/')
          await suggest()
        } else
          menu(
            join(
              slashItems,
              ([k, label, x]) =>
                '<button data-act="insert"' +
                attr('prompt', x) +
                '><code>/' +
                k +
                '</code><span>' +
                label +
                '</span></button>'
            )
          )
        break
      case 'insert':
        setMode('discuss')
        enter(d.prompt + ($('prompt').value.startsWith('/') ? '' : $('prompt').value))
        hideMenu()
        break
      case 'unref':
        refs.splice(i, 1)
        compose()
        break
      case 'show-outline':
        if (!session.remote || !overview) break
        modal(
          '目录摘要 · ' + overview.project,
          hint(
            shareOverview
              ? '发送问题时会附上以下名称。随时可以关闭。'
              : '目前未附目录。可选择随问题附上以下名称。'
          ) +
            '<pre class="outline-names">' +
            esc([overview.project + '/', ...overview.entries.map((x) => '  ' + x)].join('\n')) +
            '</pre>' +
            hint(
              '不包含文件内容、主机地址或本机路径。模型服务和本机历史可能会保存已发送的内容。引用源码时只附引用。'
            ),
          action('dismiss', '返回') +
            action('toggle-outline', shareOverview ? '不附目录' : '附上目录', 'folder', 'btn primary')
        )
        break
      case 'toggle-outline':
        if (!session.remote || !overview) break
        shareOverview = !shareOverview
        sessionStorage.setItem('omit-outline-' + session.remote.id, shareOverview ? 'no' : 'yes')
        if (dialog.open) dialog.close()
        compose()
        $('prompt').focus()
        break
      case 'starter':
        if (d.prompt === 'BROWSE') return showTools('files')
        if (d.prompt === 'REVIEW') return review()
        if (d.prompt === 'SCAN') return scanDialog()
        if (d.prompt === 'SETUP') return config()
        setMode('discuss')
        enter(d.prompt)
        break
      case 'allow':
      case 'reject':
        btn.disabled = true
        try {
          update(await rpc('permission', { id: d.id, allowed: d.act === 'allow' }))
        } finally {
          btn.disabled = false
        }
        break
      case 'copy-turn':
      case 'copy-code': {
        const text =
          d.act === 'copy-turn'
            ? session.items.find((x) => x.id === d.id)?.text
            : btn.closest('.code-box').querySelector('pre').textContent
        await navigator.clipboard.writeText(text || '')
        note('已复制。')
        break
      }
      case 'retry-new':
      case 'retry': {
        const question = session.items.findLast((x) => x.type === 'user')
        if (!question || session.busy) break
        if (($('prompt').value.trim() || refs.length) && !confirm('用上次的问题和引用替换当前草稿？')) break
        if (d.act === 'retry-new') {
          const next = await rpc('new')
          if (next.generation !== generation || next.revision < session.revision) break
          mode = 'discuss'
          update(next)
          hideMenu()
        }
        refs = [...(question.refs || [])]
        enter(question.text)
        break
      }
    }
  }
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-act]')
    if (!btn?.closest('#menu') && e.target !== $('prompt')) hideMenu()
    if (btn) handle(btn, e).catch(fault)
  })
  document.addEventListener('input', (e) => {
    const target = e.target
    if (target.id === 'prompt') {
      clearChoices()
      resize()
      clearTimeout(queryTimer)
      queryTimer = setTimeout(() => suggest().catch(fault), session.remote ? 300 : 65)
    }
    if (target.id === 'file-query') {
      manualNavigation()
      clearTimeout(fileTimer)
      fileTimer = setTimeout(
        () => {
          if (target === $('file-query')) filterFiles(target.value).catch(fault)
        },
        session.remote ? 360 : 160
      )
    }
    if (target.name === 'connection') configFields()
    if (target.id === 'query') sidebar()
  })
  document.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return
    if (dialog.open) {
      if (e.key === 'Enter' && e.target.id === 'folder')
        $('modal').querySelector('[data-act=open-project]').click()
      if (e.key === 'Enter' && e.target.id === 'palette') $('commands').querySelector('button')?.click()
      if (e.key === 'Enter' && e.target.id === 'goto') $('modal').querySelector('[data-act=goto]').click()
      return
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault()
      palette()
      return
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'i') {
      e.preventDefault()
      $('new-session').click()
      return
    }
    if (e.key === 'Escape') {
      clearChoices()
      hideMenu()
      root.classList.remove('mobile-nav', 'mobile-tools')
    }
    if (e.target === $('prompt')) {
      if (!$('menu').hidden && ['ArrowUp', 'ArrowDown', 'Enter', 'Tab'].includes(e.key)) {
        e.preventDefault()
        if (e.key === 'Enter' || e.key === 'Tab') $$('#menu button')[lastMenu]?.click()
        else highlight(lastMenu + (e.key === 'ArrowDown' ? 1 : -1))
        return
      }
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        if (!session.busy) submit().catch(fault)
      }
    }
  })
  dialog.addEventListener('cancel', (e) => {
    e.preventDefault()
    dismiss()
  })
  dialog.addEventListener('close', () => {
    // A queued close from the last dialog can arrive after the next one opens.
    if (dialog.open) return
    authoring?.dispose()
    authoring = null
    editing = false
    $('modal').replaceChildren()
  })
  $('compose').addEventListener('submit', (e) => {
    e.preventDefault()
    submit().catch(fault)
  })
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) connectWindow()
  })
  window.addEventListener('pagehide', (event) => {
    connection?.abort()
    if (event.persisted) return
    fetch('/api/leave', {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-coder-session': token },
      body: '{}',
      keepalive: true,
    }).catch(() => {})
  })
  window.addEventListener('beforeunload', (e) => {
    if ((authoring ? authoring.dirty() : editing) || session?.busy) {
      e.preventDefault()
      e.returnValue = true
    }
  })
  async function init() {
    $$('[data-icon]').forEach((el) => {
      el.innerHTML = icon(el.dataset.icon)
      if (el.title) el.setAttribute('aria-label', el.title)
    })
    settings = await rpc('settings')
    update(await rpc('state'))
    initialPanels()
    if (!settings.initialSelection && !settings.initialSite) restoreLocation().catch(fault)
    connectWindow()
    if (settings.initialSite) {
      const site = settings.remotes.find((x) => x.id === settings.initialSite)
      if (site) await openSite(site, null, true).catch(fault)
    } else if (settings.initialSelection) {
      const ref = settings.initialSelection
      await locateFile({ rel: ref.rel, line: ref.start })
      await openSource(ref.rel, ref.start, ref).catch(fault)
    } else if (!settings.ready || fragment.includes('setup')) config()
    else enter('')
  }
  init().catch((e) => {
    $('intro').innerHTML =
      '<div class="welcome">' + logo + '<h2>Coder</h2>' + hint(e.message, 'alert') + '</div>'
  })
})()
