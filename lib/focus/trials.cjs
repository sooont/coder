'use strict'
// Optional historical A/B evidence. Keep timing experiments separate from
// the ranking denominator, even when their batch widths happen to agree.
const fs = require('node:fs')
const path = require('node:path')
const { check, sha, normal, sourcePath } = require('./core.cjs')
const positive = (n) => Number.isFinite(n) && n > 0
const median = (values) => {
  const a = [...values].sort((x, y) => x - y)
  return (a[Math.floor((a.length - 1) / 2)] + a[Math.floor(a.length / 2)]) / 2
}
const total = (rows, f) => rows.reduce((sum, r) => sum + f(r), 0)
const validLabel = (s) =>
  typeof s === 'string' && s.length > 0 && s.length <= 96 && /^[\p{L}\p{N}_.=× ,，()+\/-]+$/u.test(s)
function summarize(c) {
  check(
    c && [c.shape, c.control, c.variant].every(validLabel) && c.control !== c.variant,
    '实验形状或对照参数无效'
  )
  check(Number.isSafeInteger(c.width) && c.width > 0, '实验批宽无效')
  const rows = c.pairs
  check(Array.isArray(rows) && rows.length >= 1 && rows.length <= 10000, '实验必须提供配对样本')
  for (const x of rows) {
    check(x && positive(x.controlUs) && positive(x.variantUs), '实验耗时必须为正数，单位为微秒')
    check(
      Number.isSafeInteger(x.elements) &&
        x.elements > 0 &&
        Number.isSafeInteger(x.different) &&
        x.different >= 0 &&
        x.different <= x.elements,
      '实验逐位比对数无效'
    )
    check(
      Number.isFinite(x.maxAbs) && x.maxAbs >= 0 && (x.different || !x.maxAbs),
      '实验最大绝对误差不符合逐位比较'
    )
  }
  const controlUs = median(rows.map((r) => r.controlUs)),
    variantUs = median(rows.map((r) => r.variantUs))
  const faster = rows.filter((r) => r.variantUs < r.controlUs).length
  const different = total(rows, (x) => x.different),
    elements = total(rows, (x) => x.elements)
  check(Number.isSafeInteger(elements), '实验样本总量超出支持范围')
  const maxAbs = Math.max(...rows.map((q) => q.maxAbs))
  const reduction = Number(((100 * (controlUs - variantUs)) / controlUs).toFixed(4))
  const verdict =
    reduction <= 0
      ? '保留对照'
      : different
        ? '需决定数值容差'
        : rows.length < 3 || faster < rows.length
          ? '先复核波动'
          : '可安排复测'
  const question =
    reduction <= 0
      ? '样本中位耗时没有下降，保留当前实现。'
      : different
        ? '需要逐位一致吗？若必须一致，保留对照。允许误差时先检查 logits、候选排序和生成序列，不能仅凭最大绝对误差放行。'
        : rows.length < 3 || faster < rows.length
          ? '现有样本不足或方向不一致。固定输入与时钟状态，交替复测两版并保留全部样本。'
          : '这些输入的结果逐位一致。扩大形状和输入覆盖，核对调度条件及整机收益后再决定。'
  return {
    shape: c.shape,
    width: c.width,
    control: c.control,
    variant: c.variant,
    controlUs,
    variantUs,
    count: rows.length,
    faster,
    different,
    elements,
    maxAbs,
    reduction,
    verdict,
    question,
    changedRounds: rows.filter((x) => x.different).length,
    pairs: rows.map(({ controlUs, variantUs, different, elements, maxAbs }) => ({
      controlUs,
      variantUs,
      different,
      elements,
      maxAbs,
    })),
  }
}
function attach(report, db, file) {
  if (!file) return report
  check(report.observed, '实验记录须与运行采样一起使用')
  const stat = fs.statSync(file)
  check(stat.isFile() && stat.size < 8 * 1024 * 1024, '实验清单须小于 8 MiB')
  const raw = fs.readFileSync(file),
    doc = JSON.parse(normal(raw).replace(/^\ufeff/, ''))
  check(
    ['coder.trials/v1', 'triad.trials/v1'].includes(doc.schema) &&
      Array.isArray(doc.cases) &&
      doc.cases.length > 0 &&
      doc.cases.length <= 300,
    '无效的 coder.trials/v1 清单'
  )
  check(doc.digest === report.summary.digest, '实验关联的目标源码摘要不符。请重新核对调用分支。')
  const cases = new Map(),
    unique = new Set()
  let linked = 0
  const active = new Set(report.budgets.flatMap((b) => b.selected.map((f) => f.id)))
  for (const c of doc.cases) {
    const item = summarize(c)
    const match = db.fns.filter((f) => f.file === c.file && f.line === c.line && f.symbol === c.symbol)
    check(match.length === 1, '实验目标函数无法唯一解析')
    const fn = match[0],
      key = fn.id
    const text = normal(fs.readFileSync(sourcePath(db.root, fn.file)))
    check(sha(text) === fn.hash, '实验对应的源码在分析期间改变')
    const snippet = text.split('\n')[c.site - 1]
    check(
      Number.isSafeInteger(c.site) && c.site > 0 && snippet && sha(snippet.trim()) === c.siteHash,
      '实验调用点摘要不符'
    )
    const owner = db.fns
      .filter((f) => f.file === fn.file && f.start <= c.site && f.end >= c.site)
      .sort((a, b) => a.end - a.start - (b.end - b.start))[0]
    check(owner, '找不到完整的实验调用点')
    const marker = JSON.stringify([key, c.site, item.width, item.shape, item.control, item.variant])
    check(!unique.has(marker), '重复的实验记录')
    unique.add(marker)
    if (!active.has(key)) continue
    linked++
    if (!cases.has(key)) cases.set(key, [])
    cases.get(key).push({ ...item, site: c.site, scope: owner.symbol })
  }
  for (const rows of cases.values()) rows.sort((a, b) => b.reduction - a.reduction || a.site - b.site)
  for (const b of report.budgets) for (const f of b.selected) if (cases.has(f.id)) f.trials = cases.get(f.id)
  report.trialEvidence = { name: path.basename(file), hash: sha(raw), linked, entries: doc.cases.length }
  return report
}
function trialLine(t) {
  return [
    t.shape,
    t.width + ' 列',
    'L' + t.site + ' 对照参数 ' + t.control + '（中位 ' + t.controlUs + ' μs）',
    '另测候选 ' + t.variant + '（中位 ' + t.variantUs + ' μs）',
    (t.reduction >= 0 ? '中位耗时下降 ' : '中位耗时增加 ') + Math.abs(t.reduction).toFixed(2) + '%',
    t.faster + '/' + t.count + ' 组耗时下降',
    t.different
      ? '候选相对对照的 ' +
        t.elements +
        ' 个浮点输出元素中 ' +
        t.different +
        ' 个逐位不同，样本最大绝对误差 ' +
        t.maxAbs
      : '样本内逐位一致',
    t.verdict,
  ].join(' · ')
}
function decisions(report) {
  const rows = report.budgets[0].selected.filter((f) => f.trials?.length)
  if (!rows.length) return '当前主清单没有配对实验。请用 --trials 导入。不能从热点占比推断修改效果。'
  return [
    '历史微基准单独列出。批宽和实现可与采样不同，结果未用于排名或预估端到端收益。',
    ...rows.flatMap((f) => [
      '\n#' + f.number + ' ' + f.symbol + ' · ' + f.file,
      ...f.trials.map(trialLine),
      f.trials[0].question,
    ]),
  ].join('\n')
}
module.exports = { summarize, attach, trialLine, decisions }
