'use strict'
const path = require('node:path')
const fs = require('node:fs')
const os = require('node:os')
const { Worker, isMainThread, parentPort, workerData } = require('node:worker_threads')
const { sha, normal, parallelList, storage, check, json, atomic } = require('./core.cjs')
const engineId = sha(fs.readFileSync(__filename)).slice(0, 14)
const fnKinds = {
  cpp: ['function_definition'],
  python: ['function_definition'],
  rust: ['function_item'],
  javascript: [
    'function_declaration',
    'generator_function_declaration',
    'method_definition',
    'arrow_function',
    'function_expression',
  ],
  go: ['method_declaration', 'function_declaration'],
  java: ['method_declaration', 'constructor_declaration'],
  'c-sharp': ['method_declaration', 'local_function_statement', 'constructor_declaration'],
}
fnKinds.typescript = fnKinds.tsx = fnKinds.javascript
const loopKinds = [
  'for_statement',
  'while_statement',
  'for_range_loop',
  'for_in_statement',
  'do_statement',
  'for_expression',
  'while_expression',
  'loop_expression',
  'enhanced_for_statement',
  'foreach_statement',
]
const siteKinds = [
  'call_expression',
  'call',
  'new_expression',
  'method_invocation',
  'invocation_expression',
  'object_creation_expression',
  'macro_invocation',
]
const signals = [
  [
    '同步',
    /^(?:cuda(?:Device|Stream|Event)Synchronize|synchronize|sync_all|wait|join|lock|pthread_mutex_lock|ggml_barrier|__syncthreads|barrier|atomic\w*)$/i,
  ],
  [
    '拷贝',
    /^(?:cudaMemcpy\w*|memcpy|memmove|copy_from_slice|copyWithin|clone|deepcopy|to_vec|toArray|copyOf|copy_)\b/,
  ],
  [
    '分配',
    /^(?:cudaMalloc\w*|cudaFree\w*|malloc|calloc|realloc|free|new|make_shared|make_unique|alloc|allocate|Box|empty|zeros|resize|reserve|strdup)$/i,
  ],
  [
    '检索或排序',
    /^(?:find|findIndex|indexOf|contains|includes|sort|sorted|stable_sort|qsort|argsort|count|linear_search)$/,
  ],
  [
    'I/O',
    /^(?:printf|fprintf|read|write|open|readFileSync|writeFileSync|fsync|print|fetch|query|execute|fread|fwrite)$/,
  ],
]
const blanks = (s) => s.replace(/[^\n]/g, ' ')
function cleanCuda(text) {
  // Hide CUDA qualifiers, preserving UTF-16 offsets and all line breaks.
  return text
    .replace(/\b__(?:global|host|device|forceinline|restrict|shared|constant|noinline|managed)__\b/g, blanks)
    .replace(/__launch_bounds__\s*\([^\n]*/g, (s) => {
      let depth = 0
      for (let i = s.indexOf('('); i < s.length; i++) {
        if (s[i] === '(') depth++
        if (s[i] === ')' && --depth === 0) return blanks(s.slice(0, i + 1)) + s.slice(i + 1)
      }
      return s
    })
}
function fnName(n, lang) {
  let name = n.childForFieldName('name')
  if (!name && lang === 'cpp') {
    name = n.childForFieldName('declarator')
    for (let i = 0; i < 10 && name; i++) {
      const next =
        name.childForFieldName('declarator') ||
        (name.type === 'template_function' && name.childForFieldName('name'))
      if (!next) break
      name = next
    }
  }
  if (!name && ['arrow_function', 'function_expression'].includes(n.type)) {
    const p = n.parent
    name = p?.childForFieldName('name') || p?.childForFieldName('left') || p?.childForFieldName('key')
  }
  if (!name || name.endIndex - name.startIndex > 320) return null
  const value = name.text.trim().replace(/\s*::\s*/g, '::')
  if (!value || /[{}()\n;=]/.test(value) || value.startsWith('__launch_bounds__')) return null
  return {
    symbol: value.split('::').at(-1).split('.').at(-1),
    qualified: value,
    line: name.startPosition.row + 1,
  }
}
function callName(n) {
  if (n.type === 'new_expression' || n.type === 'object_creation_expression') return 'new'
  let f = n.childForFieldName('function') || n.childForFieldName('name') || n.childForFieldName('macro')
  if (!f || f.endIndex - f.startIndex > 200) return ''
  return (
    (f.text
      .trim()
      .replace(/<[^<>]*>$/, '')
      .match(/[\w$]+$/) || [])[0] || ''
  )
}
function facts(n) {
  const loops = n.descendantsOfType(loopKinds)
  const stack = [],
    ranges = []
  let nested = 0,
    deep = 0
  for (const x of loops) {
    while (stack.length && stack.at(-1) <= x.startIndex) stack.pop()
    stack.push(x.endIndex)
    ranges.push([x.startIndex, x.endIndex, stack.length])
    if (stack.length > nested) {
      nested = stack.length
      deep = x.startPosition.row + 1
    }
  }
  const risk = [],
    keys = new Set()
  if (loops.length)
    for (const site of n.descendantsOfType(siteKinds)) {
      const word = callName(site)
      if (!word) continue
      const group = signals.find(([, re]) => re.test(word))
      if (!group) continue
      let depth = 0
      for (const [a, b, l] of ranges) {
        if (a > site.startIndex) break
        if (site.startIndex < b) depth = Math.max(depth, l)
      }
      const ln = site.startPosition.row + 1
      if (depth && !keys.has(word + ':' + ln)) {
        risk.push({ kind: group[0], name: word, line: ln, depth })
        keys.add(word + ':' + ln)
      }
    }
  return {
    loops: loops.length,
    nested,
    deep,
    risk: risk.sort((a, b) => b.depth - a.depth || a.line - b.line).slice(0, 12),
  }
}
async function parseFiles(files) {
  const ts = require('@vscode/tree-sitter-wasm')
  await ts.Parser.init()
  const grammars = new Map(),
    p = new ts.Parser()
  const output = []
  for (const file of files) {
    try {
      if (!grammars.has(file.lang)) {
        const lang = await ts.Language.load(
          path.join(
            path.dirname(require.resolve('@vscode/tree-sitter-wasm')),
            'tree-sitter-' + file.lang + '.wasm'
          )
        )
        grammars.set(file.lang, lang)
      }
      p.setLanguage(grammars.get(file.lang))
      const src = normal(fs.readFileSync(file.full))
      check(sha(src) === file.hash, '扫描期间内容发生变化')
      const input = file.cuda ? cleanCuda(src) : src
      const tree = p.parse(input)
      check(tree, '无法解析文件')
      const fns = []
      let unknown = 0
      try {
        for (const n of tree.rootNode.descendantsOfType(fnKinds[file.lang])) {
          const name = fnName(n, file.lang)
          if (!name) {
            unknown++
            continue
          }
          const start = n.startPosition.row + 1,
            end = n.endPosition.row + 1
          const body = src.slice(n.startIndex, n.endIndex)
          if (!body || start > end || name.line < start || name.line > end) {
            unknown++
            continue
          }
          const cuda =
            file.cuda &&
            /\b__global__\b/.test(
              src
                .slice(Math.max(0, n.startIndex - 180), n.startIndex + Math.min(body.length, 140))
                .split(/[;}]/)
                .at(-1) || ''
            )
          // Use the original line of the identifier too, since function qualifiers are masked.
          let globalFlag = cuda
          if (file.cuda) {
            const before = src.lastIndexOf('\n', n.startIndex - 1) + 1
            const decl = src.slice(before, n.childForFieldName('body')?.startIndex ?? n.startIndex + 128)
            globalFlag = /\b__global__\b/.test(decl) || (cuda && !/\b__device__\b/.test(decl))
          }
          fns.push({
            ...name,
            start,
            end,
            cuda: !!globalFlag,
            recovered: n.hasError,
            code: sha(body).slice(0, 24),
            ...facts(n),
          })
        }
      } finally {
        tree.delete()
      }
      output.push({ k: file.k, fns, unknown })
    } catch (e) {
      output.push({ k: file.k, error: e.message.slice(0, 120) })
    }
  }
  p.delete()
  return output
}
if (!isMainThread && workerData?.focusIndex) {
  parseFiles(workerData.files)
    .then((items) => parentPort.postMessage(items))
    .catch((e) => {
      throw e
    })
}
function task(files) {
  return new Promise((resolve, reject) => {
    const w = new Worker(__filename, { workerData: { focusIndex: true, files } })
    w.once('message', resolve)
    w.once('error', reject)
    w.once('exit', (code) => {
      if (code) reject(new Error('语法解析线程退出 ' + code))
    })
  })
}
async function build(root, opt = {}, base = null) {
  const inv = await parallelList(root, opt.all)
  const file = path.join(
    storage(),
    'index',
    engineId + '-' + sha(root + '|' + !!opt.all).slice(0, 24) + '.json'
  )
  const cache = new Map()
  if (!opt.fresh && fs.existsSync(file)) {
    try {
      for (const x of json(file).entries) if (!x.error) cache.set(x.k, x)
    } catch {}
  }
  if (base) for (const [k, v] of base.cache) if (!v.error) cache.set(k, v)
  const todo = new Map()
  for (const f of inv.files) {
    const cuda = /\.(?:cu|cuh|hip)$/i.test(f.rel)
    f.k = f.lang + (cuda ? '-cuda' : '') + '-' + f.hash
    if (!cache.has(f.k)) todo.set(f.k, { ...f, cuda, full: path.join(root, f.rel) })
  }
  const threads = Math.min(opt.jobs || Math.min(6, os.availableParallelism()), Math.max(1, todo.size))
  if (todo.size) {
    const groups = Array.from({ length: threads }, () => [])
    let i = 0
    for (const f of [...todo.values()].sort((a, b) => b.bytes - a.bytes)) groups[i++ % threads].push(f)
    const sets = await Promise.all(groups.map(task))
    for (const set of sets) for (const item of set) cache.set(item.k, item)
  }
  const entries = new Set(),
    fns = [],
    errors = []
  let unknown = 0
  for (const f of inv.files) {
    const item = cache.get(f.k)
    if (!item || item.error) {
      errors.push(f.rel)
      continue
    }
    entries.add(item)
    unknown += item.unknown
    for (const fn of item.fns)
      fns.push({ ...fn, file: f.rel, hash: f.hash, id: f.rel + ':' + fn.line + ':' + fn.symbol })
  }
  if (todo.size || !fs.existsSync(file)) atomic(file, JSON.stringify({ entries: [...entries] }))
  const summary = {
    digest: inv.digest,
    files: inv.files.length,
    lines: inv.files.reduce((n, f) => n + f.lines, 0),
    definitions: fns.length,
    unidentified: unknown,
    recovered: fns.filter((f) => f.recovered).length,
    skipped: inv.skips,
    parseErrors: errors.length,
    errorExamples: [...inv.warnings, ...errors].slice(0, 8),
    inventory: inv.policy,
    all: !!opt.all,
  }
  check(fns.length > 0, '没有解析出具名函数，无法给出函数级候选。')
  return { root, files: inv.files, fns, summary, cache, parsed: todo.size }
}
module.exports = { build, parseFiles, cleanCuda }
