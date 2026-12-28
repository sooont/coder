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
  const quoted = /[“"'`「『]/.test(before) || /^["”'`」』]/.test(after) || /```|\n/.test(text)
  const multiple = choices.length !== 1 || (generic?.length || 0) > hits.length
  // Any wording can produce a choice. Skip it only for a present, directed request.
  const uncertain =
    /(?:不|别|禁止|没有|先等|如果|假[如设]|明天|下次|以后|待会|等会|晚点|过会|稍后|之前|上次|刚才|昨天|那次|为什么|怎么|如何|能否|是否|知道|[?？]|\b(?:if|why|how|not|never|later|before|after|avoid|tomorrow)\b)/i
  const clause = before
    .split(/[，。；,;！!]/)
    .at(-1)
    .trim()
  // An embedded verb can be a quotation or an account of a past event.
  // Only skip the chooser if the whole clause looks like an immediate action.
  const request = clause.replace(
    /^(?:(?:请你?|麻烦|帮我|咱们|我们|这次|现在|试着|今天|顺手|先|就|我要|我想|把项目|把工作区)\s*)+/,
    ''
  )
  const directed =
    /^(?:打开|开下|开一下|连(?:接到?|上|到|一下)?|切换?到|进入|转到|跳到|登录|登陆|去|看看|查看|带我去|用|(?:please |can we )?(?:open|switch(?: over)? to|connect to|ssh))$/i
  const immediate =
    (lead.test(before) && !!before) ||
    directed.test(request) ||
    (request === '把' && /^(?:打开|调出来|连上)/.test(after)) ||
    (!before && (!after || /^(?:打开|切换|进入|调出来|登录)/.test(after) || remotePath(after))) ||
    (request === '在' && /(?:看|写|改|调试)/.test(after))
  if (
    multiple ||
    quoted ||
    !immediate ||
    /(?:吗|么[?？]?$|多久|多少|几秒|几分钟|哪[个里]|什么[?？]?$|会不会|能不能|[?？])/.test(after) ||
    uncertain.test(before) ||
    (uncertain.test(after) && !(before && lead.test(before) && /^(?:我们|咱们)/.test(after)))
  )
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

// An offer to open the workbench source is local and requires a click.
function sourceQuestion(text) {
  if (!/(?:^|[^a-z0-9_./\\-])coder(?![a-z0-9_./\\-])/i.test(text)) return false
  if (/^coder\s*[,，:：!！]/i.test(text)) return false
  if (!/(?:源码|源代码|代码|仓库|项目|本体|维护|开发|路径|目录|存在哪|位置|repo\b|source|code\b)/i.test(text))
    return false
  return /(?:哪|位置|路径|哪里|where\b|location)/i.test(text) ? 'location' : 'project'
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
if (typeof module === 'object') module.exports = { openVerb, remoteRequest, fileBranch, sourceQuestion }
