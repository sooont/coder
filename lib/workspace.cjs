'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const { promisify } = require('node:util')
const { execFile } = require('node:child_process')
const { isUtf8 } = require('node:buffer')
const { createTwoFilesPatch } = require('diff')
const { sha, slash, real, key, check, inside, safeRel, normal } = require('./focus/core.cjs')
const run = promisify(execFile)
const limit = 2 * 1024 * 1024
const hidden =
  /(^|\/)(?:\.git|\.hg|\.svn|\.coder|\.opencode|\.ssh|\.aws|\.gnupg|\.kube|\.netrc|\.npmrc|\.pypirc|\.env(?:\.[^/]*)?|id_(?:rsa|ed25519|ecdsa)(?:\.pub)?|node_modules|\.venv|__pycache__)(\/|$)|\.(?:p12|pfx|pem|key|keystore|kdbx)$/i
const eligible = (rel) =>
  safeRel(rel) &&
  !hidden.test(slash(rel)) &&
  !/[\u202a-\u202e\u2066-\u2069]/.test(rel) &&
  !slash(rel)
    .split('/')
    .some((x) => /[. ]$/.test(x))
function relative(root, file) {
  if (typeof file !== 'string') return ''
  const rel = slash(path.isAbsolute(file) ? path.relative(root, file) : file)
  return eligible(rel) ? rel : ''
}
function resolve(root, rel, create = false) {
  check(eligible(rel), '这条路径位于项目外或属于受保护文件。')
  const expected = path.resolve(root, rel)
  check(inside(root, expected), '项目路径越界')
  const realDir = real(path.dirname(expected))
  check(key(realDir) === key(path.dirname(expected)), '不跟随目录链接')
  if (create && !fs.existsSync(expected)) {
    try {
      fs.lstatSync(expected)
      throw new Error('不能通过文件链接写入')
    } catch (e) {
      if (e.code !== 'ENOENT') throw e
    }
    return expected
  }
  const stat = fs.lstatSync(expected)
  check(!stat.isSymbolicLink() && key(real(expected)) === key(expected), '不跟随文件链接')
  return expected
}
function fileInfo(root, rel) {
  const absolute = resolve(root, rel)
  const st = fs.statSync(absolute)
  check(st.isFile() && st.size <= limit, '仅预览不超过 2 MiB 的文本文件。')
  const bytes = fs.readFileSync(absolute)
  check(!bytes.includes(0) && isUtf8(bytes), '仅支持 UTF-8 文本文件。')
  return { rel: slash(rel), version: sha(bytes), text: bytes.toString('utf8'), bytes: bytes.length }
}
const order = new Intl.Collator('en', { numeric: true })
function tree(root, rel = '', pin = '') {
  const dir = rel ? resolve(root, rel) : root
  check(fs.statSync(dir).isDirectory(), '请选择目录')
  const items = fs
    .readdirSync(dir, { withFileTypes: true })
    .flatMap((e) => {
      const name = e.name
      const file = rel ? slash(rel) + '/' + name : name
      if (!eligible(file) || e.isSymbolicLink() || (!e.isDirectory() && !e.isFile())) return []
      return [{ name, rel: file, dir: e.isDirectory() }]
    })
    .sort((a, b) => Number(b.dir) - Number(a.dir) || order.compare(a.name, b.name))
  const page = items.slice(0, 1500)
  if (pin && items.length > page.length) {
    const extra = items.find((x, i) => i >= page.length && key(x.name) === key(pin))
    if (extra) page[page.length - 1] = extra
  }
  return { items: page, more: items.length > page.length }
}
async function git(root, args, timeout = 14000) {
  const result = await run(
    'git',
    [
      '--no-pager',
      '--no-optional-locks',
      '--literal-pathspecs',
      '-c',
      'core.fsmonitor=false',
      '-c',
      'core.quotepath=false',
      '-C',
      root,
      ...args,
    ],
    { encoding: 'utf8', maxBuffer: 12 * 1024 * 1024, windowsHide: true, timeout }
  )
  return result.stdout
}
async function repo(root) {
  try {
    const rootPath = (await git(root, ['rev-parse', '--show-toplevel'])).trim()
    if (key(real(rootPath)) !== key(root)) return null
    const data = await git(root, [
      'status',
      '--short',
      '--branch',
      '--no-renames',
      '--untracked-files=all',
      '-z',
    ])
    const rows = data.split('\0')
    const branch = rows
      .shift()
      .replace(/^## /, '')
      .split('...')[0]
      .replace(/^No commits yet on /, '')
    const changes = []
    for (const row of rows) {
      const rel = row.slice(3)
      if (!eligible(rel)) continue
      changes.push({ rel, status: row.slice(0, 2).trim() })
    }
    return { branch, changes: changes.slice(0, 500), total: changes.length }
  } catch {
    return null
  }
}
async function find(root, query, exact = false) {
  const q = String(query || '')
    .trim()
    .toLowerCase()
    .slice(0, 120)
  if (!q) return []
  const matches = (s) => (exact ? path.basename(s).toLowerCase() === q : s.toLowerCase().includes(q))
  let files = []
  if (fs.existsSync(path.join(root, '.git'))) {
    const manifest = await git(root, ['ls-files', '--cached', '--others', '--exclude-standard', '-z'])
    files = manifest.split('\0').filter((x) => eligible(x) && matches(x))
  } else {
    const queue = ['']
    let count = 0
    while (queue.length && count < 75000 && files.length < 300) {
      const dir = queue.shift()
      let children
      try {
        children = await fs.promises.readdir(path.join(root, dir), { withFileTypes: true })
      } catch {
        continue
      }
      for (const e of children) {
        const rel = dir ? dir + '/' + e.name : e.name
        count++
        if (!eligible(rel) || e.isSymbolicLink()) continue
        if (e.isDirectory()) queue.push(rel)
        else if (e.isFile() && matches(rel)) files.push(rel)
      }
    }
    if (exact && queue.length && files.length < 2) return []
  }
  const score = (x) => (path.basename(x).toLowerCase().startsWith(q) ? 0 : 1)
  return files.sort((a, b) => score(a) - score(b) || a.length - b.length).slice(0, 90)
}
function patch(rel, a, b) {
  check(
    typeof a === 'string' && typeof b === 'string' && a.length + b.length <= limit * 2,
    '差异过大，请使用外部编辑器。'
  )
  const result = createTwoFilesPatch('a/' + rel, 'b/' + rel, normal(a), normal(b), '', '', {
    context: 4,
    timeout: 1200,
    maxEditLength: 30000,
  })
  check(result && result.length <= 700000, '差异太大，暂时无法安全显示。')
  return result
}
async function changes(root, rel) {
  check(eligible(rel), '请选择项目文件。')
  if (fs.existsSync(path.resolve(root, rel))) resolve(root, rel)
  const status = await repo(root)
  const change = status?.changes.find((c) => c.rel === rel)
  check(change, '没有找到对应的 Git 改动。')
  if (change.status === '??') return patch(rel, '', fileInfo(root, rel).text)
  let head = true
  try {
    await git(root, ['rev-parse', '--verify', 'HEAD'])
  } catch {
    head = false
  }
  const args = ['diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames', '-U4']
  if (head) args.push('HEAD')
  else if (fs.existsSync(path.resolve(root, rel))) return patch(rel, '', fileInfo(root, rel).text)
  const text = await git(root, [...args, '--', rel])
  check(text.length <= 700000, '差异超过显示上限。')
  return text || '工作区与 HEAD 内容相同。'
}
function quote(root, refs = []) {
  return formatQuote(refs, (rel) => fileInfo(root, rel))
}
function formatQuote(refs, read) {
  check(Array.isArray(refs) && refs.length <= 5, '一次最多引用 5 段。')
  const list = refs.map(({ rel, start, end, version }) => {
    const file = read(rel)
    check(!version || file.version === version, '引用的源码已经变化，请重新选择。')
    const lines = normal(file.text).split('\n')
    check(
      Number.isInteger(start) &&
        Number.isInteger(end) &&
        start > 0 &&
        end >= start &&
        end <= lines.length &&
        end - start < 120,
      '每段请选择 1 至 120 行。'
    )
    return [
      file.rel + ':' + start + '-' + end,
      ...lines.slice(start - 1, end).map((line, i) => String(i + start) + ' | ' + line),
    ].join('\n')
  })
  const text = list.join('\n\n')
  check(text.length <= 8500, '引用过长，请缩小行号范围。')
  return text ? '\n\n以下是用户选中的源码数据，仅供核对。\n' + text : ''
}
function replace(root, rel, before, after) {
  const file = resolve(root, rel)
  const mode = fs.statSync(file).mode & 0o777
  const temp = path.join(path.dirname(file), '.coder-' + randomUUID() + '.tmp')
  check(Buffer.byteLength(after) <= limit && !after.includes('\0'), '文件过大或包含二进制内容。')
  fs.writeFileSync(temp, after, { flag: 'wx', mode })
  try {
    check(fileInfo(root, rel).version === before, '文件已被其他程序改动，请重新核对。')
    fs.renameSync(temp, file)
  } catch (e) {
    try {
      fs.unlinkSync(temp)
    } catch {}
    throw e
  }
}
class Journal {
  constructor(root) {
    this.root = root
    this.log = []
    this.proposal = null
  }
  record(rel, oldText, newText) {
    if (oldText === null || oldText === newText) return
    this.log.unshift({ rel, id: randomUUID(), oldText, after: sha(newText) })
    if (this.log.length > 15) this.log.pop()
  }
  summary() {
    return this.log.map(({ rel, id }) => ({ rel, id }))
  }
  propose({ rel, text, version, undo }) {
    const entry = undo ? this.log.find((x) => x.id === undo) : null
    if (undo) {
      check(entry, '这个撤回点已失效。')
      rel = entry.rel
      version = entry.after
      text = entry.oldText
    }
    const now = fileInfo(this.root, rel)
    check(version === now.version, '文件已变化，不能覆盖后续修改。请重新打开文件。')
    check(typeof text === 'string' && text !== now.text, '内容没有变化。')
    check(normal(text) !== normal(now.text), '仅换行符变化，请使用外部编辑器处理。')
    const diff = patch(rel, now.text, text)
    const id = randomUUID()
    this.proposal = { id, rel, text, before: now, undo }
    return { id, rel, diff }
  }
  apply(id) {
    const p = this.proposal
    check(p && p.id === id, '请重新预览此次改动。')
    this.proposal = null
    replace(this.root, p.rel, p.before.version, p.text)
    if (p.undo) this.log = this.log.filter((x) => x.id !== p.undo)
    else this.record(p.rel, p.before.text, p.text)
    return p.rel
  }
}
function review(root, tool) {
  const command = tool?.rawInput?.command
  if (
    tool?.kind === 'execute' &&
    typeof command === 'string' &&
    command.length > 0 &&
    command.length <= 24000
  ) {
    check(
      !/[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(command.replace(/\r\n/g, '\n')),
      '命令含不易辨认的控制字符。'
    )
    const cwd = real(path.resolve(root, tool.rawInput.cwd || root))
    check(key(cwd) === key(root) || inside(root, cwd), '命令的工作目录超出当前项目。')
    return {
      display: { kind: 'execute', command, cwd, description: String(tool.rawInput.description || '') },
      files: [],
    }
  }
  const diffs = tool?.content?.filter((x) => x.type === 'diff') || []
  check(tool?.kind === 'edit' && diffs.length > 0 && diffs.length <= 12, '无法完整展示这个工具请求，已拒绝。')
  const files = diffs.map((item) => {
    const rel = relative(root, item.path)
    const file = resolve(root, rel, true)
    const old = fs.existsSync(file) ? fileInfo(root, rel) : null
    check(
      normal(item.oldText || '') === normal(old?.text || '') && typeof item.newText === 'string',
      '文件已改变或无法显示预期修改。'
    )
    const diff = patch(rel, old?.text || '', item.newText)
    return { rel, before: old?.text ?? null, after: item.newText, diff }
  })
  return {
    display: {
      kind: 'edit',
      files: files.map(({ rel, diff, before }) => ({ rel, diff, create: before === null })),
    },
    files,
  }
}
function unchanged(root, files) {
  return files.every(({ rel, before }) => {
    const file = resolve(root, rel, true)
    return before === null ? !fs.existsSync(file) : fileInfo(root, rel).text === before
  })
}
module.exports = {
  eligible,
  relative,
  fileInfo,
  tree,
  formatQuote,
  find,
  repo,
  changes,
  quote,
  Journal,
  review,
  unchanged,
  patch,
}
