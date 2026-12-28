'use strict'
const { state, promptFor, limited } = require('./evidence.cjs')
const { trialLine } = require('./trials.cjs')
const pad = (x) => String(x).padStart(2, '0')
const fmt = (n) => (n == null ? '—' : n.toFixed(2) + '%')
const int = (n) => n.toLocaleString('en-US')
const plain = (x) => limited(x, 400).replace(/[\x60|<>\[\]]/g, '_')
const tag = (s) => '\x60' + plain(s) + '\x60'
function head(r, b) {
  return [
    int(r.summary.files) +
      ' 文件，' +
      int(r.summary.lines) +
      ' 物理行，' +
      int(r.summary.definitions) +
      ' 个具名定义。',
    '预算 ' +
      int(b.maxLines) +
      ' 行，选入 ' +
      b.functions +
      ' 个函数，共 ' +
      int(b.used) +
      ' 行（' +
      b.locPct.toFixed(4) +
      '%）。',
    r.observed
      ? (r.compare ? '历史映射。' : '') + r.metric + '，选中项合计 ' + fmt(b.share) + '。'
      : '只有静态线索，需先测量。没有实测占比或加速预估。',
  ].join(' ')
}
function warning(r) {
  if (!r.observed) return '未导入运行数据。只按循环内操作、嵌套层数和结构筛查，排序可能与真实负载完全不同。'
  const text = []
  if (r.compare) text.push('历史采样映射至另一份源码。函数体一致也无法保证调用条件、编译选项和硬件相同。')
  if (!r.matchedDigest) text.push('未绑定源清单摘要，需确认采样版本。')
  if (r.windows.some((w) => w.truncated))
    text.push('仅含每窗口排名靠前的内核族。未列出不等于未执行。窗口及占比来自已取整的汇总。')
  if (r.windows[0]?.recordsHash)
    text.push('按原始活动与窗口的交集计时。跨界活动只计可见部分，次数按窗口内启动统计。')
  if (r.windows.some((w) => w.overlap)) text.push('设备活动可重叠，合计是时长比，并非去重的忙碌率。')
  text.push('占比不能直接换算成加速比。除明确标为采样行的记录外，行号只用来阅读源码。')
  return text.join(' ')
}
function asText(r, b = r.budgets[0]) {
  const lines = [head(r, b), warning(r)]
  for (const f of b.selected)
    lines.push(
      pad(f.number) +
        '  ' +
        (r.observed ? fmt(f.share) + '  ' : '待测  ') +
        f.symbol +
        '    ' +
        f.file +
        ':' +
        f.start +
        '–' +
        f.end
    )
  if (!b.selected.length)
    lines.push('没有满足证据和预算的完整候选。小仓库可用 --lines 200 明确指定行数上限。')
  if (b.holdout)
    lines.push(
      '只用前序窗口选出的 ' +
        b.holdout.count +
        ' 项，在最后窗口可见 ' +
        b.holdout.found +
        ' 项，合计 ' +
        fmt(b.holdout.validation) +
        '。'
    )
  if (r.trialEvidence?.linked)
    lines.push(
      '另有 ' + r.trialEvidence.linked + ' 组历史微基准。用 decisions 查看需要判断的数值容差与复测条件。'
    )
  return lines.join('\n')
}
function asMarkdown(r, b = r.budgets[0]) {
  const s = [
    '# ' + plain(r.name) + ' · ' + (r.observed ? '运行热点复核' : '静态待测清单'),
    '',
    head(r, b),
    '',
    '> ' + warning(r),
    '',
    '## 阅读范围',
    '',
    '| 编号 | 函数 | 源码位置 | 行数 | 占比 | 出现窗口 |',
    '|---:|---|---|---:|---:|---:|',
  ]
  for (const f of b.selected)
    s.push(
      '| ' +
        f.number +
        ' | ' +
        tag(f.symbol) +
        ' | [' +
        plain(f.file) +
        ':' +
        f.start +
        '–' +
        f.end +
        '](' +
        f.href.replace(/\(/g, '%28').replace(/\)/g, '%29') +
        '#L' +
        f.line +
        ') | ' +
        f.size +
        ' | ' +
        fmt(f.share) +
        ' | ' +
        (r.observed ? f.support + '/' + r.windows.length : '—') +
        ' |'
    )
  if (!b.selected.length) s.push('', '没有符合条件的函数。可检查未匹配项、采样范围或扩大预算。')
  if (b.holdout)
    s.push(
      '',
      '**保留窗口检查**　仅在前 ' +
        (r.windows.length - 1) +
        ' 个窗口上选入 ' +
        b.holdout.count +
        ' 个函数，合计 ' +
        fmt(b.holdout.train) +
        '。固定清单后，最后一个窗口命中 ' +
        b.holdout.found +
        ' 项，合计 ' +
        fmt(b.holdout.validation) +
        '。' +
        (b.holdout.same ? '与全窗口清单成员一致。' : '与全窗口清单成员不同。') +
        '这是本批样本内的检查。'
    )
  for (const f of b.selected) {
    s.push(
      '',
      '## ' + pad(f.number) + '　' + tag(f.symbol),
      '',
      tag(f.file + ':' + f.start + '–' + f.end) +
        ' · ' +
        f.match.join(' · ') +
        (r.compare ? ' · ' + state(f.state) : ''),
      '',
      f.anchors.map((x) => 'L' + x.line + ' ' + x.kind).join('，') + '。'
    )
    if (f.recovered)
      s.push(
        '',
        f.rangeChecked
          ? '语法树包含恢复节点。已复核 CUDA 函数名及块边界。'
          : '语法树包含恢复节点。请核对边界。'
      )
    if (f.crossChecks?.length)
      s.push(
        '',
        '交叉核对　' +
          f.crossChecks
            .map((x) => 'L' + x.line + ' ' + x.kind + (x.scope ? '（外层 ' + tag(x.scope) + '）' : ''))
            .join('，') +
          '。这些行只用于核实源码关系。'
      )
    if (f.instances)
      s.push(
        '',
        '共 ' +
          int(f.starts ?? f.instances) +
          (f.cuda ? ' 次内核启动' : ' 次观测') +
          (f.starts != null ? '，与窗口相交 ' + int(f.instances) + ' 次' : '') +
          (f.averageUs != null ? '，每条可见记录平均约 ' + f.averageUs.toFixed(2) + ' μs' : '') +
          '。'
      )
    if (f.byWidth)
      s.push(
        '',
        '分负载独立统计　' +
          f.byWidth
            .map((a) => a.width + ' 路（' + a.count + ' 窗）' + (a.share == null ? '未见' : fmt(a.share)))
            .join('，') +
          '。输入也有差异，不能归因于并发数。'
      )
    if (f.shares.length) s.push('', '各窗口占比依次为 ' + f.shares.map(fmt).join(' / ') + '。')
    if (f.observedLines.length)
      s.push(
        '',
        '叶帧对应的采样行　' + f.observedLines.map((a) => 'L' + a.line + ' ' + fmt(a.weight)).join('，')
      )
    if (f.callers.length)
      s.push(
        '',
        '运行栈上的直接调用方　' + f.callers.map((a) => tag(a.symbol) + ' ' + fmt(a.weight)).join('，')
      )
    if (f.references.length)
      s.push(
        '',
        '同文件静态引用　' +
          f.references
            .slice(0, 6)
            .map((a) => 'L' + a.line + ' ' + tag(a.scope))
            .join('，') +
          '。还需核对实际分支。'
      )
    if (f.variants?.length)
      s.push(
        '',
        '可见的模板实例已包含在内核族总量中　' +
          f.variants
            .map((v) => tag(v.type + ' / ' + v.args.slice(1).join(',')) + ' ' + fmt(v.share))
            .join('，')
      )
    if (f.trials?.length) {
      s.push(
        '',
        '**另行测量的微基准**　历史实验按形状关联到目标调度点，未参与上面的占比或排序。',
        '',
        '' + f.trials.map((t) => '- ' + trialLine(t)).join('\n'),
        '',
        f.trials[0].question
      )
    }
    s.push('', '**人工判断**　' + f.advice[0], '', '**最小验证**　' + f.advice[1])
  }
  if (r.observed) {
    s.push(
      '',
      '## 采样边界',
      '',
      '分析记录中可见 ' + fmt(r.reported) + '，唯一映射到源码 ' + fmt(r.mapped) + '。分母始终包含未匹配项。',
      ''
    )
    for (const w of r.windows)
      s.push(
        '- ' +
          plain(w.source || '窗口') +
          ' · ' +
          plain(w.label) +
          '，映射 ' +
          fmt(w.mapped) +
          (w.hash ? '，文件摘要 ' + tag(w.hash.slice(0, 16)) : '')
      )
    if (r.windows[0]?.recordsHash) {
      s.push(
        '',
        '按采集器首个时钟对齐点，纳秒级裁剪，主机 API 时长不计入 GPU 开销。',
        '',
        '| 窗口 | 窗口长 | 启动次数 | 内核 | 复制 | 去重设备忙碌 | 空隙 |',
        '|---|---:|---:|---:|---:|---:|---:|'
      )
      for (const w of r.windows)
        s.push(
          '| ' +
            plain(w.label) +
            ' | ' +
            (w.total / 1e6).toFixed(3) +
            ' ms | ' +
            int(w.kernelStarts) +
            ' | ' +
            fmt(w.kernelShare) +
            ' | ' +
            fmt((w.accounting.copy * 100) / w.total) +
            ' | ' +
            fmt(w.gpuBusy) +
            ' | ' +
            fmt((w.accounting.idle * 100) / w.total) +
            ' |'
        )
      s.push(
        '',
        '原始活动文件摘要 ' + tag(r.windows[0].recordsHash),
        '',
        '活动标签文件摘要 ' + tag(r.windows[0].labelsHash)
      )
    }
    for (const u of r.unmatched.slice(0, 8)) s.push('- ' + plain(u.name) + '，' + fmt(u.share))
    const omitted = [
      ...b.excluded.map((x) => ({ why: x.why, f: r.candidates.find((y) => y.id === x.id) })),
      ...r.deferred.map((f) => ({ f, why: f.causes.join('、') })),
    ].filter((x) => x.f)
    if (omitted.length)
      s.push(
        '',
        '## 未选入的候选',
        '',
        ...omitted
          .slice(0, 12)
          .map(({ f, why }) => '- ' + tag(f.symbol) + ' · ' + fmt(f.share) + ' · ' + plain(why))
      )
  }
  s.push(
    '',
    '## 可复核信息',
    '',
    '物理行数包含注释和空白。按整段函数计入，重叠行只计一次。跨函数引用供需要时查阅。默认不纳入第三方、构建、测试及示例目录。仓库内文件类型和筛选范围详见使用说明。',
    '',
    b.selection === 'coverage'
      ? '对通过门槛的候选，在行数和函数数限制内最大化观测占比总和。'
      : b.selection === 'greedy'
        ? '本次使用按占比排序、逐项检查预算的近似筛选，可能有更好的组合。'
        : '按静态结构线索排序。',
    '',
    '语法恢复涉及 ' +
      int(r.summary.recovered) +
      ' 个定义，未取到函数名 ' +
      int(r.summary.unidentified) +
      ' 个，解析失败 ' +
      r.summary.parseErrors +
      ' 个文件。',
    '',
    '目标清单摘要 ' + tag(r.summary.digest),
    '',
    '采集侧清单摘要 ' + tag(r.sourceSummary.digest),
    '',
    '在该项目打开 ' + tag('coder') + '，在 Discuss 中输入 ' + tag('/focus 1') + ' 讨论首项。'
  )
  return s.join('\n') + '\n'
}
module.exports = { asText, asMarkdown, warning, head, fmt, promptFor }
