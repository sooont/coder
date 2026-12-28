'use strict'
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { createHash, randomUUID } = require('node:crypto')
const { spawnSync } = require('node:child_process')

const sha = (value) => createHash('sha256').update(value).digest('hex')
const slash = (s) => s.replace(/\\/g, '/')
const real = (file) => fs.realpathSync.native(path.resolve(file))
const key = (s) => (process.platform === 'win32' ? s.toLowerCase() : s)
const storage = () =>
  process.env.CODER_FOCUS_HOME || path.join(os.homedir(), '.local', 'share', 'coder', 'focus-data')
const reportDir = (root) => path.join(storage(), 'reports', sha(key(real(root))).slice(0, 24))
const countLines = (s) => (s ? (s.match(/\n/g) || []).length + (s.endsWith('\n') ? 0 : 1) : 0)
const normal = (b) => (typeof b === 'string' ? b : b.toString('utf8')).replace(/\r\n?/g, '\n')
function check(ok, msg) {
  if (!ok) throw new Error(msg)
}
function safeRel(p) {
  return (
    typeof p === 'string' &&
    p.length > 0 &&
    !/[\x00-\x1f:*?"<>|]/.test(p) &&
    !slash(p)
      .split('/')
      .some((x) => x === '' || x === '.' || x === '..')
  )
}
function inside(base, file) {
  const sub = path.relative(base, file)
  return sub && !path.isAbsolute(sub) && sub !== '..' && !sub.startsWith('..' + path.sep)
}
function sourcePath(root, relative) {
  check(safeRel(relative), '非法源码路径')
  const file = real(path.join(root, relative))
  check(inside(root, file), '源码路径越界')
  return file
}
function atomic(file, body) {
  fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 })
  const tmp = file + '.' + randomUUID() + '.tmp'
  fs.writeFileSync(tmp, body, { mode: 0o600, flag: 'wx' })
  try {
    fs.renameSync(tmp, file)
  } catch (e) {
    try {
      fs.unlinkSync(tmp)
    } catch {}
    throw e
  }
}
function json(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\ufeff/, ''))
}
const ext = {}
for (const [lang, suffixes] of Object.entries({
  cpp: 'c h cc hh cxx hxx cpp hpp inc inl ipp cu cuh hip',
  python: 'py pyw',
  rust: 'rs',
  go: 'go',
  javascript: 'js cjs mjs jsx',
  typescript: 'ts cts mts',
  tsx: 'tsx',
  java: 'java',
  'c-sharp': 'cs',
}))
  for (const x of suffixes.split(' ')) ext['.' + x] = lang
const skipDir =
  /^(?:\.git|\.svn|\.hg|\.venv|venv|env|\.tox|__pycache__|\.next|\.nuxt|\.cache|\.gradle|node_modules|bower_components|vendors?|third[-_]?party|external|deps|_deps|build|build[-_].*|cmake-build.*|target|out|dist|coverage|generated|gen|bazel-.*|bin|obj|tests?|testing|__tests__|benches|benchmarks?|examples?|fixtures?|\.triad)$/i
const skipName =
  /(?:\.min\.[cm]?js|\.d\.[mc]?ts|\.pb\.(cc|h)|\.g\.cs|_pb2\.py|\.generated\.\w+|_test\.go|[._-](?:test|spec)\.[^./]+|^test_.*\.py)$/i
const ignoreSensitive = /(^|\/)(?:\.env(?:\.|$)|\.ssh(?:\/|$)|\.aws(?:\/|$)|\.gnupg(?:\/|$)|\.kube(?:\/|$))/i
function language(name) {
  return ext[path.extname(name).toLowerCase()]
}
function eligible(rel, all) {
  return (
    safeRel(rel) &&
    !ignoreSensitive.test(rel) &&
    language(rel) &&
    !rel
      .split('/')
      .slice(0, -1)
      .some((x) => (all ? /^(?:\.git|node_modules|\.venv|__pycache__)$/i.test(x) : skipDir.test(x))) &&
    (all || !skipName.test(path.basename(rel)))
  )
}
function inventory(root, all = false) {
  const skips = { oversize: 0, binary: 0, symlinks: 0, excluded: 0, readError: 0 }
  let policy = 'filesystem'
  const chosen = new Set()
  function consider(rel) {
    if (!eligible(rel, all)) {
      skips.excluded++
      return
    }
    chosen.add(rel)
  }
  // Git's own exclusions are authoritative for local build products. Never initialize or write a repo.
  if (fs.existsSync(path.join(root, '.git'))) {
    const git = spawnSync(
      'git',
      [
        '--no-optional-locks',
        '-c',
        'core.fsmonitor=false',
        '-C',
        root,
        'ls-files',
        '--cached',
        '--others',
        '--exclude-standard',
        '-z',
      ],
      { maxBuffer: 100 * 1024 * 1024, windowsHide: true }
    )
    if (git.status === 0) {
      policy = 'git'
      for (const f of git.stdout.toString('utf8').split('\0')) if (f) consider(f)
    } else throw new Error('无法读取 Git 文件清单，停止分析以免误入忽略目录。')
  }
  if (policy !== 'git') {
    function walk(dir, prefix) {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const rel = prefix + e.name
        if (e.isSymbolicLink()) {
          skips.symlinks++
          continue
        }
        if (e.isDirectory()) {
          if (
            ignoreSensitive.test(rel + '/') ||
            (all ? /^(?:\.git|node_modules|\.venv|__pycache__)$/i.test(e.name) : skipDir.test(e.name))
          ) {
            skips.excluded++
            continue
          }
          walk(path.join(dir, e.name), rel + '/')
        } else if (e.isFile()) consider(rel)
      }
    }
    walk(root, '')
  }
  return { skips, policy, paths: [...chosen].sort() }
}
function hashFiles(root, paths) {
  const files = [],
    warnings = []
  const skips = { oversize: 0, binary: 0, symlinks: 0, readError: 0 }
  for (const rel of paths) {
    const file = path.join(root, rel)
    try {
      const st = fs.lstatSync(file)
      if (!st.isFile() || st.isSymbolicLink() || !inside(root, real(file))) {
        skips.symlinks++
        continue
      }
      if (st.size > 8 * 1024 * 1024) {
        skips.oversize++
        continue
      }
      const bytes = fs.readFileSync(file)
      if (bytes.includes(0)) {
        skips.binary++
        continue
      }
      const src = normal(bytes),
        lines = countLines(src)
      if (lines) files.push({ rel, lang: language(rel), hash: sha(src), lines, bytes: st.size })
    } catch {
      skips.readError++
      if (warnings.length < 10) warnings.push(rel)
    }
  }
  return { files, warnings, skips }
}
function summarize({ skips, policy }, chunks) {
  const files = chunks.flatMap((part) => part.files)
  const warnings = chunks.flatMap((part) => part.warnings).slice(0, 10)
  for (const part of chunks) for (const [kind, n] of Object.entries(part.skips)) skips[kind] += n
  check(files.length > 0, '没有可分析的源文件。请指定项目根目录，或用 --all 纳入示例和测试目录。')
  const digest = sha(JSON.stringify(files.map((f) => [f.rel, f.hash])))
  return { files, digest, skips, warnings, policy }
}
function list(root, all = false) {
  const inv = inventory(root, all)
  return summarize(inv, [hashFiles(root, inv.paths)])
}
// Keep the same content hashes and lexical order as list(). Cold Windows reads
// can otherwise stall the UI for tens of seconds on a large tree.
async function parallelList(root, all = false, workers = os.availableParallelism()) {
  const inv = inventory(root, all)
  const n = Math.min(6, workers, os.availableParallelism(), Math.ceil(inv.paths.length / 350))
  if (n < 2) return summarize(inv, [hashFiles(root, inv.paths)])
  const { Worker } = require('node:worker_threads')
  const stride = Math.ceil(inv.paths.length / n)
  const jobs = []
  for (let i = 0; i < inv.paths.length; i += stride) {
    jobs.push(
      new Promise((resolve, reject) => {
        const worker = new Worker(path.join(__dirname, 'hash-worker.cjs'), {
          workerData: { root, paths: inv.paths.slice(i, i + stride) },
        })
        worker.once('message', resolve)
        worker.once('error', reject)
        worker.once('exit', (code) => {
          if (code !== 0) reject(new Error('读取源码的进程意外退出。'))
        })
      })
    )
  }
  return summarize(inv, await Promise.all(jobs))
}
module.exports = {
  sha,
  slash,
  real,
  key,
  storage,
  reportDir,
  normal,
  countLines,
  check,
  inside,
  safeRel,
  sourcePath,
  atomic,
  json,
  list,
  parallelList,
  hashFiles,
}
