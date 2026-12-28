'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { fileURLToPath } = require('node:url')
const { check, sha, normal } = require('./core.cjs')
const { readPprof } = require('./pprof.cjs')
const sum = (a) => a.reduce((s, r) => s + r.weight, 0)
const finite = (n) => typeof n === 'number' && Number.isFinite(n) && n >= 0
function validate(w) {
  check(w && Array.isArray(w.rows) && w.rows.length > 0, '分析窗口没有有效条目')
  if (w.width != null) check(Number.isSafeInteger(w.width) && w.width > 0, '并发宽度无效')
  for (const r of w.rows) {
    check(finite(r.weight), '分析数据包含无效或负权重')
    if (r.instances != null) check(Number.isSafeInteger(r.instances) && r.instances >= 0, '调用数无效')
    if (r.line != null) check(Number.isSafeInteger(r.line) && r.line > 0, '行号必须从 1 开始')
    for (const key of ['symbol', 'caller', 'file'])
      if (r[key] != null) check(typeof r[key] === 'string' && r[key].length <= 8192, '无效的符号或路径')
    if (r.sha256 != null) check(/^[\da-f]{64}$/i.test(r.sha256), '文件 SHA256 无效')
  }
  if (w.total == null) w.total = sum(w.rows)
  check(finite(w.total) && w.total > 0, '分析窗口总量必须大于零')
  if (!w.overlap) check(sum(w.rows) <= w.total * (1 + 1e-8), '分项大于总量，可能混入了父调用的包含时间')
  return w
}
function cupti(s) {
  const out = []
  for (const part of s.split(/^case /m).slice(1)) {
    const h = part.match(/^(\d+) (\d+) (\d+) samples ([\d.]+) s\s*$/m)
    const k = part.match(/^K .+$/m)
    check(h && k, 'CUPTI 分段缺失窗口或内核汇总')
    const total = Number(h[4]) * 1e9,
      width = Number(h[1]),
      offset = Number(h[2])
    const kernelRow = k[0].split(/\s*\|\s*/)
    const rows = kernelRow.map((col) => {
      const a = col.match(/^K ([^\s]+) ([\d.]+)% x(\d+)$/)
      check(a, '无法解析 CUPTI 内核列')
      return { symbol: a[1], weight: (Number(a[2]) * total) / 100, instances: Number(a[3]), kind: 'cuda' }
    })
    // "extra" records are a sampled breakdown of a family, never extra costs.
    for (const x of part.matchAll(
      /^extra K _Z(\d+)(\w+?)IL9ggml_type(\d+)E((?:L[ib]\d+E)+)Ev[^\n]*?\s+([\d.]+)\s*$/gm
    )) {
      if (x[2].length !== Number(x[1])) continue
      const row = rows.find((r) => r.symbol === x[2]),
        share = Number(x[5])
      if (!row || !finite(share) || share > (row.weight / total) * 100 + 0.02) continue
      if (!row.breakdown) row.breakdown = []
      row.breakdown.push({
        type: Number(x[3]),
        params: [...x[4].matchAll(/L[ib](\d+)E/g)].map((m) => Number(m[1])),
        share,
      })
    }
    const meta = part.match(/^GPU busy ([\d.]+).*?'K': ([\d.]+).*?kernels (\d+)/m)
    const n = out.length + 1
    out.push({
      label: '窗口 ' + n + ' · ' + width + ' 路 · offset ' + offset,
      window: n,
      width,
      offset,
      total,
      rows,
      metric: 'CUPTI · 内核活动时长 / 采集窗口',
      unit: 'ns',
      truncated: true,
      overlap: true,
      gpuBusy: meta ? Number(meta[1]) : undefined,
      kernelShare: meta ? Number(meta[2]) : undefined,
      kernelCount: meta ? Number(meta[3]) : undefined,
    })
  }
  check(out.length, '未找到 CUPTI 记录')
  return out
}
function csvLine(line) {
  const out = []
  let quoted = false,
    s = ''
  for (let i = 0; i < line.length; i++) {
    if (line[i] === '"') {
      if (quoted && line[i + 1] === '"') {
        s += '"'
        i++
      } else quoted = !quoted
    } else if (line[i] === ',' && !quoted) {
      out.push(s.trim())
      s = ''
    } else s += line[i]
  }
  check(!quoted, 'CSV 引号不成对，需使用单行 kernel 名')
  out.push(s.trim())
  return out
}
function nsys(s) {
  const lines = s
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
  const i = lines.findIndex((l) => /Total Time/i.test(l) && /Name/i.test(l) && /Instances/i.test(l))
  check(i >= 0, '需要 nsys stats 的 cuda_gpu_kern_sum CSV，含 Total Time、Instances 和 Name')
  const cols = csvLine(lines[i]),
    cost = cols.findIndex((x) => /^Total Time/i.test(x))
  const name = cols.findIndex((x) => /^Name$/i.test(x)),
    calls = cols.findIndex((x) => /^Instances$/i.test(x))
  const unit = cols[cost]?.match(/\((ns|us|µs|μs|ms|s)\)/i)?.[1]?.toLowerCase()
  const multiplier = { ns: 1, us: 1e3, µs: 1e3, μs: 1e3, ms: 1e6, s: 1e9 }[unit]
  check(multiplier && calls >= 0 && name >= 0, 'Nsight CSV 无明确时间单位或缺少字段')
  const rows = lines.slice(i + 1).map((line) => {
    const values = csvLine(line)
    check(
      values.length === cols.length && values[name] && values[cost] && values[calls],
      'Nsight CSV 缺列或混入了多个报告'
    )
    const num = (k) => Number(values[k].replace(/,/g, ''))
    return { symbol: values[name], instances: num(calls), weight: num(cost) * multiplier, kind: 'cuda' }
  })
  return { rows, metric: 'Nsight · GPU 内核活动总时长', unit: 'ns' }
}
function v8(doc) {
  const idMap = new Map(),
    parent = new Map(),
    hits = new Map()
  check(Array.isArray(doc.nodes), 'V8 profile 无效')
  for (const n of doc.nodes) {
    idMap.set(n.id, n)
    for (const v of n.children || []) parent.set(v, n.id)
  }
  if (doc.samples?.length) for (const id of doc.samples) hits.set(id, 1 + (hits.get(id) || 0))
  else for (const n of doc.nodes) if (n.hitCount) hits.set(n.id, n.hitCount)
  const rows = []
  for (const [id, weight] of hits) {
    const frame = idMap.get(id)?.callFrame || {}
    let file = frame.url || ''
    if (file.startsWith('file:')) {
      try {
        file = fileURLToPath(file)
      } catch {
        file = file.slice(7)
      }
    }
    rows.push({
      symbol: frame.functionName || '',
      file,
      line: frame.lineNumber >= 0 ? frame.lineNumber + 1 : undefined,
      caller: idMap.get(parent.get(id))?.callFrame?.functionName,
      weight,
      kind: 'v8',
    })
  }
  return { rows, metric: 'V8 · 叶帧样本数', unit: 'samples' }
}
function frame(st) {
  const s = st
    .trim()
    .replace(/\+0x[\da-f]+$/i, '')
    .replace(/_\[[\w]+\]$/, '')
  const meta = s.match(/^(.*?)\s+\[([^\]]+):(\d+)\]$/)
  if (meta) return { symbol: meta[1], file: meta[2], line: Number(meta[3]) }
  const loc = s.match(/^(.+\.\w+):(\d+)$/)
  if (loc) return { file: loc[1], line: Number(loc[2]) }
  return { symbol: s }
}
function folded(s) {
  const rows = []
  for (const line of s.split('\n')) {
    if (!line.trim() || line.startsWith('#')) continue
    const a = line.trim().match(/^(.*)\s+(\d+(?:\.\d+)?)$/)
    check(a, '需要 folded 堆栈格式，每行用空格隔开堆栈和权重')
    const stack = a[1].split(';')
    rows.push({
      ...frame(stack.at(-1)),
      weight: Number(a[2]),
      caller: stack.length > 1 ? frame(stack.at(-2)).symbol : undefined,
    })
  }
  return { rows, metric: 'Folded · 叶帧权重', unit: 'weight' }
}
function custom(doc) {
  check(
    ['coder.focus/v1', 'triad.focus/v1'].includes(doc.schema) &&
      Array.isArray(doc.windows) &&
      doc.windows.length,
    '需要 coder.focus/v1 报告'
  )
  check(
    typeof doc.metric === 'string' && doc.metric.trim() && typeof doc.unit === 'string' && doc.unit.trim(),
    '请提供 metric 和 unit'
  )
  check(doc.aggregation === 'self', '仅接收互斥的 self 权重，禁止把父调用和子调用时间相加')
  check(
    doc.windows.every((w) => Array.isArray(w?.rows) && w.rows.every((row) => row && typeof row === 'object')),
    '采样窗口缺少记录'
  )
  if (doc.digest) check(/^[a-f0-9]{64}$/i.test(doc.digest), '无效的源码清单摘要')
  return doc.windows.map((w, i) => ({
    metric: doc.metric,
    unit: doc.unit,
    label: String(w.label || '窗口 ' + (i + 1)),
    width: w.width,
    digest: doc.digest,
    rows: w.rows.map(({ symbol, file, line, weight, instances, caller, sha256, kind }) => ({
      symbol,
      file,
      line,
      weight,
      instances,
      caller,
      sha256,
      kind: kind === 'cuda' ? 'cuda' : 'source',
    })),
    total: w.total,
  }))
}
function load(file, opts = {}) {
  const stat = fs.statSync(file)
  check(stat.isFile() && stat.size <= 256 * 1024 * 1024, '每个输入文件不超过 256 MiB')
  const buf = fs.readFileSync(file),
    hash = sha(buf),
    basename = path.basename(file)
  let windows, format
  if (/\.(?:pb\.gz|pprof(?:\.gz)?|pb)$/i.test(file) || (buf[0] === 31 && buf[1] === 139)) {
    windows = [readPprof(buf, opts.metric)]
    format = 'pprof'
  } else {
    const s = normal(buf)
      .replace(/^\ufeff/, '')
      .trim()
    if (s.startsWith('{')) {
      const doc = JSON.parse(s)
      if (doc.nodes) {
        windows = [v8(doc)]
        format = 'cpuprofile'
      } else if (['coder.cupti/v1', 'triad.cupti/v1'].includes(doc.schema)) {
        windows = require('./cupti.cjs').readRaw(file, doc)
        format = 'cupti'
      } else {
        windows = custom(doc)
        format = 'json'
      }
    } else if (/^case \d+ \d+ \d+ samples /m.test(s)) {
      windows = cupti(s)
      format = 'cupti'
    } else if (/\.csv$/i.test(file) || /Total Time.*Instances/i.test(s)) {
      windows = [nsys(s)]
      format = 'nsys'
    } else {
      windows = [folded(s)]
      format = 'folded'
    }
  }
  return windows.map((w, i) =>
    validate({ ...w, window: i + 1, label: w.label || basename, format, source: basename, hash })
  )
}
function groups(opt) {
  let windows = opt.profiles.flatMap((p) => load(p, opt))
  if (!opt.profiles.length) return { windows: [], others: [] }
  const source = windows
  if (opt.width) windows = windows.filter((w) => w.width === opt.width)
  if (opt.windows) {
    check(new Set(opt.windows).size === opt.windows.length, '--windows 不允许重复编号')
    check(
      opt.windows.every((i) => windows.some((w) => w.window === i)),
      '指定的窗口不存在或与并发宽度不符'
    )
    windows = windows.filter((w) => opt.windows.includes(w.window))
  }
  check(windows.length, '无匹配的采集窗口')
  check(!opt.metric || windows.every((w) => w.format === 'pprof'), '--metric 只用于 pprof')
  check(
    new Set(windows.map((w) => w.width)).size === 1,
    '数据包含多种并发宽度。请传 --width 指定分析哪一种。'
  )
  check(
    new Set(windows.map((w) => [w.format, w.metric, w.unit].join('|'))).size === 1,
    '禁止混合不同的计量口径'
  )
  check(new Set(windows.map((w) => !!w.recordsHash)).size === 1, '不能混用原始活动和摘要，以免重复计权')
  check(
    new Set(windows.map((w) => (w.recordsHash || w.hash) + ':' + w.window)).size === windows.length,
    '输入了重复窗口，重复文件不能当成多次测量'
  )
  const others = []
  if (opt.width && !opt.windows && opt.profiles.length === 1 && windows[0].recordsHash) {
    const widths = [...new Set(source.map((w) => w.width))]
      .filter((n) => n !== opt.width)
      .sort((a, b) => a - b)
    for (const width of widths.slice(0, 8)) others.push(source.filter((w) => w.width === width))
  }
  return { windows, others }
}
function readProfiles(opt) {
  return groups(opt).windows
}
module.exports = { load, groups, readProfiles, validate, nsys, cupti, folded, v8 }
