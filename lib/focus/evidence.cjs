'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { check, normal, sourcePath, sha } = require('./core.cjs')
const { select, measured, staticOnly, pct } = require('./rank.cjs')
const { trialLine } = require('./trials.cjs')

const limited = (x, n = 140) =>
  String(x ?? '')
    .replace(/[\x00-\x1f\x7f]/g, ' ')
    .slice(0, n)
const escapeRE = (s) => s.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, '\\$&')
const lineTypes = [
  ['间接寻址', /\b(?:indices|index|ids|row_ids|expert_ids|lookup|offsets)\s*\[/],
  [
    '点积或乘加',
    /\b(?!(?:get|make|select|can)_)(?:[a-z_]\w*dot\w*|dot|fma\w*|__dp4a|mma\w*)\s*(?:<[^;]+>)?\s*\(/i,
  ],
  [
    '同步或原子操作',
    /\b(?:__syncthreads|__syncwarp|cuda\w*Synchronize|atomic\w+|ggml_barrier|pthread_mutex_lock|barrier|synchronize)\s*\(/,
  ],
  ['归约', /\b(?:warp_reduce\w*|reduce_\w+|__shfl\w*)\s*(?:<[^;]+>)?\s*\(/],
  ['内存分配或复制', /\b(?:malloc|realloc|memcpy|memmove|cudaMemcpy\w*|cudaMalloc\w*|clone|deepcopy)\s*\(/],
  ['循环入口', /^\s*(?:for\b|while\b|do\s*\{)/],
]
function checkedLines(root, f) {
  const file = sourcePath(root, f.file),
    source = normal(fs.readFileSync(file))
  check(sha(source) === f.hash, '索引已过期，请重新分析 ' + f.file)
  return source.split('\n')
}
function codeOnly(code) {
  return code.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/g, (s) =>
    s.replace(/[^\n]/g, ' ')
  )
}
function bracesOK(lines, fn) {
  const code = codeOnly(lines.slice(fn.start - 1, fn.end).join('\n'))
  if (!new RegExp('(?:^|\\W)' + escapeRE(fn.symbol) + '\\s*\\(').test(code)) return false
  let depth = 0,
    start = false
  for (const c of code) {
    if (c === '{') {
      depth++
      start = true
    }
    if (c === '}' && --depth < 0) return false
  }
  return start && depth === 0 && code.trimEnd().endsWith('}')
}
function enumTable(db) {
  const header = db.files.find((f) => f.rel === 'ggml/include/ggml.h')
  if (!header) return {}
  const data = normal(fs.readFileSync(sourcePath(db.root, header.rel)))
  if (sha(data) !== header.hash) return {}
  const names = {}
  for (const m of data.matchAll(/^\s*GGML_TYPE_(\w+)\s*=\s*(\d+)\s*,/gm)) names[m[2]] = m[1]
  return names
}
// Only textual cross-checks. They are not sampled PCs or inferred memory transactions.
function crossChecks(f, masked, whole, lines, snippets) {
  if (!f.cuda) return []
  const out = [],
    occupied = new Set(f.anchors.map((a) => a.line))
  function add(line, kind) {
    if (!line || occupied.has(line)) return
    occupied.add(line)
    out.push({ line, kind, code: snippets ? excerpt(lines[line - 1]) : undefined })
  }
  const indirect = f.anchors.find((a) => a.kind === '间接寻址')
  if (indirect) {
    const site = indirect.line - f.start
    const refs = new Set(masked[site].match(/[A-Za-z_]\w*/g) || [])
    let n = 0
    for (let j = site - 1; j >= 0 && n < 3; j--) {
      const decl = masked[j].match(/\b([A-Za-z_]\w*)\s*=\s*(?!=)(.*)/)
      if (decl && refs.has(decl[1]) && /\b(?:threadIdx|blockIdx|blockDim|gridDim)\b/.test(decl[2])) {
        add(f.start + j, '索引来源')
        n++
      }
    }
    const named = masked[site].match(/\b([A-Za-z_]\w*)\s*=(?!=)/)?.[1]
    if (named) {
      const use = new RegExp('\\b' + escapeRE(named) + '\\b')
      for (let j = site + 1; j < masked.length; j++)
        if (use.test(masked[j]) && /[*+\[]/.test(masked[j])) {
          add(f.start + j, '索引的后续使用')
          break
        }
    }
  }
  const sync = f.anchors.find((a) => a.kind === '同步或原子操作')
  if (sync) {
    const site = sync.line - f.start
    for (let j = site - 1; j >= Math.max(0, site - 32); j--) {
      if (/\b\w+\s*\[.*\]\s*=(?!=)/.test(masked[j])) {
        add(f.start + j, '同步前写入')
        break
      }
    }
    for (let j = site + 1; j < Math.min(masked.length, site + 32); j++) {
      if (/=(?!=).*\w+\s*\[.*\]/.test(masked[j])) {
        add(f.start + j, '同步后读取')
        break
      }
    }
  }
  for (let j = masked.length - 1; j >= 0; j--) {
    if (/\b(?:dst\w*|out\w*|result\w*|output\w*)\s*\[.*\]\s*=(?!=)/i.test(masked[j])) {
      add(f.start + j, '写回位置')
      break
    }
  }
  for (const r of f.references.filter((x) => x.launch).slice(0, 2)) {
    for (let j = r.line - 2; j >= Math.max(0, (r.start || r.line) - 1, r.line - 36); j--) {
      if (/\bdim3\s+\w*(?:block|thread)\w*\s*[(={]/i.test(whole[j])) {
        add(j + 1, '启动维度候选')
        break
      }
    }
  }
  // One additional same-file hop to a launch wrapper. Only mark a guard when
  // its opening brace has not closed before the reference on the later line.
  const wrappers = new Set(f.references.filter((x) => x.launch && x.scope !== f.symbol).map((x) => x.scope))
  for (const name of [...wrappers].slice(0, 2)) {
    if (!/^[a-zA-Z_]\w*$/.test(name)) continue
    const call = new RegExp('^\\s*(?:return\\s+)?' + escapeRE(name) + '\\s*(?:<[^;]+>)?\\s*\\(')
    let n = 0
    for (let j = 0; j < whole.length && n < 2; j++) {
      if (!call.test(whole[j])) continue
      let balance = 0
      for (let k = j - 1; k >= Math.max(0, j - 32); k--) {
        for (const ch of whole[k].split('').reverse()) {
          if (ch === '}') balance++
          if (ch === '{') balance--
        }
        if (balance < 0 && /^\s*if\s*\(.*\)\s*\{/.test(whole[k])) {
          add(k + 1, '上层调用条件候选')
          n++
          break
        }
      }
    }
  }
  return out.sort((a, b) => a.line - b.line)
}
function excerpt(s) {
  const line = s?.trim()
  if (
    !line ||
    /(?:[a-z_-]*token|secret|api_key|password|authorization)\s*[:=]\s*["']?[a-z0-9_\/+=.-]{6,}|private key|sk-[a-z0-9_-]{16,}/i.test(
      line
    )
  )
    return undefined
  return line.slice(0, 155)
}
function rationale(f) {
  const tagged = new Set(f.anchors.map((a) => a.kind))
  if (f.share == null)
    return [
      '这里有可核对的代码结构。执行次数、真实输入规模和耗时都未确认。',
      '先在代表性请求上采样，若该函数未进入热点列表便不动它。',
    ]
  if (tagged.has('同步或原子操作'))
    return [
      '能否减少同步或共享写入，同时保证所有线程可见的结果不变？',
      '固定输入与并发，在对照版本中只改协作粒度。先验输出，再测等待、吞吐和尾延迟。',
    ]
  if (tagged.has('间接寻址'))
    return [
      '索引分布会不会让同一批次反复读取相同数据？重排可能改变输出顺序。',
      '保持总工作量和结果不变，对照集中与分散索引，记录耗时、内存流量及重排代价。',
    ]
  if (tagged.has('内存分配或复制'))
    return [
      '复制或分配是否能移出循环？需要确认别名、所有权和生命周期。',
      '比较复用前后的分配量与总耗时，复核并发写入及结果。',
    ]
  if (f.cuda && tagged.has('归约'))
    return [
      '改变归约或数据布局会影响并行度与数值误差。哪一种形状占主导？',
      '固定输入、精度和批宽，按形状对比内核时长、误差与端到端吞吐。',
    ]
  if (f.cuda)
    return [
      '调用次数与单次代价哪个更值得查？相邻操作能否合并取决于数据依赖。',
      '先按形状细分，保留同样输入及输出契约，分别检查设备时间、空隙和请求延迟。',
    ]
  return [
    '应改算法、调用频率还是数据表示？先确认业务语义和主要调用方。',
    '用固定代表性输入做单变量对照，先比对结果，再对照耗时中位数、P95 与总吞吐。',
  ]
}
function enrich(f, db, source, ctx) {
  if (ctx.cache.has(f.id)) return ctx.cache.get(f.id)
  const lines = checkedLines(db.root, f),
    anchors = [],
    found = new Set()
  const focus = (line, kind) => {
    if (!line || line < f.start || line > f.end || found.has(line)) return
    found.add(line)
    const code = ctx.snippets ? excerpt(lines[line - 1]) : undefined
    anchors.push({ line, kind, code })
  }
  for (const a of f.observedLines.slice(0, 2)) focus(a.line, '采样行')
  for (const a of f.risk.slice(0, 2)) focus(a.line, '循环内' + a.kind)
  const masked = codeOnly(lines.slice(f.start - 1, f.end).join('\n')).split('\n')
  for (const [kind, re] of lineTypes) {
    let i = masked.findIndex((x) => re.test(x))
    if (kind === '循环入口' && f.deep) {
      const related = masked.findIndex((x) => lineTypes[1][1].test(x))
      if (related >= 0)
        for (let j = related - 1; j >= 0; j--)
          if (re.test(masked[j])) {
            i = j
            break
          }
    }
    if (i !== -1 && anchors.length < 5) focus(f.start + i, kind)
  }
  if (anchors.length < 4) focus(f.deep, '内层循环')
  if (!anchors.length) focus(f.line, '函数定义')
  f.anchors = anchors.sort((a, b) => a.line - b.line)
  f.rangeChecked = f.cuda ? bracesOK(lines, f) : null
  const siblingFns = db.fns.filter((x) => x.file === f.file)
  f.references = []
  const findCall = new RegExp('(?:^|[^\\w$])' + escapeRE(f.symbol) + '\\s*(?:\\(|<<<|<[^=])')
  const whole = codeOnly(lines.join('\n')).split('\n')
  for (const [i, line] of whole.entries()) {
    const no = i + 1
    if ((no >= f.start && no <= f.end) || !findCall.test(line)) continue
    const outer = siblingFns
      .filter((s) => s.start <= no && s.end >= no)
      .sort((a, b) => a.end - a.start - (b.end - b.start))[0]
    if (!outer || outer.line === no) continue
    const launch = /kernel_launch|<<</.test(line)
    f.references.push({ line: no, scope: outer.symbol, start: outer.start, launch })
  }
  f.references.sort((a, b) => Number(b.launch) - Number(a.launch) || a.line - b.line)
  f.crossChecks = crossChecks(f, masked, whole, lines, ctx.snippets)
  for (const edge of f.crossChecks) {
    if (edge.line >= f.start && edge.line <= f.end) continue
    const owner = siblingFns
      .filter((x) => x.start <= edge.line && x.end >= edge.line)
      .sort((a, b) => a.end - a.start - (b.end - b.start))[0]
    if (owner) edge.scope = owner.symbol
  }
  if (f.variants?.length)
    f.variants = f.variants.map((v) => ({ ...v, type: ctx.enums[v.args[0]] || String(v.args[0]) }))
  f.advice = rationale(f)
  f.href = pathToFileURL(path.join(db.root, f.file)).href
  ctx.cache.set(f.id, f)
  return f
}
function summarizeBudget(opts, db, source, meas, ctx) {
  const s = select(db.summary, meas.rank, opts)
  s.percent = opts.lines ? null : opts.percent
  s.selected = s.selected.map((f) => ({ ...enrich(f, db, source, ctx), number: f.number }))
  s.excluded = s.excluded.slice(0, 20)
  return s
}
function analyze(source, target, windows, opt, others = []) {
  const db = target || source,
    observed = !!windows.length
  const meas = observed ? measured(source, target, windows, opt) : staticOnly(db)
  const ctx = { cache: new Map(), snippets: opt.snippets, enums: enumTable(source) }
  const choices = opt.lines
    ? [opt]
    : [...new Set([opt.percent, 0.1, 1])].map((percent) => ({ ...opt, percent }))
  const budgets = choices.map((cfg) => summarizeBudget(cfg, db, source, meas, ctx))
  // A different budget may insert a large function before a cheaper one.
  // Never let a UI tab switch silently change what /focus N refers to.
  const ids = new Map()
  for (const b of budgets)
    for (const row of b.selected) {
      if (!ids.has(row.id)) ids.set(row.id, ids.size + 1)
      row.number = ids.get(row.id)
    }
  if (others.length) {
    const groups = [windows, ...others]
      .map((ws) => {
        const m = ws === windows ? meas : measured(source, target, ws, opt)
        const byId = new Map(
          [...m.rank, ...m.deferred]
            .filter((f) => ['same', 'surroundings'].includes(f.state))
            .map((f) => [f.id, f.share])
        )
        return { width: ws[0].width, count: ws.length, byId }
      })
      .sort((a, b) => a.width - b.width)
    for (const b of budgets)
      for (const f of b.selected) {
        f.byWidth = groups.map((g) => ({ width: g.width, count: g.count, share: g.byId.get(f.id) ?? null }))
      }
  }
  if (windows.length >= 3) {
    // The last window is held out completely while choosing the train-only list.
    const train = measured(source, target, windows.slice(0, -1), opt)
    const validation = measured(source, target, windows.slice(-1), opt)
    const valMap = new Map([...validation.rank, ...validation.deferred].map((f) => [f.id, f]))
    for (let j = 0; j < budgets.length; j++) {
      const frozen = select(db.summary, train.rank, choices[j])
      const picked = frozen.selected.map((f) => valMap.get(f.id))
      const hold = picked.reduce((n, r) => n + (r?.share || 0), 0)
      budgets[j].holdout = {
        train: frozen.share,
        lines: frozen.used,
        count: frozen.selected.length,
        validation: pct(hold, 100),
        found: picked.filter(Boolean).length,
        ids: frozen.selected.map((f) => f.id),
        same:
          frozen.selected.length === budgets[j].selected.length &&
          frozen.selected.every((f) => budgets[j].selected.some((x) => x.id === f.id)),
      }
    }
  }
  const brief = (f) => ({
    id: f.id,
    symbol: f.symbol,
    file: f.file,
    line: f.line,
    size: f.size,
    share: f.share,
    causes: f.causes,
  })
  return {
    schema: 'triad.focus/report-1',
    created: new Date().toISOString(),
    root: db.root,
    sourceRoot: source.root,
    name: path.basename(db.root),
    summary: db.summary,
    sourceSummary: source.summary,
    observed,
    compare: !!target,
    matchedDigest: observed && windows.every((w) => !!w.digest),
    metric: windows[0]?.metric,
    options: { limit: opt.limit, minShare: opt.minShare, percent: opt.percent, lines: opt.lines },
    windows: meas.windows,
    mapped: meas.mapped,
    reported: meas.reported,
    unmatched: meas.unmatched,
    reasons: meas.reasons,
    eligible: meas.rank.length,
    skipped: meas.deferred.length,
    candidates: meas.rank.slice(0, 100).map(brief),
    deferred: meas.deferred.slice(0, 30).map(brief),
    budgets,
  }
}
function state(s) {
  return (
    {
      same: '文件相同',
      surroundings: '函数体相同，文件有变化',
      unknown: '未测量',
      changed: '内容改变',
      missing: '无法唯一匹配',
    }[s] || s
  )
}
function allFindings(report) {
  const found = new Map()
  for (const [i, b] of report.budgets.entries())
    for (const f of b.selected) {
      if (!found.has(f.id)) found.set(f.id, i ? { ...f, extraPercent: b.percent } : f)
    }
  return [...found.values()]
}
function promptFor(report, f, short = false) {
  const info = report.observed
    ? (report.compare
        ? '历史记录，不能当作现行速度。' + state(f.state) + '。'
        : report.matchedDigest
          ? '已核源码摘要。'
          : '未证明采样与源码同版。') +
      report.metric +
      '占比约 ' +
      f.share.toFixed(2) +
      '%，出现于 ' +
      f.support +
      '/' +
      report.windows.length +
      ' 个窗口。' +
      (f.starts != null
        ? '窗口内启动 ' + f.starts + ' 次。'
        : f.instances
          ? '合计 ' + f.instances + ' 次。'
          : '')
    : '未采样，只有静态线索。禁止声称该函数耗时高。'
  const anchors = f.anchors.map((a) => a.line + ' ' + a.kind).join('、')
  const checks = (f.crossChecks || [])
    .map((a) => 'L' + a.line + ' ' + a.kind + (a.scope ? '（外层 ' + a.scope + '）' : ''))
    .join('、')
  const context = (f.byWidth || [])
    .map(
      (x) =>
        x.width + ' 路 ' + (x.share == null ? '未见' : x.share.toFixed(2) + '%') + '（' + x.count + ' 窗）'
    )
    .join('，')
  return [
    '候选 ' +
      f.number +
      ' ' +
      limited(f.symbol, 80) +
      '，' +
      f.file +
      ' 第 ' +
      f.start +
      '–' +
      f.end +
      ' 行。' +
      (f.extraPercent ? '该项在 ' + f.extraPercent + '% 扩展清单。' : ''),
    info,
    '查看 ' + anchors + '。' + (short || f.trials?.length ? '' : f.advice[0]),
    f.trials?.length
      ? '另有独立历史微基准，按参数映射到目标调度点。单一形状的关键路径占比未知，禁止与全函数占比相乘或推算整机提升和上限。差异以浮点输出元素为单位，不计比特。最大绝对差仅适用于这批输入。' +
        f.trials.slice(0, 4).map(trialLine).join('。') +
        '。' +
        f.trials[0].question
      : '',
    context
      ? '另按并发分组统计，' + context + '。分组与上述主采样窗口可重叠，输入也有差别，不能据此断言因果。'
      : '',
    checks
      ? '交叉核对 ' +
        checks +
        '。先检查建议的实验分支是否真实可达，区分同一线程束与不同线程束。仅凭逻辑下标推不出硬件访问次数或缓存命中率。'
      : '',
    '先读相关小段源码，只讨论一个需要人决定的优化点。列出可证伪的解释、不能破坏的语义和最小对照。不要把函数开销当成某一行的开销或承诺收益。',
  ]
    .filter(Boolean)
    .join(' ')
}
module.exports = { analyze, checkedLines, bracesOK, limited, state, promptFor, excerpt, allFindings }
