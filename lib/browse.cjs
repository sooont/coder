'use strict'
const path = require('node:path')
const { slash, key } = require('./focus/core.cjs')
const ws = require('./workspace.cjs')
const { openVerb } = require('../web/file-panel.js')

// An explicit path or a unique basename is a hint for the file panel only.
// Never turn text from the model into a filesystem or shell command.
const lineSuffix = /(?::(\d+)(?::\d+)?|#L(\d+)(?:-L?\d+)?|第\s*(\d+)\s*行)$/i
const named =
  /^(?:[\w-]+(?:\.[\w-]+)*\.[a-z][\w-]{0,18}|makefile|dockerfile|cmakelists\.txt|readme|license)$/i
function mention(input) {
  const first = String(input || '')
    .slice(0, 1800)
    .split(/\r?\n/)[0]
    .trim()
  if (!first || /^\/(?:focus|compare|hotpath|measure|recheck)\b/.test(first)) return null
  const text = first
    .replace(openVerb, '')
    .trim()
    .replace(/[。！？!?，,、；;]+$/, '')
  const line = text.match(/第\s*(\d+)\s*行/i)?.[1]
  const quoted = text.match(/[`"'“‘「]([^`"'”’」\r\n]{1,480})[`"'”’」](?::\d+|#L\d+)?/i)
  const raw = quoted?.[0] || text
  const stripped = raw
    .replace(/[`"'“”‘’「」]/g, '')
    .replace(/^@/, '')
    .trim()
  const pieces = stripped
    .replace(/(?:https?|ssh|file):\/\/\S+/gi, ' ')
    .split(/[\s，。、；！？,;?!()（）<>{}[\]="']+/)
  const navigation = openVerb.test(first)
  const pathPart = stripped.replace(/\s*第\s*\d+\s*行$/, '')
  const tokens = quoted
    ? [stripped]
    : pieces.flatMap((x) => {
        const token = x.replace(/^@/, '').replace(/[.]+$/, '')
        const simple = token
          .replace(
            /^(?:帮我|请你?|麻烦|能否|再|帮忙|给我|看一下|看看|看|查看|分析|解释|检查|读一下|读|阅读|打开|文件|源码|一下)+/,
            ''
          )
          .replace(/(?:里的|里面|的|这个|在哪|文件里|是什么|第\s*\d+行).*$/, '')
        if (navigation && (token === stripped || token === pathPart)) return [token]
        return [simple, ...simple.split(/[\u3400-\u9fff]+/).filter(Boolean)]
      })
  for (const token of tokens) {
    const suffix = token.match(lineSuffix)
    const value = slash(token.replace(lineSuffix, '').trim()).replace(/\/$/, '')
    if (!value || value.length > 480 || value.includes('://')) continue
    const direct =
      navigation &&
      (quoted
        ? text === raw || text.replace(/\s*第\s*\d+\s*行$/, '') === raw
        : token === stripped || pathPart === token)
    if (
      !direct &&
      !value.includes('/') &&
      !named.test(value) &&
      !(/[\u3400-\u9fff ]/.test(value) && /\.[a-z][\w-]{0,18}$/i.test(value))
    )
      continue
    if (/^\d+\/\d+$/.test(value)) continue
    const n = Number(suffix?.[1] || suffix?.[2] || suffix?.[3] || line)
    return { value, line: Number.isSafeInteger(n) && n > 0 ? n : 0, open: direct }
  }
  return null
}

function target(root, args, remote) {
  const hint =
    typeof args.rel === 'string' ? { value: args.rel, line: args.line, open: false } : mention(args.text)
  if (!hint) return null
  let file = slash(hint.value)
  const byName = !args.rel && !file.includes('/')
  if (remote?.base && file.startsWith('~/' + remote.base + '/')) file = file.slice(remote.base.length + 3)
  if (remote && (path.isAbsolute(file) || file.startsWith('~/'))) return null
  const rel = ws.relative(root, file.replace(/^\.\//, ''))
  if (!rel || rel.length > 480 || rel.split('/').length > 32) return null
  return {
    rel,
    byName,
    line: Number.isSafeInteger(hint.line) && hint.line > 0 ? hint.line : 0,
    open: hint.open,
  }
}

function ancestors(root, rel) {
  const parts = rel.split('/')
  const branches = []
  let parent = '',
    entry
  for (const part of parts) {
    const data = ws.tree(root, parent, part)
    entry = data.items.find((item) => key(item.name) === key(part))
    if (!entry) return null
    branches.push(data)
    parent = entry.rel
  }
  if (entry.dir) branches.push(ws.tree(root, parent))
  return { rel: parent, dir: entry.dir, branches }
}

async function locate(root, args, remote) {
  const hint = target(root, args, remote)
  if (!hint) return null
  let result
  if (remote) result = await remote.locate(hint.rel, hint.byName)
  else {
    let rel = hint.rel
    if (hint.byName) {
      const names = await ws.find(root, rel, true)
      if (names.length > 1) return { matches: names, line: hint.line, open: hint.open }
      if (names.length === 1) rel = names[0]
    }
    try {
      result = ancestors(root, rel)
    } catch {
      return null
    }
  }
  return result ? { ...result, line: hint.line, open: hint.open } : null
}

module.exports = { mention, target, locate }
