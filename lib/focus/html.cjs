'use strict'
const fs = require('node:fs'),
  path = require('node:path')
const { warning, promptFor } = require('./text.cjs')
function html(r) {
  const payload = {
    ...r,
    root: undefined,
    sourceRoot: undefined,
    warning: warning(r),
    budgets: r.budgets.map((b) => ({
      ...b,
      selected: b.selected.map((f) => ({ ...f, href: undefined, question: promptFor(r, f) })),
    })),
  }
  const data = JSON.stringify(payload)
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
  return fs.readFileSync(path.join(__dirname, 'viewer.html'), 'utf8').replace('/*REPORT*/null', () => data)
}
module.exports = { html }
