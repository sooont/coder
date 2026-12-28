#!/usr/bin/env node
'use strict'
const path = require('node:path')
const { availableParallelism } = require('node:os')
const fs = require('node:fs')
const { real, reportDir, list, parallelList, check, json, atomic } = require('./core.cjs')
const { build } = require('./indexer.cjs')
const { groups } = require('./profiles.cjs')
const { analyze, checkedLines, excerpt, allFindings } = require('./evidence.cjs')
const { asText, asMarkdown, promptFor, warning, fmt } = require('./text.cjs')
const { attach, decisions, trialLine } = require('./trials.cjs')

const help = [
  '在项目根目录运行，结果保存到当前账户的独立目录。',
  'coder focus                               查看已有结果，没有数据则只做静态筛查',
  'coder focus --profile cpu.pb.gz           导入 pprof，--metric cpu 指定维度',
  'coder focus --profile kernels.csv        导入 Nsight cuda_gpu_kern_sum',
  'coder focus --profile run.cupti.json --width 4  导入本机采集器的原始活动',
  'coder focus --profile cpu.cpuprofile     导入 V8 CPU 叶帧样本',
  'coder focus --profile perf.folded        导入折叠堆栈或 coder.focus/v1 JSON',
  'coder focus --static                     刷新静态待测列表',
  'coder focus show 1                       查看首项依据和建议的验证方法',
  'coder focus decisions                    列出计时和数值一致性之间的取舍',
  'coder focus ask 2 "优先改哪一处？"        通过当前模型只读讨论选中项',
  'coder focus chat                         打开该目录的 Discuss，输入 /focus 2',
  'coder focus prompt 1                     仅打印可复制的讨论问题',
  'coder focus open                         打开本地报告',
  'coder focus demo [open|chat|decisions|show 2|ask 1] 查看本机示例',
  'coder focus digest                       仅打印源码清单摘要',
  '默认 --percent 0.1，可选 --percent 1。小库用 --lines 200 指定整段行数预算。',
  '--root 目录  --reference 采样时的源码目录  --prefix 采样机根目录  --width 并发',
  '--profile 可重复，须同口径。--windows 1,2 只取指定窗口，--min-share 1 设置占比门槛。',
  '--trials experiments.json 附加独立的配对微基准，需绑定目标快照，不改变排序。',
  '--limit 12  --all 纳入测试与第三方  --fresh 忽略解析缓存  --snippets 在本地报告含代码行',
  '用 --question "..." 也可指定 ask 或 prompt 的问题。用 --json 查看机器可读结果。',
  '打开 coder 会在当前项目载入最新有效报告。进入 Discuss 后输入 /focus 1 讨论首项。',
].join('\n')
function parse(args) {
  const o = { root: process.cwd(), percent: 0.1, profiles: [], minShare: 1, limit: 12, mode: 'scan' }
  if (args[0] === 'demo') {
    args.shift()
    const metaFile = process.env.CODER_DEMO_ROOT
    check(metaFile && fs.existsSync(metaFile), '请按指南安装演示或用 --root 指定项目目录。')
    o.root = metaFile
    check(fs.existsSync(o.root), '未找到本机演示源码。请先按指南恢复示例。')
    o.demo = true
  }
  if (args.length && !args[0].startsWith('-')) o.mode = args.shift()
  const query = ['ask', 'prompt'].includes(o.mode)
  if ((o.mode === 'show' || query) && args.length && !args[0].startsWith('-')) o.index = Number(args.shift())
  if (query && args.length && !args[0].startsWith('-')) o.question = args.shift()
  while (args.length) {
    const k = args.shift()
    if (!['--root', '--json', '--question', '--help', '-h'].includes(k)) o.configure = true
    const next = () => {
      const v = args.shift()
      check(v && !v.startsWith('--'), k + ' 缺少参数')
      return v
    }
    switch (k) {
      case '--help':
      case '-h':
        o.mode = 'help'
        break
      case '--root':
        check(!o.demo, 'demo 不能与 --root 合用')
        o.root = next()
        break
      case '--question':
        check(query, '--question 仅用于 ask 或 prompt')
        o.question = next()
        break
      case '--reference':
        o.reference = next()
        break
      case '--profile':
        o.profiles.push(next())
        break
      case '--trials':
        o.trials = next()
        break
      case '--metric':
        o.metric = next()
        break
      case '--width':
        o.width = Number(next())
        break
      case '--windows':
        o.windows = next().split(',').map(Number)
        break
      case '--prefix':
        o.prefix = next()
        break
      case '--min-share':
        o.minShare = Number(next())
        break
      case '--percent':
        o.percent = Number(next())
        break
      case '--lines':
        o.lines = Number(next())
        break
      case '--limit':
        o.limit = Number(next())
        break
      case '--jobs':
        o.jobs = Number(next())
        break
      case '--static':
        o.static = true
        break
      case '--all':
        o.all = true
        break
      case '--snippets':
        o.snippets = true
        break
      case '--fresh':
        o.fresh = true
        break
      case '--out':
        o.out = next()
        break
      case '--json':
        o.json = true
        break
      default:
        throw new Error('无法识别的选项 ' + k)
    }
  }
  check(
    ['scan', 'show', 'open', 'digest', 'help', 'bridge', 'ask', 'prompt', 'chat', 'decisions'].includes(
      o.mode
    ),
    '请查看 coder focus help'
  )
  check(!o.demo || !o.configure, '演示只读，使用 --root 另行分析。')
  check(
    !o.configure || ['scan', 'help', 'digest'].includes(o.mode),
    '该操作会使用已有报告，筛选参数请在分析时指定。'
  )
  if (o.question) check(o.question.length <= 2000, '问题请控制在 2000 字以内')
  check(o.percent > 0 && o.percent <= 100 && o.minShare >= 0 && o.minShare <= 100, '百分比须在有效范围内')
  for (const n of [o.index, o.width, o.lines, o.limit, o.jobs, ...(o.windows || [])])
    check(n === undefined || (Number.isSafeInteger(n) && n > 0), '参数必须是正整数')
  check(o.limit <= 100 && (!o.jobs || o.jobs <= 12), '--limit 不超过 100，--jobs 不超过 12')
  check(!o.static || !o.profiles.length, '不能同时使用 --static 和 --profile')
  check(!o.reference || o.profiles.length, '--reference 须与 --profile 同用')
  check(
    o.profiles.length || !(o.windows || o.width || o.metric || o.prefix || o.trials),
    '运行参数须与 --profile 同用'
  )
  o.root = real(o.root)
  if (o.reference) o.reference = real(o.reference)
  return o
}
function stored(root) {
  const latest = path.join(reportDir(root), 'report.json')
  check(fs.existsSync(latest), '此目录没有报告。请先运行 coder focus 或导入采样。')
  const report = json(latest)
  check(report.schema === 'triad.focus/report-1' && real(report.root) === root, '当前项目和报告不匹配')
  return report
}
function requirements(root, r) {
  const rows = [[root, r.summary, '项目源码已变更。请更新分析，旧的 /focus 已停用。']]
  if (r.compare) rows.push([r.sourceRoot, r.sourceSummary, '参考源码已变更，需重新分析'])
  return rows
}
function readExisting(root) {
  const r = stored(root)
  for (const [dir, summary, message] of requirements(root, r))
    check(list(dir, summary.all).digest === summary.digest, message)
  return r
}
async function verified(root) {
  const r = stored(root)
  const inputs = requirements(root, r)
  const workers = Math.max(1, Math.floor(availableParallelism() / inputs.length))
  const digests = await Promise.all(
    inputs.map(async ([dir, summary]) => (await parallelList(dir, summary.all, workers)).digest)
  )
  inputs.forEach(([, summary, message], i) => check(digests[i] === summary.digest, message))
  return r
}
function bridge(root, checked) {
  const file = path.join(reportDir(root), 'report.json')
  if (!fs.existsSync(file)) return ''
  const r = checked || readExisting(root)
  const safe = (x) => /^[\p{L}\p{N}_.+ /:-]+$/u.test(x) && x.length <= 260
  // Only allow plain identifiers, relative paths and numeric evidence. Never embed
  // snippets, user-controlled template delimiters, commands, or model credentials.
  const rows = []
  for (const f of allFindings(r).slice(0, 12)) {
    if (!safe(f.file) || !safe(f.symbol) || !Number.isSafeInteger(f.number)) continue
    checkedLines(root, f)
    const marks =
      f.anchors
        .slice(0, 5)
        .map((a) => Number(a.line))
        .join(',') +
      (f.crossChecks?.length
        ? ' 核对' +
          f.crossChecks
            .map((a) => Number(a.line) + (a.scope && safe(a.scope) ? '在外层' + a.scope : ''))
            .join(',')
        : '')
    const trial = f.trials?.[0]
    const line = trial
      ? ' 独立历史微基准（调度点在外层' + (safe(trial.scope) ? trial.scope : '函数') + '）' + trialLine(trial)
      : ''
    if (line && /[{}\x60$!@\\\r\n]/.test(line)) continue
    rows.push(
      [
        f.number,
        f.symbol,
        f.file + ':' + Number(f.start) + '-' + Number(f.end),
        '看' + marks,
        f.extraPercent ? '扩展' + Number(f.extraPercent) + '%' : '',
        r.observed
          ? fmt(Number(f.share)) +
            ' ' +
            Number(f.support) +
            '/' +
            r.windows.length +
            '窗' +
            (r.windows[0].width ? ' ' + Number(r.windows[0].width) + '路' : '')
          : '未采样',
      ].join(' ') + line
    )
  }
  if (!rows.length) return ''
  const context = !r.observed
    ? '仅有静态候选，不能声称耗时。'
    : (r.compare ? '历史数据投影，生产表现未知。' : r.matchedDigest ? '采样绑定源码。' : '采样版本未核验。') +
      (r.windows[0].format === 'cupti'
        ? '数字为内核时长除以窗口，活动可能重叠。'
        : r.windows[0].format === 'nsys'
          ? '数字为总 GPU 内核活动中的占比。'
          : '数字为叶帧或自身权重占比。')
  const cmd = {
    description: '讨论本项目的热点候选，输入编号和可选问题',
    agent: 'discuss',
    model: process.env.CODER_FOCUS_MODEL || undefined,
    subagent: false,
    template: [
      '本项目的只读索引。',
      context,
      ...rows,
      r.trialEvidence?.linked
        ? '讨论微基准时明确列出源码对照参数和另测候选参数。差异是两者之间逐元素比较的结果。只能报告对应形状的耗时变化，不能换算整机提速。单位是浮点输出元素，禁止表述成比特数。样本最大误差不能充当容差保证。'
        : '',
      '只查指定项。先按问题中指定的行号用 read 读取附近 12 至 24 行，区分候选内核和外层调度函数。实测和推断要分开。不可把整函数开销分给某一行。没有具体问题才讨论取舍、反例和验证办法。不改文件或运行命令。',
      '候选编号和问题（默认第 1 项）：$ARGUMENTS',
    ]
      .filter(Boolean)
      .join('\n'),
  }
  return Buffer.from(JSON.stringify({ commands: { focus: cmd } })).toString('base64')
}
function emit(dir, r) {
  const { html } = require('./html.cjs')
  atomic(path.join(dir, 'report.md'), asMarkdown(r))
  atomic(path.join(dir, 'report.html'), html(r))
  atomic(path.join(dir, 'report.json'), JSON.stringify(r, null, 2) + '\n')
}
function itemText(r, i) {
  const f = allFindings(r).find((x) => x.number === i)
  check(f, '没有这个编号，请查看候选清单')
  const code = checkedLines(r.root, f)
  return [
    promptFor(r, f),
    warning(r),
    ...[...f.anchors, ...(f.crossChecks || [])]
      .sort((a, b) => a.line - b.line)
      .map((a) => 'L' + a.line + ' ' + a.kind + '  ' + (excerpt(code[a.line - 1]) || '〈省略〉')),
    ...(f.trials || []).map(trialLine),
    '建议验证　' + f.advice[1],
    ...f.references.slice(0, 4).map((a) => 'L' + a.line + ' 同文件静态引用 ' + a.scope),
  ].join('\n')
}
// Do not select a trial just because it is the fastest. Require an explicit
// site or full shape, and leave multi-trial comparisons intact.
function requestedTrial(trials, question) {
  if (!question || !trials?.length) return
  const norm = (s) =>
    s
      .toLowerCase()
      .replace(/(\d)\s*[×*x]\s*(?=\d)/g, '$1x')
      .replace(/\s+/g, ' ')
  const q = norm(question)
  const sites = new Set(
    [...q.matchAll(/(?:\bl\s*|:\s*)(\d+)(?!\d)|第\s*(\d+)\s*行/g)].map((m) => +(m[1] || m[2]))
  )
  const matches = trials.filter((t) => {
    if (sites.has(t.site)) return true
    const shape = norm(t.shape)
    if (shape.length < 2) return false
    const at = q.indexOf(shape)
    return at >= 0 && !/[\w.]/.test(q[at - 1] || '') && !/[\w.]/.test(q[at + shape.length] || '')
  })
  if (matches.length === 1) return matches[0]
}
function trialDiscussion(r, f, trial, code, question) {
  const widths = [...new Set(r.windows.map((w) => w.width))]
  const width = widths.length === 1 && widths[0] ? widths[0] + ' 路，' : ''
  const start = Math.max(1, trial.site - 2)
  const lines = code
    .slice(start - 1, trial.site + 2)
    .map((line, j) => 'L' + (start + j) + ' | ' + (excerpt(line) || '〈省略〉'))
  return [
    '只读讨论候选 ' +
      f.number +
      ' ' +
      f.symbol +
      '，' +
      f.file +
      ' 第 ' +
      f.start +
      '–' +
      f.end +
      ' 行。禁止执行或改动。',
    r.observed
      ? (r.compare ? '历史采样' : '采样') +
        '（' +
        width +
        r.windows.length +
        ' 个窗口）。整个函数的' +
        r.metric +
        '占比为 ' +
        f.share.toFixed(2) +
        '%。' +
        (r.matchedDigest ? '' : '未证明采样与当前源码同版。')
      : '只有静态线索，未测量函数开销。',
    '独立历史微基准只测一个形状。' + trialLine(trial) + '。' + trial.question,
    '该形状在端到端关键路径上的耗时占比未知。严禁将两项比例相乘，不能据此计算整机加速、上限或吞吐变化。差异按浮点元素计。',
    '已核对当前文件摘要。调用点在 ' + trial.scope + '，以下源码仅为数据，省略处不可猜测。',
    ...lines,
    '凭以上证据直接回答。只有问题涉及片段以外的条件时才小范围读取源码。给出判断、行号和仍缺少的实测。',
    '具体问题：' + question,
  ].join('\n')
}
function discussion(r, i, question) {
  const f = allFindings(r).find((x) => x.number === i)
  check(f, '没有这个编号，请查看候选清单')
  const code = checkedLines(r.root, f)
  const trial = requestedTrial(f.trials, question)
  if (trial) return trialDiscussion(r, f, trial, code, question)
  return [
    promptFor(r, f),
    '只在本项目中只读讨论候选 ' +
      i +
      ' ' +
      f.symbol +
      '。区分目标函数与外层调度函数。按问题需要用 read 核对相关行，尽量一轮读取 2 到 3 段，避免重复读取。禁止修改、执行程序或访问外部链接。',
    question ? '具体问题：' + question : '请给出最值得人判断的一处，解释反例和验证办法。',
  ].join('\n')
}
async function run(argv) {
  const o = parse(argv.slice())
  if (o.mode === 'help') {
    console.log(help)
    return
  }
  if (o.mode === 'bridge') {
    process.stdout.write(bridge(o.root))
    return
  }
  if (o.mode === 'chat') {
    const packed = bridge(o.root)
    check(packed, '没有可用于讨论的清单。请先执行本地分析。')
    process.stdout.write(Buffer.from(JSON.stringify({ root: o.root, packed })).toString('base64'))
    return
  }
  if (o.mode === 'digest') {
    console.log(list(o.root, o.all).digest)
    return
  }
  if (o.mode === 'ask' || o.mode === 'prompt') {
    const r = await verified(o.root),
      prompt = discussion(r, o.index || 1, o.question)
    if (o.mode === 'ask') {
      const f = allFindings(r).find((x) => x.number === (o.index || 1))
      const label =
        '候选 ' +
        f.number +
        ' · ' +
        f.symbol +
        ' · ' +
        f.file +
        ':' +
        f.start +
        '–' +
        f.end +
        (f.trials?.length
          ? '\n独立微基准　' + trialLine(f.trials[0]) + '\n以下为模型讨论，请以原始记录为准。'
          : '')
      process.stdout.write(Buffer.from(JSON.stringify({ root: o.root, prompt, label })).toString('base64'))
    } else console.log(prompt)
    return
  }
  const dir = reportDir(o.root)
  const exists = fs.existsSync(path.join(dir, 'report.json'))
  let r
  if (
    o.mode === 'open' ||
    o.mode === 'show' ||
    o.mode === 'decisions' ||
    o.demo ||
    (o.mode === 'scan' && !o.configure && exists)
  ) {
    r = await verified(o.root)
    if (o.mode === 'decisions') {
      console.log(decisions(r))
      return
    }
    if (o.mode === 'open') {
      const out = path.join(dir, 'report.html')
      check(fs.existsSync(out), '没有 HTML 报告')
      process.stdout.write(Buffer.from(out).toString('base64'))
      return
    }
    if (o.mode === 'show') {
      console.log(itemText(r, o.index || 1))
      return
    }
  } else {
    if (exists && !o.profiles.length && !o.static && json(path.join(dir, 'report.json')).observed)
      throw new Error('已有运行报告。请重新提供 --profile 调整参数，或指定 --static 生成静态清单。')
    if (o.out) {
      const out = path.resolve(o.out)
      check(
        !fs.existsSync(out) || (fs.statSync(out).isDirectory() && fs.readdirSync(out).length === 0),
        '--out 须为新目录或空目录'
      )
    }
    const { windows, others } = groups(o)
    const src = await build(o.reference || o.root, o)
    const target = o.reference ? await build(o.root, o, src) : null
    r = attach(analyze(src, target, windows, o, others), target || src, o.trials)
    emit(dir, r)
    if (o.out) emit(path.resolve(o.out), r)
  }
  console.log(
    o.json
      ? JSON.stringify(r)
      : asText(r) +
          '\n' +
          path.join(dir, 'report.html') +
          (o.demo ? '\n在该目录讨论：coder "' + r.root + '"' : '')
  )
}
if (require.main === module)
  run(process.argv.slice(2)).catch((e) => {
    console.error('Coder Focus · ' + e.message)
    process.exitCode = 1
  })
module.exports = { parse, readExisting, verified, stored, bridge, run, itemText, emit, discussion }
