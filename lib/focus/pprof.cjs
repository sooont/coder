'use strict'
// Read only the fields needed for leaf attribution in google/pprof proto/profile.proto.
// No symbolizer is executed. Non-symbolized leaves remain in the denominator.
const zlib = require('node:zlib')
const { check } = require('./core.cjs')
const limit = 256 * 1024 * 1024
function uint(b, p) {
  let x = 0n
  for (let i = 0; i < 10; i++) {
    check(p.i < b.length, 'pprof 变长整数被截断')
    const n = b[p.i++]
    x |= BigInt(n & 127) << BigInt(i * 7)
    if (n < 128) {
      check(i !== 9 || n < 2, 'pprof 整数过大')
      return x
    }
  }
  throw new Error('无效 pprof 变长整数')
}
function integer(v) {
  const n = Number(v)
  check(Number.isSafeInteger(n) && n >= 0, 'pprof 中有负权重或超出安全范围的数值')
  return n
}
function walk(b, visit) {
  const p = { i: 0 }
  while (p.i < b.length) {
    const tag = integer(uint(b, p)),
      field = Math.floor(tag / 8)
    check(field > 0, '无效 pprof 字段')
    switch (tag % 8) {
      case 0:
        visit(field, uint(b, p))
        break
      case 1:
        p.i += 8
        break
      case 2: {
        const n = integer(uint(b, p))
        check(n <= b.length - p.i, 'pprof 字段被截断')
        visit(field, b.subarray(p.i, p.i + n))
        p.i += n
        break
      }
      case 5:
        p.i += 4
        break
      default:
        throw new Error('不支持的 pprof 字段编码')
    }
  }
  check(p.i === b.length, '不完整的 pprof 数据')
}
function fields(b) {
  const m = new Map()
  walk(b, (n, x) => {
    if (!m.has(n)) m.set(n, [])
    m.get(n).push(x)
  })
  return { get: (n) => m.get(n) || [], num: (n) => integer(m.get(n)?.[0] ?? 0n) }
}
function unpack(values) {
  const result = []
  for (const v of values) {
    if (Buffer.isBuffer(v)) {
      const p = { i: 0 }
      while (p.i < v.length) result.push(integer(uint(v, p)))
    } else result.push(integer(v))
  }
  return result
}
function readPprof(input, metric) {
  const data =
    input[0] === 31 && input[1] === 139 ? zlib.gunzipSync(input, { maxOutputLength: limit }) : input
  check(data.length > 0 && data[0] !== 0, '需要现代 profile.proto 格式的 pprof，不支持 legacy 二进制格式')
  const doc = fields(data),
    words = doc.get(6).map((v) => v.toString('utf8'))
  check(words[0] === '', 'pprof 字符串表无效')
  const types = doc.get(1).map((b) => {
    const f = fields(b)
    return { name: words[f.num(1)], unit: words[f.num(2)] }
  })
  check(types.length > 0, 'pprof 没有计量维度')
  check(
    types.every((t) => t.name && t.unit),
    'pprof 的维度名称或单位无效'
  )
  const wanted = metric || words[doc.num(14)] || types.at(-1).name
  const idx = types.findIndex((t) => t.name === wanted)
  check(idx >= 0, 'pprof 维度不存在，可选 ' + types.map((t) => t.name).join(', '))
  const names = new Map(),
    locs = new Map()
  for (const b of doc.get(5)) {
    const f = fields(b)
    names.set(f.num(1), { symbol: words[f.num(2)] || words[f.num(3)] || '', file: words[f.num(4)] || '' })
  }
  for (const b of doc.get(4)) {
    const f = fields(b)
    const lines = f.get(4).map((buf) => {
      const l = fields(buf),
        n = names.get(l.num(1))
      return n ? { ...n, line: l.num(2) || undefined } : {}
    })
    locs.set(f.num(1), lines)
  }
  const rows = [],
    byPair = new Map()
  for (const b of doc.get(2)) {
    const f = fields(b),
      samples = unpack(f.get(2)),
      stack = unpack(f.get(1))
    check(samples.length === types.length, 'pprof 样本维度与文件头不一致')
    const weight = samples[idx]
    if (!weight) continue
    const lines = locs.get(stack[0]) || [],
      leaf = lines[0] || {}
    const caller = lines[1]?.symbol || locs.get(stack[1])?.[0]?.symbol
    const id = stack[0] + '|' + (caller || '')
    let row = byPair.get(id)
    if (!row) {
      row = { ...leaf, weight: 0, caller }
      rows.push(row)
      byPair.set(id, row)
    }
    row.weight += weight
  }
  return { rows, metric: 'pprof · ' + wanted + ' (' + types[idx].unit + ')', unit: types[idx].unit }
}
module.exports = { readPprof }
