'use strict'
const UI = (() => {
  const paths = {
    panel: 'M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z M9 4v16',
    rightPanel: 'M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z M15 4v16',
    folder: 'M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M3 10h18',
    swap: 'm8 9 4-4 4 4m-8 6 4 4 4-4',
    plus: 'M5 12h14M12 5v14',
    close: 'm6 6 12 12M18 6 6 18',
    up: 'M12 20V4m-7 7 7-7 7 7',
    search: 'M18 10.5A7.5 7.5 0 1 1 3 10.5a7.5 7.5 0 0 1 15 0ZM16 16l5 5',
    command: 'M9 9H6a3 3 0 1 1 3-3v12a3 3 0 1 1-3-3h12a3 3 0 1 1-3 3V6a3 3 0 1 1 3 3H9z',
    settings:
      'm10 3 4 0 1 2 2 1 2-.3 2 3.7-1.5 1.7v2L21 15l-2 3.5-2-.3-2 1-1 2h-4l-1-2-2-1-2 .3L3 15l1.4-2v-2L3 9.4l2-3.7L7 6l2-1z M15.1 12a3.1 3.1 0 1 1-6.2 0 3.1 3.1 0 0 1 6.2 0',
    cpu: 'M6 5h12a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
    right: 'm9 6 6 6-6 6',
    down: 'm6 9 6 6 6-6',
    left: 'm15 6-6 6 6 6',
    chat: 'M5.5 19 3 21l.8-5.5A8.8 8.8 0 0 1 3 12a9 8.5 0 1 1 4.8 7.5z',
    hammer: 'M7 6q3-4 8-2l4 4-1 1 3 2-3 3-2-3-1 1-2-2-8 11-3-3L12 9 9 6z',
    at: 'M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0ZM15.5 8v5.5c0 4 5.5 3 5.5-1.5a9 9 0 1 0-4.4 7.7',
    slash: 'M16 4 8 20',
    lock: 'M6 11h12v10H6z M8 11V7a4 4 0 0 1 8 0v4m-4 4v2',
    git: 'M8 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm0 12a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0ZM5.5 8.5v7M21 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm-2.5 2.5c0 7.5-13 0-13 7',
    activity: 'M2 12h5l3-9 4 18 3-9h5',
    refresh: 'M20.5 9a9 9 0 0 0-16.2-2M21 4v5h-5m-12.5 6a9 9 0 0 0 16.2 2M3 20v-5h5',
    arrow: 'M4 12h15m-6-6 6 6-6 6',
    enter: 'M20 5v10H5m5-5-5 5 5 5',
    code: 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
    target: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-5 0a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm-4 0h.02',
    layers: 'm12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5',
    file: 'M6 3h8l5 5v13H6z M14 3v5h5M9 13h6m-6 4h5',
    check: 'm4 12 5 5 11-11',
    copy: 'M9 9h12v12H9z M15 6V3H3v12h3',
    undo: 'M3 10h12a6 6 0 0 1 0 12h-3M9 4l-6 6 6 6',
    edit: 'm15 5 4 4M4 20l5-1L21 7l-4-4L5 15z',
    stop: 'M6 6h12v12H6z',
    terminal: 'm4 6 6 6-6 6m9 0h7',
    spark: 'M10 4q1 8 8 8-7 1-8 8-1-7-8-8 7-1 8-8Zm9-2v6m-3-3h6',
    alert: 'm12 3 10 17H2z M12 9v4m0 3v.3',
    info: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 11v6m0-10v.5',
    bars: 'M4 19V9m5 10V4m6 15v-8m5 8V6',
    shield: 'm12 3 8 3v6q0 6-8 10-8-4-8-10V6z m-4 9 3 3 5-6',
    list: 'M8 6h13M8 12h13M8 18h13M3 6h.5M3 12h.5M3 18h.5',
    clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3.5 2',
    upload: 'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
    bolt: 'm13 2-9 12h7l-1 8 10-13h-8z',
  }
  function icon(k, n = 16) {
    return (
      '<svg aria-hidden="true" width="' +
      n +
      '" height="' +
      n +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="' +
      (paths[k] || paths.file) +
      '"/></svg>'
    )
  }
  function esc(s) {
    return String(s ?? '').replace(
      /[&<>"']/g,
      (x) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[x]
    )
  }
  const basename = (x) =>
    String(x || '')
      .split(/[\\/]/)
      .at(-1)
  const number = (n) => Number(n).toLocaleString('en-US')
  const pct = (n) => Number(n).toFixed(2) + '%'
  const hotPath = /^([a-zA-Z0-9_./\-\u4e00-\u9fff]+?\.[a-zA-Z0-9]{1,9})(?::|#L)(\d+)(?:[-–]\d+)?$/
  function inline(text) {
    const tokens = String(text).split(/(\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*|\[[^\]\n]+\]\([^) \n]+\))/g)
    return tokens
      .map((token) => {
        if (token.length >= 3 && token.startsWith('`') && token.endsWith('`')) {
          const code = token.slice(1, -1),
            ref = hotPath.exec(code)
          if (ref)
            return (
              '<button class="inline-code" data-act="source" data-rel="' +
              esc(ref[1]) +
              '" data-line="' +
              Number(ref[2]) +
              '">' +
              esc(code) +
              '</button>'
            )
          return '<code>' + esc(code) + '</code>'
        }
        if (token.startsWith('**') && token.endsWith('**'))
          return '<strong>' + esc(token.slice(2, -2)) + '</strong>'
        const link = /^\[(.+?)\]\(([^)]+)\)$/.exec(token)
        if (link) {
          const ref = hotPath.exec(link[2])
          if (ref)
            return (
              '<button class="inline-code" data-act="source" data-rel="' +
              esc(ref[1]) +
              '" data-line="' +
              Number(ref[2]) +
              '">' +
              esc(link[1]) +
              '</button>'
            )
        }
        return esc(token)
      })
      .join('')
  }
  function md(s) {
    const lines = String(s || '')
      .replace(/\r/g, '')
      .split('\n')
    const html = []
    for (let i = 0; i < lines.length; i++) {
      const row = lines[i]
      const fence = row.match(/^\s*```(.*)/)
      if (fence) {
        const code = []
        while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i])
        html.push(
          '<div class="code-box"><header>' +
            esc(fence[1] || 'code') +
            '<button class="icon end" data-act="copy-code" title="复制代码">' +
            icon('copy', 14) +
            '</button></header><pre>' +
            esc(code.join('\n')) +
            '</pre></div>'
        )
      } else if (/^\s*\|.*\|/.test(row) && /^\s*\|[\s:|-]+\|/.test(lines[i + 1] || '')) {
        const cells = (r, tag) =>
          '<tr>' +
          r
            .trim()
            .replace(/^\||\|$/g, '')
            .split('|')
            .map((x) => '<' + tag + '>' + inline(x.trim()) + '</' + tag + '>')
            .join('') +
          '</tr>'
        let table = '<div class="table-wrap"><table><thead>' + cells(row, 'th') + '</thead><tbody>'
        i++
        while (i + 1 < lines.length && /^\s*\|.*\|/.test(lines[i + 1])) table += cells(lines[++i], 'td')
        html.push(table + '</tbody></table></div>')
      } else if (/^#{1,5}\s/.test(row)) html.push('<h4>' + inline(row.replace(/^#+\s+/, '')) + '</h4>')
      else if (/^\s*[-+*]\s/.test(row))
        html.push('<div class="bullet">' + inline(row.replace(/^\s*[-+*]\s/, '')) + '</div>')
      else if (/^>\s?/.test(row))
        html.push('<blockquote>' + inline(row.replace(/^>\s?/, '')) + '</blockquote>')
      else html.push(row ? '<div>' + inline(row) + '</div>' : '<div class="gap"></div>')
    }
    return html.join('')
  }
  function diff(text) {
    return (
      '<pre class="diff">' +
      String(text)
        .replace(/\r/g, '')
        .split('\n')
        .map((line) => {
          const type = /^(---|\+\+\+|@@|===)/.test(line)
            ? 'meta'
            : line.startsWith('+')
              ? 'add'
              : line.startsWith('-')
                ? 'del'
                : 'ctx'
          return '<span class="' + type + '">' + esc(line || ' ') + '</span>'
        })
        .join('') +
      '</pre>'
    )
  }
  function syntax(line) {
    if (line.length > 1400) return esc(line)
    const token =
      /(\/\/.*|#\s+.*|\/\*.*?\*\/|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:import|from|export|include|def|class|let|for|if|else|break|continue|return|try|catch|finally|async|await|const|var|function|static|struct|while|new|void|int|true|false|null|nullptr|bool|double|auto|size_t|float|template|typedef|typename|constexpr|fn|pub|mut|use|self|impl|__global__|__device__|__shared__)\b|\b(?:0x[\da-fA-F]+|\d+(?:\.\d+)?)\b|[a-zA-Z_]\w*(?=\())/g
    return line
      .split(token)
      .map((s, i) => {
        if (i % 2 === 0) return esc(s)
        const color = /^(\/|#)/.test(s)
          ? 'comment'
          : /^['"]/.test(s)
            ? 'string'
            : /^\d/.test(s)
              ? 'num'
              : /^(?:[a-z_]\w*[A-Z_]|[A-Z])/.test(s)
                ? 'fn'
                : 'kw'
        return '<span class="syn-' + color + '">' + esc(s) + '</span>'
      })
      .join('')
  }
  return { icon, esc, md, diff, syntax, basename, number, pct }
})()
