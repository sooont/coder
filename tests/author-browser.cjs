'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

module.exports = async function checkAuthor(browser, p) {
  const original = '\ufeff// untouched\r\nconst total = a - b\r\n// human tail\r\n'
  const file = path.join(p.root, 'draft.js')
  fs.writeFileSync(file, original)
  const app = await require('../lib/server.cjs').start(p.root, { write: 'draft.js:2' })
  const page = await browser.newPage({ viewport: { width: 1380, height: 856 } })
  const errors = [],
    ops = []
  const el = (s) => page.locator(s)
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('request', (r) => {
    if (r.url().includes('/api/')) ops.push(r.url().split('/api/').pop())
  })
  page.setDefaultTimeout(12000)
  let calls = 0,
    delay = false
  await page.route('**/api/advise', async (route) => {
    calls++
    const { ref, draft } = route.request().postDataJSON()
    assert.equal(ref.start, 2)
    assert.equal(ref.end, 2)
    if (delay) await new Promise((resolve) => setTimeout(resolve, 450))
    await route
      .fulfill({
        json: {
          result: {
            note: 'Try `a + b`. Verify 1 + 2.',
            change: { from: 2, to: 2, before: draft, after: draft.replace('a - b', 'a + b') },
          },
        },
      })
      .catch(() => {})
  })
  const code = el('#draft-code')
  const ask = async () => {
    await el('#draft-ask').click()
    await el('#draft-accept').waitFor()
  }
  const disk = () => fs.readFileSync(file, 'utf8')
  try {
    await page.goto(app.bootstrap)
    await code.waitFor()
    assert.equal(await code.inputValue(), 'const total = a - b')
    assert.equal(calls, 0)
    const mine = 'const sum = a - b'
    await code.fill(mine)
    await ask()
    assert.equal(await el('#draft-numbers mark').textContent(), '2')
    await el('#draft-refine').click()
    assert.match(await el('#draft-goal').inputValue(), /未采纳/)
    assert.equal(await code.inputValue(), mine)
    assert.equal(calls, 1)
    assert(!(await el('#draft-accept').isVisible()))
    await el('#draft-goal').fill('Check again with two positive numbers.')
    await ask()
    await page.keyboard.press('Escape')
    assert.equal(await code.inputValue(), mine)
    assert(await el('#dialog').isVisible())
    await code.press('Control+Enter')
    await el('#draft-accept').waitFor()
    await code.evaluate((node) =>
      node.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', isComposing: true, bubbles: true }))
    )
    assert(await el('#draft-accept').isVisible())
    assert.equal(await code.inputValue(), mine)
    await page.keyboard.press('Tab')
    assert.equal(await code.inputValue(), 'const sum = a + b')
    assert.equal(disk(), original)
    await page.keyboard.press('Control+z')
    assert.equal(await code.inputValue(), mine)
    assert.equal(disk(), original)
    await ask()
    await code.fill(mine + ' // more')
    assert(!(await el('#draft-accept').isVisible()))
    delay = true
    await el('#draft-ask').click()
    await page.waitForSelector('#draft-result .spin')
    await code.fill(mine + ' // revised')
    await page.waitForTimeout(600)
    assert(!(await el('#draft-accept').isVisible()))
    assert.equal(await code.inputValue(), mine + ' // revised')
    delay = false
    await code.evaluate((e) => e.setSelectionRange(0, 0))
    await code.press('Tab')
    assert((await code.inputValue()).startsWith('\t'))
    await code.fill(mine)
    await ask()
    await el('#draft-accept').click()
    await code.fill('const sum = a + b // checked by me')
    await code.press('Control+s')
    await el('#draft-save').waitFor()
    assert.equal(disk(), original)
    assert.match(await el('#draft-diff').textContent(), /checked by me/)
    assert(!ops.includes('authorSave'))
    await page.keyboard.press('Escape')
    assert.equal(await code.inputValue(), 'const sum = a + b // checked by me')
    await el('#draft-preview').click()
    await el('#draft-save').click()
    await el('#dialog').waitFor({ state: 'hidden' })
    assert.equal(ops.filter((x) => x === 'authorSave').length, 1)
    assert.equal(disk(), original.replace('const total = a - b', 'const sum = a + b // checked by me'))
    assert(!ops.includes('send') && !ops.includes('permission') && !ops.includes('apply'))
    assert.equal(app.bench.mode, 'discuss')
    await el('#write-current').click()
    await code.waitFor()
    assert.equal(await code.inputValue(), 'const sum = a + b // checked by me')
    await page.setViewportSize({ width: 390, height: 844 })
    await ask()
    assert(
      await page.evaluate(
        () => document.querySelector('#dialog').scrollWidth <= document.querySelector('#dialog').clientWidth
      )
    )
    await el('#draft-ignore').click()
    await el('#draft-cancel').click()
    assert.deepEqual(errors, [])
    console.log('author · Tab, Esc, Ctrl+Z, IME · stale replies · human review · single scoped save')
  } finally {
    await page.close()
    app.close()
  }
}
