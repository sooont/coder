'use strict'

// Keep the UI and path parser in sync so opening a file cannot submit a draft
// with attached source excerpts.
const openVerb = /^(?:请你?帮我|请你?|帮我)?\s*(?:打开|定位到|跳转到|切到|展开|显示|\/open\b|open\b)\s*/i

function remoteRequest(text, remote) {
  if (!remote) return
  const command = text
    .trim()
    .replace(/^(?:请你?帮我|帮我|请你?)?\s*(?:打开|连接到?|切换到|切到|进入|看看|查看|看|\/?open\s+)\s*/i, '')
  if (text.trim() === command) return
  for (const name of [remote.name, ...remote.aliases]) {
    if (!command.startsWith(name)) continue
    let rest = command.slice(name.length)
    const project = remote.project?.toLowerCase()
    if (
      rest &&
      !/^(?:[\s/，。:：]|的|目录|项目|文件)/.test(rest) &&
      !(project && rest.toLowerCase().startsWith(project))
    )
      continue
    rest = rest.replace(/^[\s/，。:：的]+/, '').trim()
    if (
      project &&
      rest.toLowerCase().startsWith(project) &&
      /^(?:$|[\s/]|目录|项目|的)/.test(rest.slice(project.length))
    )
      rest = rest
        .slice(project.length)
        .trim()
        .replace(/^(?:项目|目录)?(?:下的|的)?[\s/]*/, '')
    if (/^(?:目录|项目|文件|文件树|文件夹)?[。！!]?$/i.test(rest)) rest = ''
    return { name: remote.name, path: rest }
  }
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
