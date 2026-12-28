'use strict'
// Coder's custom profiler.cpp writes little-endian <start,end,bytes,label,graph>.
// This is not the NVIDIA .nsys-rep format. Reuse the producer's first clock stamp;
// all 64-bit absolute timestamps stay in BigInt until after subtracting the origin.
const fs = require('node:fs')
const path = require('node:path')
const { sha, check, real, normal } = require('./core.cjs')
const { bare } = require('./rank.cjs')
const ns = (s) => {
  check(typeof s === 'string' && /^[0-9]{1,20}$/.test(s), 'CUPTI 时间戳需要十进制纳秒字符串')
  return BigInt(s)
}
const time = (n) => {
  const v = Number(n)
  check(Number.isSafeInteger(v), 'CUPTI 时间差超出安全范围')
  return v
}
function sidecar(input, ext, max, expected) {
  const file = input.slice(0, -'.cupti.json'.length) + ext
  const info = fs.lstatSync(file)
  check(
    info.isFile() &&
      !info.isSymbolicLink() &&
      info.size > 0 &&
      info.size <= max &&
      path.dirname(real(file)) === real(path.dirname(input)),
    '无效的 CUPTI 附件 ' + ext
  )
  const bytes = fs.readFileSync(file),
    hash = sha(bytes)
  if (expected) check(hash === expected, 'CUPTI 附件摘要不符 ' + ext)
  return { bytes, hash }
}
function decode(text) {
  const names = new Map(),
    sync = []
  for (const s of text.trim().split('\n')) {
    const t = s.match(/^T (\d+) (\d+)$/)
    if (t) {
      sync.push(ns(t[2]) - ns(t[1]))
      continue
    }
    const l = s.match(/^L (\d+) ([KRMZ]) (.+)$/)
    if (l) {
      const id = Number(l[1])
      check(!names.has(id) && Number.isSafeInteger(id) && l[3].length < 8192, 'CUPTI 标签重复或超长')
      names.set(id, { kind: l[2], name: l[3] })
      continue
    }
    if (!s.trim() || s === 'D 0') continue
    throw new Error('CUPTI 标签有错误、丢失记录或不支持的类型，停止归因')
  }
  check(sync.length && names.size, 'CUPTI 缺少时钟对齐或标签表')
  return { names, sync }
}
function quantized(symbol, member) {
  const m = symbol.match(/^_Z(\d+)(\w+?)IL9ggml_type(\d+)E((?:L[ib]\d+E)+)Ev/)
  if (!m || Number(m[1]) !== m[2].length || m[2] !== member) return null
  return { type: Number(m[3]), params: [...m[4].matchAll(/L[ib](\d+)E/g)].map((x) => Number(x[1])) }
}
function summarize(w, names, meta, ordinal) {
  const { start, end, info, events } = w,
    total = end - start
  const grouped = new Map()
  let busy = 0,
    prev = start,
    device = 0,
    kernel = 0,
    copy = 0,
    other = 0,
    kernelCount = 0,
    kernelStarts = 0,
    clipped = 0,
    graph = 0
  events.sort((x, y) => x.a - y.a || x.b - y.b)
  for (const e of events) {
    const a = Math.max(start, e.a),
      b = Math.min(end, e.b),
      cost = b - a
    if (cost <= 0) continue
    if (a !== e.a || b !== e.b) clipped++
    busy += Math.max(0, b - Math.max(prev, a))
    prev = Math.max(prev, b)
    device += cost
    const { kind, name } = names.get(e.key)
    if (kind === 'M') {
      copy += cost
      continue
    }
    if (kind !== 'K') {
      other += cost
      continue
    }
    kernel += cost
    kernelCount++
    if (e.a >= start) kernelStarts++
    if (e.graph) graph++
    let row = grouped.get(e.key)
    if (!row) {
      const family = bare(name)
      const variant = quantized(name, family)
      row = { kind: 'cuda', symbol: family || name, weight: 0, instances: 0, starts: 0, variant }
      grouped.set(e.key, row)
    }
    row.instances++
    row.weight += cost
    if (a === e.a) row.starts++
  }
  const rows = [...grouped.values()].map(({ variant, ...r }) =>
    variant ? { ...r, breakdown: [{ ...variant, weight: r.weight, instances: r.instances }] } : r
  )
  return {
    ...meta,
    total,
    rows,
    width: info.width,
    offset: info.offset,
    workload: info.workload,
    label:
      (info.label || (info.workload === 'long' ? '长提示' : '窗口 ' + ordinal)) + ' · ' + info.width + ' 路',
    kernelCount,
    kernelStarts,
    clipped,
    graph,
    recordsStarted: w.recordCount,
    gpuBusy: (busy * 100) / total,
    kernelShare: (kernel * 100) / total,
    accounting: { busy, copy, other, kernel, idle: total - busy, overlap: device - busy },
    overlap: true,
    truncated: false,
    metric: 'CUPTI · 内核活动时长 / 采集窗口',
    unit: 'ns',
  }
}
function readRaw(input, doc, align = 'first') {
  check(input.toLowerCase().endsWith('.cupti.json'), 'CUPTI 元数据应以 .cupti.json 结尾')
  check(
    Array.isArray(doc.windows) && doc.windows.length > 0 && doc.windows.length <= 1024,
    'CUPTI 需要 1 至 1024 个时间窗口'
  )
  check(!doc.digest || /^[0-9a-f]{64}$/.test(doc.digest), 'CUPTI 源码摘要无效')
  const labels = sidecar(input, '.labels', 16 * 1024 * 1024, doc.labelsSha256)
  const raw = sidecar(input, '.records', 256 * 1024 * 1024, doc.recordsSha256)
  const { bytes: b } = raw
  check(b.length % 32 === 0, 'CUPTI 活动文件被截断')
  const { names, sync } = decode(normal(labels.bytes))
  const shift = align === 'last' ? sync.at(-1) : sync[0]
  const origin = ns(doc.windows[0].startNs) + shift
  const windows = doc.windows.map((info) => {
    const start = time(ns(info.startNs) + shift - origin),
      end = time(ns(info.endNs) + shift - origin)
    check(end > start && Number.isSafeInteger(info.width) && info.width > 0, 'CUPTI 窗口长度或并发无效')
    if (info.label) check(typeof info.label === 'string' && info.label.length <= 150, 'CUPTI 窗口名称无效')
    return { info, start, end, events: [], recordCount: 0 }
  })
  for (let i = 1; i < windows.length; i++)
    check(windows[i].start >= windows[i - 1].end, 'CUPTI 时间窗口应升序且互不重叠')
  for (let k = 0; k < b.length; k += 32) {
    const key = b.readUInt32LE(k + 24),
      item = names.get(key)
    check(item, 'CUPTI 记录缺少对应标签')
    const a = time(b.readBigUInt64LE(k) - origin),
      z = time(b.readBigUInt64LE(k + 8) - origin)
    check(z >= a, 'CUPTI 结束时间早于开始时间')
    if (a >= windows.at(-1).end || z < windows[0].start) continue
    let lo = 0,
      hi = windows.length
    while (lo < hi) {
      const middle = (lo + hi) >>> 1
      if (windows[middle].end <= a) lo = middle + 1
      else hi = middle
    }
    for (let j = lo; j < windows.length; j++) {
      const w = windows[j]
      if (z < w.start) break
      if (a >= w.start) w.recordCount++
      // The host API interval overlaps device work. Never charge it to a kernel.
      if (item.kind === 'R' || z <= w.start || a === z) continue
      w.events.push({ a, b: z, key, graph: b.readUInt32LE(k + 28) })
    }
  }
  const meta = {
    digest: doc.digest,
    revision: String(doc.name || '').slice(0, 120),
    labelsHash: labels.hash,
    recordsHash: raw.hash,
    rawCount: b.length / 32,
    clockDriftNs: time(sync.at(-1) - sync[0]),
    clockAlignment: align,
  }
  return windows.map((w, i) => summarize(w, names, meta, i + 1))
}
module.exports = { readRaw, decode, quantized }
