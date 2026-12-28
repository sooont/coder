'use strict'
const path = require('node:path')
const fs = require('node:fs')
const { promisify } = require('node:util')
const { execFile } = require('node:child_process')
const { check, json, reportDir } = require('./focus/core.cjs')
const cli = require('./focus/cli.cjs')
const { warning } = require('./focus/text.cjs')
const { trialLine } = require('./focus/trials.cjs')
const run = promisify(execFile)
const script = path.join(__dirname, 'focus/cli.cjs')

function snapshot(report) {
  const { observed, compare, matchedDigest, created, metric, windows } = report
  const { lines, definitions, files } = report.summary
  const budgets = report.budgets.map((b) => ({
    percent: b.percent,
    maxLines: b.maxLines,
    used: b.used,
    share: b.share,
    holdout: b.holdout,
    selected: b.selected.map((f) => ({
      number: f.number,
      symbol: f.symbol,
      rel: f.file,
      start: f.start,
      end: f.end,
      line: f.line,
      share: f.share,
      support: f.support,
      advice: f.advice,
      anchors: f.anchors,
      crossChecks: f.crossChecks,
      trials: (f.trials || []).map((t) => ({
        at: t.site,
        description: trialLine(t),
        question: t.question,
        verdict: t.verdict,
        scope: t.scope,
        shape: t.shape,
        width: t.width,
        control: t.control,
        variant: t.variant,
        controlUs: t.controlUs,
        variantUs: t.variantUs,
        count: t.count,
        faster: t.faster,
        different: t.different,
        elements: t.elements,
        maxAbs: t.maxAbs,
        reduction: t.reduction,
      })),
      byWidth: f.byWidth,
    })),
  }))
  return {
    observed,
    compare,
    created,
    metric,
    matchedDigest,
    windows: windows.length,
    lines,
    files,
    definitions,
    mapped: report.mapped,
    reasons: report.reasons,
    eligible: report.eligible,
    skipped: report.skipped,
    warning: warning(report),
    budgets,
  }
}
function preview(root) {
  if (!fs.existsSync(path.join(reportDir(root), 'report.json'))) return null
  return snapshot(cli.stored(root))
}
async function execute(args) {
  try {
    return (
      await run(process.execPath, [script, ...args], {
        windowsHide: true,
        timeout: 20 * 60000,
        maxBuffer: 64 * 1024 * 1024,
      })
    ).stdout
  } catch (e) {
    throw new Error(
      String(e.stderr || '分析中断。请检查目录和采样数据。')
        .trim()
        .slice(0, 450)
    )
  }
}
async function load(root) {
  if (!fs.existsSync(path.join(reportDir(root), 'report.json'))) return null
  return snapshot(JSON.parse(await execute(['--root', root, '--json'])))
}
async function scan(root, params) {
  const args = ['--root', root, '--json']
  const file = path.join(reportDir(root), 'report.json')
  if (fs.existsSync(file) && json(file).observed)
    check(params.replace === true, '已有实测报告。请先确认是否替换。')
  if (params.profile) {
    check(
      typeof params.profile === 'string' &&
        path.isAbsolute(params.profile) &&
        fs.statSync(params.profile).isFile(),
      '请提供采样文件的完整路径。'
    )
    args.push('--profile', params.profile)
    if (params.width) args.push('--width', String(params.width))
    if (params.prefix) args.push('--prefix', String(params.prefix))
    if (params.reference) args.push('--reference', String(params.reference))
  } else args.push('--static')
  if (params.lines) args.push('--lines', String(params.lines))
  if (params.all === true) args.push('--all')
  return snapshot(JSON.parse(await execute(args)))
}
async function focusPrompt(root, number, question) {
  check(Number.isSafeInteger(number) && number > 0, '请指定候选编号。')
  check(String(question || '').length <= 2000, '问题请控制在 2000 字以内。')
  const report = JSON.parse(await execute(['--root', root, '--json']))
  return cli.discussion(report, number, question)
}
module.exports = { snapshot, preview, load, scan, focusPrompt }
