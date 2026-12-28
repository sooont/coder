'use strict'
const { slash, key, check } = require('./core.cjs')

function bare(name) {
  let s = (name || '').trim()
  if (!s || /^(?:\((?:idle|root|program|garbage collector)\)|\[unknown\]|unknown|\?\?)$/i.test(s)) return ''
  // Decode only the unambiguous, non-nested length prefix of an Itanium CUDA name.
  const mangled = s.match(/^_ZL?(\d+)([A-Za-z_][\w$]*)/)
  if (mangled && +mangled[1] <= mangled[2].length) return mangled[2].slice(0, +mangled[1])
  if (s.startsWith('_Z')) return ''
  s = s.replace(/\(\*([^)]+)\)\./g, '$1.').replace(/\[abi:[^\]]+\]/g, '')
  let depth = 0,
    token = ''
  for (const ch of s) {
    if (ch === '<') {
      depth++
      continue
    }
    if (ch === '>' && depth) {
      depth--
      continue
    }
    if (!depth && ch === '(') break
    if (!depth) token += ch
  }
  return token
    .trim()
    .split(/\s+|::|\.|\//)
    .at(-1)
    .replace(/[-+].*$/, '')
}
function push(m, k, v) {
  if (!m.has(k)) m.set(k, [])
  m.get(k).push(v)
}
function locator(db, prefix) {
  const byName = new Map(),
    byFile = new Map(),
    paths = new Map(),
    suffix = new Map()
  for (const f of db.files) {
    const p = key(f.rel)
    paths.set(p, f)
    const parts = p.split('/')
    for (let i = 0; i < parts.length - 1; i++) push(suffix, parts.slice(i).join('/'), f)
  }
  for (const fn of db.fns) {
    push(byName, fn.symbol, fn)
    push(byFile, fn.file, fn)
  }
  function fileOf(file) {
    const q = key(slash(file).replace(/^\.\//, ''))
    const local = key(slash(db.root)).replace(/\/+$/, '') + '/'
    if (q.startsWith(local)) return paths.get(q.slice(local.length))
    if (prefix) {
      const p = key(slash(prefix)).replace(/\/+$/, '') + '/'
      if (q.startsWith(p)) return paths.get(q.slice(p.length))
      if (/^(?:\/|[a-z]:\/)/i.test(q)) return undefined
    }
    if (paths.has(q)) return paths.get(q)
    if (!/^(?:\/|[a-z]:\/)/i.test(q)) return undefined
    const parts = q.split('/')
    for (let i = 0; i < parts.length - 1; i++) {
      const candidates = suffix.get(parts.slice(i).join('/'))
      if (candidates) return candidates.length === 1 ? candidates[0] : null
    }
  }
  function match(r) {
    const name = bare(r.symbol)
    if (!name && (r.kind === 'v8' || !r.file || !r.line)) return { reason: '缺少可定位的符号或行号' }
    // A browser helper such as res.json can collide with unrelated server code.
    // Keep its weight in the profile without guessing a source file by name.
    if (r.kind === 'v8' && !r.file) return { reason: 'V8 帧缺少源码路径' }
    if (!name && r.symbol?.trim()) return { reason: '符号无法可靠解析' }
    let options = byName.get(name) || [],
      file = null
    if (r.file) {
      file = fileOf(r.file)
      if (!file) return { reason: file === null ? '同名路径' : '文件不在索引' }
      if (r.sha256 && file.hash !== r.sha256.toLowerCase()) return { reason: '源码摘要不符' }
      options = byFile.get(file.rel) || []
      if (r.line) {
        options = options.filter((f) => f.start <= r.line && r.line <= f.end)
        if (!options.length) return { reason: '行号不在函数内' }
        if (!name && options.length > 1) {
          const min = Math.min(...options.map((f) => f.end - f.start))
          options = options.filter((f) => f.end - f.start === min)
        }
      }
      if (name) options = options.filter((f) => f.symbol === name)
    }
    if (r.kind === 'cuda') options = options.filter((f) => f.cuda)
    if (!options.length) return { reason: !name && !file ? '无符号' : '符号或位置不符' }
    if (options.length !== 1) return { reason: '同名或重载未消歧' }
    const fn = options[0]
    if (!file && r.sha256 && r.sha256.toLowerCase() !== fn.hash) return { reason: '源码摘要不符' }
    return {
      fn,
      match:
        file && r.line
          ? r.kind === 'v8'
            ? '文件与函数起点'
            : '文件与采样行'
          : file
            ? '文件与符号'
            : r.kind === 'cuda'
              ? '唯一 CUDA 内核族'
              : '唯一符号',
    }
  }
  return { match, byFile, byName }
}
function project(fn, target) {
  if (!target) return { fn, state: 'same' }
  const same = (target.byFile.get(fn.file) || []).filter((f) => f.symbol === fn.symbol && f.cuda === fn.cuda)
  const matches = same.filter((f) => f.code === fn.code)
  if (matches.length === 1) {
    const other = matches[0]
    return { fn: other, state: other.hash === fn.hash ? 'same' : 'surroundings' }
  }
  if (same.length === 1) return { fn: same[0], state: 'changed' }
  return { state: 'missing' }
}
const rounded = (n) => Math.round(n * 1e6) / 1e6
const pct = (n, d) => (d ? rounded((n * 100) / d) : 0)
const total = (xs) => xs.reduce((a, b) => a + b, 0)
function detail(f) {
  const {
    id,
    file,
    symbol,
    qualified,
    start,
    end,
    line,
    hash,
    code,
    cuda,
    recovered,
    nested,
    loops,
    deep,
    risk,
  } = f
  return {
    id,
    file,
    symbol,
    qualified,
    start,
    end,
    line,
    hash,
    code,
    cuda,
    recovered,
    nested,
    loops,
    deep,
    risk,
    size: end - start + 1,
  }
}
function bump(map, k, n) {
  map.set(k, (map.get(k) || 0) + n)
}
function top(map, n = 4) {
  return [...map].sort((a, b) => b[1] - a[1]).slice(0, n)
}
function measured(db, target, windows, opt) {
  const loc = locator(db, opt.prefix),
    other = target && locator(target)
  const gross = total(windows.map((w) => w.total))
  const list = new Map(),
    unmapped = new Map(),
    byReason = new Map(),
    meta = []
  let attributed = 0,
    reported = 0
  for (let i = 0; i < windows.length; i++) {
    const { rows, ...info } = windows[i]
    check(
      !info.digest || info.digest.toLowerCase() === db.summary.digest,
      '分析数据与源码清单摘要不匹配，停止映射'
    )
    let windowCost = 0,
      entries = 0
    for (const row of rows) {
      if (!row.weight) continue
      reported += row.weight
      entries += row.weight
      const { fn, reason, match } = loc.match(row)
      if (!fn) {
        const name = (bare(row.symbol) || row.symbol || '未知')
          .replace(/[^\w$.\u3400-\u9fff]/g, '')
          .slice(0, 68)
        bump(unmapped, reason + ' · ' + (name || '未知'), row.weight)
        bump(byReason, reason, row.weight)
        continue
      }
      windowCost += row.weight
      attributed += row.weight
      if (!list.has(fn.id))
        list.set(fn.id, {
          fn,
          weights: windows.map(() => 0),
          calls: 0,
          starts: 0,
          known: 0,
          rows: 0,
          lines: new Map(),
          callers: new Map(),
          matches: new Set(),
          variants: new Map(),
        })
      const entry = list.get(fn.id)
      entry.weights[i] += row.weight
      if (row.instances != null) {
        entry.calls += row.instances
        entry.known++
      }
      if (row.starts != null) entry.starts += row.starts
      entry.rows++
      entry.matches.add(match)
      for (const part of row.breakdown || []) {
        const label = JSON.stringify([part.type, ...part.params])
        if (!entry.variants.has(label)) entry.variants.set(label, { cost: 0, seen: new Set(), calls: 0 })
        const v = entry.variants.get(label)
        v.cost += part.weight ?? (part.share * info.total) / 100
        v.seen.add(i)
        if (part.instances) v.calls += part.instances
      }
      if (row.line && row.file && row.kind !== 'v8') bump(entry.lines, row.line, row.weight)
      if (row.caller && bare(row.caller)) bump(entry.callers, bare(row.caller), row.weight)
    }
    meta.push({ ...info, reported: pct(entries, info.total), mapped: pct(windowCost, info.total) })
  }
  const deferrals = [],
    rank = []
  for (const rec of list.values()) {
    const cost = total(rec.weights)
    const { fn, state } = project(rec.fn, other)
    const shares = rec.weights.map((v, i) => (v ? pct(v, windows[i].total) : null))
    const share = pct(cost, gross),
      support = shares.filter((v) => v != null).length
    const calls = rec.known === rec.rows ? rec.calls : null
    const enough = support >= Math.floor(windows.length / 2) + 1
    const causes = []
    if (!fn || state === 'changed') causes.push('目标函数改变或无法唯一匹配，需重新采集')
    if (!enough) causes.push('未在多数窗口出现')
    if (share < opt.minShare) causes.push('低于占比门槛')
    if (windows[0].format === 'cpuprofile' && cost < 5) causes.push('叶帧样本少于 5 次')
    const item = {
      ...detail(fn || rec.fn),
      reference: {
        file: rec.fn.file,
        line: rec.fn.line,
        start: rec.fn.start,
        end: rec.fn.end,
        hash: rec.fn.hash,
      },
      state,
      share,
      support,
      shares,
      cost,
      instances: calls,
      starts: windows[0].recordsHash ? rec.starts : undefined,
      averageUs: calls && windows[0].unit === 'ns' ? rounded(cost / calls / 1000) : null,
      match: [...rec.matches],
      observedLines: top(rec.lines).map(([line, n]) => ({
        line: line + (fn?.start ?? rec.fn.start) - rec.fn.start,
        referenceLine: line,
        weight: pct(n, gross),
      })),
      variants: [...rec.variants]
        .map(([label, v]) => ({
          args: JSON.parse(label),
          seen: v.seen.size,
          instances: v.calls || undefined,
          share: pct(v.cost, gross),
        }))
        .sort((a, b) => b.share - a.share),
      callers: top(rec.callers).map(([symbol, n]) => ({ symbol, weight: pct(n, gross) })),
      causes,
    }
    if (causes.length) deferrals.push(item)
    else rank.push(item)
  }
  const order = (a, b) => b.share - a.share || b.support - a.support || a.id.localeCompare(b.id)
  return {
    rank: rank.sort(order),
    deferred: deferrals.sort(order),
    windows: meta,
    reported: pct(reported, gross),
    mapped: pct(attributed, gross),
    unmatched: top(unmapped, 15).map(([name, n]) => ({ name, share: pct(n, gross) })),
    reasons: top(byReason, 20).map(([name, n]) => ({ name, share: pct(n, gross) })),
    gross,
  }
}
function staticOnly(db) {
  const priority = (f) => Math.max(0, ...f.risk.map((r) => r.depth))
  const rank = db.fns
    .filter((f) => f.risk.length || f.nested >= 3)
    .map((f) => ({
      ...detail(f),
      state: 'unknown',
      share: null,
      support: 0,
      shares: [],
      observedLines: [],
      callers: [],
      match: ['静态结构，未测量'],
      causes: [],
    }))
  rank.sort(
    (a, b) =>
      priority(b) - priority(a) ||
      b.risk.length - a.risk.length ||
      b.nested - a.nested ||
      a.size - b.size ||
      a.id.localeCompare(b.id)
  )
  return {
    rank,
    deferred: [],
    windows: [],
    reported: null,
    mapped: null,
    unmatched: [],
    reasons: [],
    gross: null,
  }
}
// Budget full function spans. Shared lines of nested declarations count once.
function unionLength(ranges) {
  let n = 0,
    end = 0
  for (const [a, b] of [...ranges].sort((x, y) => x[0] - y[0])) {
    n += Math.max(0, b - Math.max(a - 1, end))
    end = Math.max(end, b)
  }
  return n
}
// For disjoint measured ranges, keep the Pareto frontier of cost and coverage
// at each allowed function count. Limit state growth for very broad profiles.
function maximize(rank, maxLines, maxCount) {
  if (!rank.length || rank[0].share == null || !maxCount || !maxLines) return null
  const available = rank.filter((f) => f.end - f.start + 1 <= maxLines)
  if (!available.length) return new Set()
  const first = available.slice(0, maxCount)
  if (total(first.map((f) => f.end - f.start + 1)) <= maxLines) return new Set(first)
  if (available.length > 512) return null
  let prev = null
  for (const f of available.slice().sort((a, b) => a.file.localeCompare(b.file) || a.start - b.start)) {
    if (prev && prev.file === f.file && prev.end >= f.start) return null
    prev = f
  }
  const tiers = Array.from({ length: Math.min(maxCount, available.length) + 1 }, () => [])
  tiers[0] = [{ n: 0, score: 0, bits: 0n }]
  let work = 0
  for (const [i, row] of available.entries()) {
    const bit = 1n << BigInt(i),
      size = row.end - row.start + 1,
      value = Math.round(row.share * 1e6)
    for (let j = Math.min(tiers.length - 1, i + 1); j > 0; j--) {
      const items = tiers[j].slice()
      work += items.length + tiers[j - 1].length
      if (work > 1500000) return null
      for (const q of tiers[j - 1]) {
        if (q.n + size > maxLines) break
        items.push({ n: q.n + size, score: q.score + value, bits: q.bits | bit })
      }
      items.sort((a, b) => a.n - b.n || b.score - a.score)
      const frontier = []
      for (const s of items) if (!frontier.length || frontier.at(-1).score < s.score) frontier.push(s)
      tiers[j] = frontier
    }
  }
  const best = tiers
    .filter((q) => q.length)
    .map((q) => q.at(-1))
    .sort((a, b) => b.score - a.score || a.n - b.n)[0]
  return new Set(available.filter((_, i) => best.bits & (1n << BigInt(i))))
}
function select(summary, rank, opt) {
  const maxLines = opt.lines ?? Math.floor((summary.lines * opt.percent) / 100)
  const maxCount = opt.lines
    ? opt.limit
    : Math.min(opt.limit, Math.floor((summary.definitions * opt.percent) / 100))
  const chosen = maximize(rank, maxLines, maxCount)
  const selected = [],
    budgets = new Map(),
    excluded = []
  let used = 0
  for (const row of rank) {
    if (chosen && !chosen.has(row)) {
      excluded.push({
        id: row.id,
        why:
          row.end - row.start + 1 > maxLines
            ? '整段函数超出行数预算'
            : chosen.size === maxCount
              ? '函数数上限'
              : '在行数预算内优先覆盖更多观测开销',
      })
      continue
    }
    if (selected.length >= maxCount) {
      excluded.push({ id: row.id, why: '函数数上限' })
      continue
    }
    const ranges = budgets.get(row.file) || []
    const next = [...ranges, [row.start, row.end]]
    const n = unionLength(next) - unionLength(ranges)
    if (used + n > maxLines) {
      excluded.push({ id: row.id, why: '整段函数超出行数预算' })
      continue
    }
    budgets.set(row.file, next)
    used += n
    selected.push({ ...row, number: selected.length + 1 })
  }
  return {
    maxLines,
    maxCount,
    used,
    selection: chosen ? 'coverage' : rank[0]?.share == null ? 'structural' : 'greedy',
    functions: selected.length,
    locPct: pct(used, summary.lines),
    fnPct: pct(selected.length, summary.definitions),
    share: selected.length && selected[0].share != null ? rounded(total(selected.map((x) => x.share))) : null,
    selected,
    excluded,
  }
}
module.exports = { bare, locator, measured, staticOnly, select, unionLength, pct }
