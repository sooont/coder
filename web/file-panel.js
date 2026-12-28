'use strict'

// Keep the UI and path parser in sync so opening a file cannot submit a draft
// with attached source excerpts.
const openVerb = /^(?:请你?帮我|请你?|帮我)?\s*(?:打开|定位到|跳转到|切到|展开|显示|\/open\b|open\b)\s*/i

// Match configured destinations anywhere in a message. Only the original
// user message is considered, never a model reply or a tool result.
function siteNames(site) {
  const names = new Set([site.name, ...(site.aliases || [])])
  const digits = '零一二三四五六七八九'
  for (const name of [...names]) {
    const machine = /^([0-9零一二三四五六七八九])号(?:机|服务器|外网)$/.exec(name)
    if (!machine) continue
    const n = digits.includes(machine[1]) ? digits.indexOf(machine[1]) : Number(machine[1])
    for (const number of [n, digits[n]]) {
      for (const suffix of ['号机', '号服务器', '号外网', '号节点', '号机器', '号'])
        names.add(number + suffix)
    }
  }
  return [...names].sort((a, b) => b.length - a.length)
}

function siteMentions(text, sites) {
  // Preserve indices into the original message, including spaces and full-width digits.
  const matches = []
  const normalized = text.replace(/[０-９Ａ-Ｚａ-ｚ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
  for (const site of sites) {
    const names = siteNames(site).map((name) =>
      [...name].map((c) => c.replace(/[.*+?^{}()|[\]\\]/g, '\\$&')).join('\\s*')
    )
    const words = new RegExp(names.join('|'), 'giu')
    let count = 0
    for (const hit of normalized.matchAll(words)) {
      const from = hit.index,
        to = from + hit[0].length
      const before = normalized.slice(0, from),
        after = normalized.slice(to)
      if (/[\w/\\.-]$/.test(before) && /^\w/.test(hit[0])) continue
      if (
        /^[0-9零一二三四五六七八九十]/.test(hit[0]) &&
        /[\d零一二三四五六七八九十百千万两]\s*$/.test(before)
      )
        continue
      if (/\w$/.test(hit[0]) && /^[\w.-]/.test(after)) continue
      if (/机$/.test(hit[0]) && /^器/.test(after)) continue
      if (
        /号$/.test(hit[0]) &&
        (/月\s*$/.test(before) || !/(?:连|打开|切|去|跳到|机器|服务器|代码|项目|节点|登录)/.test(text))
      )
        continue
      if (/[/\\]$/.test(before) || /^\.[a-z\d_]+/i.test(after)) continue
      matches.push({ site, from, to })
      if (++count >= 2) break
    }
  }
  return matches.filter(
    (m) => !matches.some((x) => x.from <= m.from && x.to >= m.to && x.to - x.from > m.to - m.from)
  )
}

// A path is optional. Never pass the conversational tail to the remote reader.
function remotePath(text) {
  const file = text.match(
    /(?:^|[\s，。！？、,;：的在看改读])((?:["“`][^"”`\r\n]{1,480}["”`]|(?:~?\.?\/)?(?:[\w.-]+\/)*[\w.-]+\.[a-z][\w-]{0,18}|(?:\.?\/)?[\w.-]+(?:\/[\w.-]+)+|README|Makefile|Dockerfile|LICENSE)(?::\d+(?::\d+)?|#L\d+(?:-L?\d+)?)?)(?=$|[\s，。！？、,:;；\u3400-\u9fff])/i
  )
  if (!file) return ''
  if (/^["“`]/.test(file[1]) && !/[./]/.test(file[1])) return ''
  const line = text.match(/第\s*(\d+)\s*行/)
  return file[1] + (line && !/(?:#L|:)\d+/i.test(file[1]) ? ':' + line[1] : '')
}

function remoteRequest(message, available) {
  const sites = Array.isArray(available) ? available : available ? [available] : []
  const text = message.trim()
  const hits = siteMentions(text, sites)
  const choices = [...new Set(hits.map((x) => x.site))]
  const generic = text.match(
    /(?<![/\\0-9０-９一二三四五六七八九十])(?:[0-9０-９]{1,3}|[零一二三四五六七八九十]{1,4})\s*号\s*(?:机器?|服务器|节点|外网)(?!\.[a-z\d])/gi
  )
  const move =
    /(?:打开|开下|开一下|连|切换|切到|进入|转到|跳到|登录|登陆|去|看看|查看|调出来|带我|\b(?:open|switch|connect|ssh)\b)/i
  if (!hits.length) {
    if (generic && move.test(text)) return { choices: sites, unknown: true }
    return
  }
  const { site, from, to } = hits[0]
  const before = text.slice(0, from).trim(),
    after = text.slice(to).trim()
  const lead =
    /^(?:请你?帮我|请你?|帮我)?\s*(?:打开|连接到?|连上|切换到|切到|进入|看看|查看|看|\/?open)?\s*$/i
  const ask =
    /(?:别|不要|不用|先不|不想|不许|禁止|不能|不准|没有|不需要|不是要|为啥|为什么|怎么|如何|能否|能不能|是否|[?？]|(?:^|[\s，,])(?:if|why|how|don't|never|avoid)\b)/i
  const quoted = /[“"'`「『]/.test(before) || /^["”'`」』]/.test(after) || /```|\n/.test(text)
  const multiple = choices.length !== 1 || (generic?.length || 0) > hits.length
  const deliberate =
    move.test(text) ||
    (lead.test(before) && (!after || before)) ||
    /(?:代码|项目|目录|文件|改|写|调试|修|开发|干活)/.test(text) ||
    remotePath(text)
  if (multiple || quoted || ask.test(before) || (!before && ask.test(after)) || !deliberate)
    return { choices }
  let rest = after.replace(/^[\s/，。,:：的]+/, '').trim()
  const project = site.project
  if (
    project &&
    rest.toLowerCase().startsWith(project.toLowerCase()) &&
    /^(?:$|[\s/，。]|目录|项目|的)/.test(rest.slice(project.length))
  )
    rest = rest
      .slice(project.length)
      .trim()
      .replace(/^(?:项目|目录)?(?:下的|的)?[\s/]*/, '')
  if (/^(?:目录|项目|文件|文件树|文件夹)?[。！!]?$/i.test(rest)) rest = ''
  const path = remotePath(rest) || remotePath(before)
  const task = lead.test(before) ? (rest === path ? '' : rest) : text
  return { site, id: site.id, name: site.name, path, task }
}

// Render just the ancestry of the target. Other folders can still be expanded
// on demand. Relative paths are escaped as text, never used as CSS selectors.
function fileBranch(data, hit, ui, depth = 0) {
  const { icon, esc, attr, hint } = ui
  const rows = data.items
    .map(({ rel, dir, name }) => {
      const current = rel === hit?.rel
      const selected = current && hit.line ? attr('line', hit.line) : ''
      const child = dir && (current || hit?.rel?.startsWith(rel + '/')) && hit.branches[depth + 1]
      return (
        '<div><button class="file-row' +
        (child ? ' expanded' : '') +
        (current ? ' current-file' : '') +
        '" data-act="' +
        (dir ? 'expand' : 'source') +
        '"' +
        attr('rel', rel) +
        selected +
        (current ? ' aria-current="true"' : '') +
        (dir ? ' aria-expanded="' + !!child + '"' : '') +
        ' title="' +
        esc(rel) +
        '">' +
        (dir ? icon('right', 13) + icon('folder', 15) : '<span class="indent"></span>' + icon('file', 14)) +
        '<span>' +
        esc(name) +
        '</span>' +
        (selected && !dir ? '<small class="file-line">L' + Number(hit.line) + '</small>' : '') +
        '</button>' +
        (child ? '<div class="nest">' + fileBranch(child, hit, ui, depth + 1) + '</div>' : '') +
        '</div>'
      )
    })
    .join('')
  return (
    (rows || '<div class="muted blank">空目录</div>') +
    (data.more ? hint('部分项目未显示，可按文件名查找。') : '')
  )
}
if (typeof module === 'object') module.exports = { openVerb, remoteRequest, fileBranch }
