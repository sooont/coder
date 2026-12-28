'use strict'

// Suggestions are edits to a local textarea only. Saving is a separate operation
// that consumes a reviewed, version-bound proposal from the host.
function openAuthor(file, { modal, request, saved, fault, close, effort, origin }) {
  const { icon, esc, diff } = UI
  const $ = (id) => document.getElementById(id)
  const { rel, start, end, version } = file
  const ref = { rel, start, end, version, origin }
  const initial = file.lines.slice(start - 1, end).join('\n')
  const range = (a, b) => 'L' + a + (a === b ? '' : '–' + b)
  const selected = range(start, end)
  const button = (id, text, css = 'btn', key = '') =>
    '<button type="button" id="' +
    id +
    '" class="' +
    css +
    '">' +
    text +
    (key ? '<kbd>' + key + '</kbd>' : '') +
    '</button>'
  const context = (from, to) =>
    file.lines
      .slice(from, to)
      .map(
        (line, i) =>
          '<div><span>' + (from + i + 1) + '</span><code>' + esc(line.slice(0, 240)) + '</code></div>'
      )
      .join('')
  modal(
    (origin ? '本机草稿 · 远程只读 · ' : '我来写 · ') + rel + ' · ' + selected,
    '<div id="write-workspace"><section class="write-main">' +
      '<div class="write-bar">' +
      icon('edit', 16) +
      '<strong>我的草稿</strong><span id="draft-count"></span>' +
      button('draft-undo', '撤销采纳', 'text-btn end', 'Ctrl+Z') +
      '</div>' +
      '<div class="write-context">' +
      context(Math.max(0, start - 3), start - 1) +
      '</div>' +
      '<div class="write-surface"><pre id="draft-numbers" aria-hidden="true"></pre>' +
      '<textarea id="draft-code" aria-label="选区草稿" wrap="off" spellcheck="false"></textarea></div>' +
      '<div class="write-context">' +
      context(end, end + 2) +
      '</div>' +
      '<div class="write-foot">' +
      icon('lock', 14) +
      (origin ? '<span>仅在本机起草，不会写回远程文件 · ' : '<span>只改 ') +
      selected +
      '，灰色上下文只读</span></div></section>' +
      '<section class="write-aside"><div class="write-bar">' +
      icon('spark', 16) +
      '<strong>Coder 建议</strong><span class="end">每次一处 · 最多 6 行</span></div>' +
      '<div id="draft-result" role="status" aria-live="polite"></div>' +
      '<div id="draft-pick" class="write-controls" hidden>' +
      button('draft-accept', '采纳到草稿', 'btn primary', 'Tab') +
      button('draft-refine', '再推敲', 'btn') +
      button('draft-ignore', '忽略', 'btn', 'Esc') +
      '</div>' +
      '<div class="write-ask"><textarea id="draft-goal" rows="2" maxlength="900" spellcheck="false" placeholder="想让 Coder 帮你核对什么？" aria-label="评审重点"></textarea>' +
      '<div class="write-controls">' +
      button('draft-ask', '请 Coder 看看', 'btn', 'Ctrl+Enter') +
      '</div>' +
      '<small>点击后只发送选区草稿、相对路径和问题。模型不能执行命令或写入文件。</small></div></section></div>' +
      '<section id="draft-diff" hidden aria-label="确认选区差异"></section>',
    '<span id="draft-status" role="status"></span>' +
      button('draft-back', '返回草稿') +
      button('draft-cancel', '关闭') +
      button('draft-preview', '预览差异', 'btn primary') +
      button('draft-save', origin ? '复制选区草稿' : '确认写入', 'btn primary'),
    'author'
  )
  const editor = $('draft-code'),
    goal = $('draft-goal'),
    result = $('draft-result')
  const listeners = new AbortController()
  let pending,
    offer,
    undo,
    preview,
    locked = false
  const dirty = () => editor.value !== initial
  function status(message) {
    $('draft-status').textContent = message || (dirty() ? '草稿已改动，尚未保存' : '尚未修改')
  }
  function render() {
    const lines = editor.value.split('\n')
    $('draft-count').textContent = lines.length + ' 行'
    const changed = offer?.change
    $('draft-numbers').innerHTML = lines
      .map((_, i) => {
        const n = start + i
        return changed && n >= changed.from && n <= changed.to ? '<mark>' + n + '</mark>' : n
      })
      .join('\n')
    $('draft-numbers').scrollTop = editor.scrollTop
    $('draft-undo').hidden = !undo || editor.value !== undo.after
    $('draft-pick').hidden = !offer
    $('draft-preview').disabled = locked || !!pending || !dirty()
    $('draft-ask').disabled = locked
    $('draft-ask').innerHTML = pending ? '停止等待' : '请 Coder 看看<kbd>Ctrl+Enter</kbd>'
    $('draft-save').hidden = $('draft-back').hidden = !preview
    $('draft-cancel').hidden = $('draft-preview').hidden = !!preview
    $('write-workspace').hidden = !!preview
    $('draft-diff').hidden = !preview
  }
  function info(text) {
    offer = null
    result.innerHTML = '<p class="draft-hint">' + esc(text) + '</p>'
  }
  function compare(change) {
    const a = Array.from(change.before),
      b = Array.from(change.after)
    let i = 0,
      j = 0
    while (i < a.length && a[i] === b[i]) i++
    while (j < Math.min(a.length, b.length) - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++
    const part = (data) =>
      esc(data.slice(0, i).join('')) +
      '<mark>' +
      esc(data.slice(i, data.length - j).join('')) +
      '</mark>' +
      esc(data.slice(data.length - j).join(''))
    return (
      '<div class="draft-location">' +
      range(change.from, change.to) +
      ' · 建议替换 · 未运行测试</div>' +
      '<pre class="draft-minus">' +
      part(a) +
      '</pre><pre class="draft-plus">' +
      part(b) +
      '</pre>'
    )
  }
  function stop() {
    pending?.abort()
    pending = null
  }
  function dismissOffer() {
    stop()
    info('已忽略，草稿没有变化。可修改后再问。')
    render()
    editor.focus()
  }
  function refine() {
    if (!offer || locked || preview) return
    const { change } = offer
    const location = range(change.from, change.to)
    const previous = change.after.length <= 480 ? change.after : '上一稿过长，请依据原始草稿重新检查。'
    const original = goal.value.trim()
    const context = '\n上次建议（' + location + '，未采纳）\n' + previous + '\n请再核对 '
    if (original.length + context.length <= goal.maxLength) goal.value = original + context
    else if (original.length + 20 <= goal.maxLength) goal.value = original + '\n请再核对 '
    result.querySelector('.draft-location').textContent = location + ' · 上一稿未采纳'
    offer = null
    render()
    status('上一稿未采纳，补充反例后再发送')
    goal.focus()
    goal.setSelectionRange(goal.value.length, goal.value.length)
    goal.scrollTop = goal.scrollHeight
  }
  function changed() {
    if (pending || offer) {
      stop()
      info('草稿已更新。旧建议已失效，请重新核对。')
    }
    if (preview) preview = null
    $('modalError').hidden = true
    render()
    status()
  }
  function accept() {
    if (!offer || locked || preview) return
    const { draft, change } = offer
    if (draft !== editor.value) return changed()
    const lines = draft.split('\n')
    const first = change.from - start
    const at = lines.slice(0, first).reduce((n, s) => n + s.length + 1, 0)
    const oldEnd = at + change.before.length
    if (first < 0 || draft.slice(at, oldEnd) !== change.before) return dismissOffer()
    const scroll = editor.scrollTop
    editor.setRangeText(change.after, at, oldEnd, 'select')
    undo = { before: draft, after: editor.value, at, oldEnd, scroll }
    editor.focus()
    editor.scrollTop = scroll
    info('已采纳到草稿。你可以继续改，或按 Ctrl+Z 撤销。')
    render()
    status('已采纳，尚未写入')
  }
  function undoAccept() {
    if (!undo || locked || preview || editor.value !== undo.after) return
    stop()
    editor.value = undo.before
    editor.setSelectionRange(undo.at, undo.oldEnd)
    editor.focus()
    editor.scrollTop = undo.scroll
    undo = null
    info('已撤销上一次采纳。')
    render()
    status()
  }
  async function ask() {
    if (pending) return dismissOffer()
    if (locked || preview) return
    const draft = editor.value,
      focus = goal.value.trim()
    const ctrl = (pending = new AbortController())
    $('modalError').hidden = true
    offer = null
    result.innerHTML = '<p class="draft-hint"><span class="spin"></span> 正在核对选区，可继续编辑…</p>'
    render()
    try {
      const answer = await request('advise', { ref, draft, focus, effort }, ctrl.signal)
      if (ctrl.signal.aborted || editor.value !== draft || goal.value.trim() !== focus) return
      const { note, change, warning } = answer
      result.innerHTML =
        (change ? compare(change) : '') +
        '<p class="draft-note">' +
        esc(note).replace(/`([^`\n]+)`/g, '<code>$1</code>') +
        '</p>' +
        (warning ? '<p class="draft-warning">' + esc(warning) + '</p>' : '')
      if (change) {
        offer = { draft, change }
        const lineHeight = parseFloat(getComputedStyle(editor).lineHeight)
        const top = (change.from - start) * lineHeight
        const bottom = (change.to - start + 1) * lineHeight + 24
        if (top < editor.scrollTop || bottom > editor.scrollTop + editor.clientHeight)
          editor.scrollTop = Math.max(0, top - editor.clientHeight / 3)
        if (document.activeElement === $('draft-ask') || document.activeElement === goal) editor.focus()
      }
      result.scrollTop = 0
    } catch (e) {
      if (!ctrl.signal.aborted) info(e.message + ' 你的草稿未改动。')
    } finally {
      if (pending === ctrl) {
        pending = null
        render()
      }
    }
  }
  function lock(yes) {
    locked = yes
    editor.readOnly = yes
    for (const id of ['draft-save', 'draft-back', 'draft-cancel']) $(id).disabled = yes
    render()
  }
  async function showDiff() {
    if (locked || pending || !dirty()) return
    const draft = editor.value
    lock(true)
    try {
      const p = await request('authorPreview', { ref, draft })
      if (listeners.signal.aborted || draft !== editor.value) return
      preview = p
      $('draft-diff').innerHTML = diff(p.diff)
      $('modalError').hidden = true
      status(origin ? '只复制改后的选区，远程文件保持不变' : '核对 ' + selected + ' 的差异，尚未写入')
    } catch (e) {
      if (!listeners.signal.aborted) fault(e)
    } finally {
      if (!listeners.signal.aborted) {
        lock(false)
        if (preview) $('draft-back').focus()
      }
    }
  }
  async function save() {
    if (locked || !preview) return
    if (origin) {
      try {
        await navigator.clipboard.writeText(editor.value)
        status('已复制选区草稿，未写入远程文件。')
      } catch {
        fault(new Error('无法访问剪贴板。请返回草稿，在编辑区手动复制。'))
      }
      return
    }
    lock(true)
    try {
      await request('authorSave', { id: preview.id })
      await saved()
    } catch (e) {
      if (!listeners.signal.aborted) {
        lock(false)
        fault(e)
      }
    }
  }
  function keyboard(e) {
    if (e.isComposing || e.keyCode === 229) return
    const ctrl = e.ctrlKey || e.metaKey
    if (ctrl && e.key.toLowerCase() === 's') e.preventDefault()
    if (locked) return
    if (preview) {
      if (e.key === 'Escape') {
        e.preventDefault()
        $('draft-back').click()
      }
      return
    }
    if (e.key === 'Escape' && (offer || pending)) {
      e.preventDefault()
      dismissOffer()
    } else if (ctrl && e.key === 'Enter' && !pending) {
      e.preventDefault()
      ask()
    } else if (ctrl && e.key.toLowerCase() === 's') {
      e.preventDefault()
      showDiff()
    } else if (e.target === editor && e.key === 'Tab' && !e.shiftKey && !ctrl && !e.altKey) {
      e.preventDefault()
      if (e.repeat) return
      if (offer) accept()
      else {
        const a = editor.selectionStart,
          b = editor.selectionEnd
        if (a === b) editor.setRangeText('\t', a, b, 'end')
        else {
          const from = editor.value.lastIndexOf('\n', a - 1) + 1
          const text = editor.value.slice(from, b).replace(/^(?!$)/gm, '\t')
          editor.setRangeText(text, from, b, 'select')
        }
        changed()
      }
    } else if (
      e.target === editor &&
      ctrl &&
      !e.shiftKey &&
      e.key.toLowerCase() === 'z' &&
      undo &&
      editor.value === undo.after
    ) {
      e.preventDefault()
      undoAccept()
    }
  }
  editor.value = initial
  editor.oninput = changed
  editor.onscroll = () => {
    $('draft-numbers').scrollTop = editor.scrollTop
  }
  goal.oninput = () => {
    if (!pending && !offer) return
    stop()
    info('问题已更新，请重新核对。')
    render()
  }
  $('dialog').addEventListener('keydown', keyboard, { signal: listeners.signal })
  $('draft-ask').onclick = ask
  $('draft-accept').onclick = accept
  $('draft-refine').onclick = refine
  $('draft-ignore').onclick = dismissOffer
  $('draft-undo').onclick = undoAccept
  $('draft-cancel').onclick = close
  $('draft-preview').onclick = showDiff
  $('draft-back').onclick = () => {
    preview = null
    render()
    status()
    editor.focus()
  }
  $('draft-save').onclick = save
  info('你来写代码。需要时，请 Coder 核对一个边界条件或一处实现。')
  status()
  render()
  editor.focus()
  editor.setSelectionRange(0, 0)
  return {
    dirty,
    locked: () => locked,
    dispose() {
      stop()
      listeners.abort()
    },
  }
}
