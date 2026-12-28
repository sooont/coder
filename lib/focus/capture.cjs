'use strict'
// Input from the matching CUPTI record stream and requests.jsonl only.
// Write just bounds, workload class and checksums. Do not copy request bodies.
const fs = require('node:fs')
const path = require('node:path')
const { real, check, list } = require('./core.cjs')
const { readRaw } = require('./cupti.cjs')
function nearestEven(x) {
  check(Number.isSafeInteger(Math.floor(x)), '主机时间戳超出安全范围')
  const lo = Math.floor(x),
    f = x - lo
  return f < 0.5 || (f === 0.5 && lo % 2 === 0) ? lo : lo + 1
}
function bounds(log, tag) {
  const windows = []
  for (const line of log.replace(/^\ufeff/, '').split(/\r?\n/)) {
    if (!line.trim()) continue
    let caseData
    try {
      caseData = JSON.parse(line)
    } catch {
      throw new Error('请求记录的某行不是有效 JSON')
    }
    const s = caseData?.summary
    if (s?.tag !== tag) continue
    const rows = caseData?.rows
    check(
      Number.isSafeInteger(s.n) && s.n > 0 && s.n <= 8192 && Array.isArray(rows) && rows.length === s.n,
      '请求数与并发不符'
    )
    check(
      rows.every(
        (row) =>
          Number.isFinite(row?.first) && Number.isFinite(row?.last) && row.first >= 0 && row.last > row.first
      ),
      '窗口起止时间无效'
    )
    const first = Math.max(...rows.map((x) => x.first)),
      last = Math.min(...rows.map((x) => x.last))
    check(last > first, '没有共同处于解码的时间段')
    const start = nearestEven((first + 0.15 * (last - first)) * 1e9)
    const end = nearestEven((last - 0.1 * (last - first)) * 1e9)
    const workload = ['code', 'long'].includes(s.case) ? s.case : 'other'
    const offset = Number.isSafeInteger(s.offset) ? s.offset : 0
    windows.push({ width: s.n, offset, workload, startNs: String(start), endNs: String(end) })
  }
  check(windows.length, '未找到该标记的请求')
  return windows
}
function create(records, requests, root, tag) {
  check(
    records && requests && root && /^[\w.-]{1,80}$/.test(tag || ''),
    '用法为 node lib/focus/capture.cjs run.records requests.jsonl 采样源码目录 标签'
  )
  const input = real(records)
  check(input.endsWith('.records'), '第一个参数需要 .records 文件')
  const side = input.slice(0, -'.records'.length) + '.cupti.json'
  check(!fs.existsSync(side), '同名元数据已经存在，不会覆盖。')
  const requestsFile = real(requests)
  check(fs.statSync(requestsFile).size <= 128 * 1024 * 1024, '请求日志超过 128 MiB')
  const doc = {
    schema: 'coder.cupti/v1',
    digest: list(real(root)).digest,
    name: tag,
    windows: bounds(fs.readFileSync(requestsFile, 'utf8'), tag),
  }
  const windows = readRaw(side, doc)
  check(
    windows.every((x) => x.kernelCount > 0),
    '窗口中没有内核。请核对记录、请求和时钟。'
  )
  doc.labelsSha256 = windows[0].labelsHash
  doc.recordsSha256 = windows[0].recordsHash
  fs.writeFileSync(side, JSON.stringify(doc, null, 2) + '\n', { flag: 'wx', mode: 0o600 })
  return side
}
if (require.main === module) {
  try {
    console.log(create(...process.argv.slice(2)))
  } catch (e) {
    console.error(e.message)
    process.exitCode = 1
  }
}
module.exports = { bounds, create }
