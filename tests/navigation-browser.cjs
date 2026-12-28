'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

module.exports = async function checkNavigation(browser, p) {
  const links = require('../lib/remote.cjs')
  const Original = links.Remote
  const file = path.join(process.env.CODER_HOME, 'remote.json')
  const fixed = { name: '九号机', host: 'fixed', root: 'demo' }
  const choose = { name: '二号机', host: 'choose', choose: true, drafts: true }
  fs.writeFileSync(file, JSON.stringify([fixed, choose]))
  const sites = links.list()
  const calls = []
  let offline = false
  links.Remote = class extends Original {
    static async folders(id) {
      assert.equal(id, sites[1].id)
      calls.push('projects')
      if (offline) throw Error('offline')
      return ['kit', 'small project']
    }
    constructor(...args) {
      super(...args)
      this.request = async ({ op, rel }) => {
        calls.push(op)
        const name = this.info.folder === 'demo' ? 'core.py' : 'main.js'
        const tree = { items: [{ dir: false, rel: name, name }] }
        if (op === 'tree') return tree
        if (op === 'locate') return rel === name ? { rel, dir: false, branches: [tree] } : null
        if (op === 'file') return { rel, text: 'let a=1\nlet b=2\n' }
        throw Error('unexpected operation')
      }
    }
  }
  const app = await require('../lib/server.cjs').start(p.root)
  const page = await browser.newPage({ viewport: { width: 1400, height: 870 } })
  const errors = [],
    ops = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('request', (r) => {
    if (r.url().includes('/api/')) ops.push(r.url().split('/api/').pop())
  })
  await page.addInitScript(() =>
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: async (value) => {
          window.copied = value
        },
      },
    })
  )
  const el = (s) => page.locator(s)
  const say = async (text) => {
    await el('#prompt').fill(text)
    await el('#prompt').press('Enter')
  }
  const prompt = el('#prompt')
  const ask = '打开二号机我们来改一个代码'
  const n = p.requests.length
  page.setDefaultTimeout(9000)
  try {
    await page.goto(app.bootstrap)
    await page.waitForSelector('#service .live')
    await el('[data-tab=files]').click()
    await page.waitForSelector('.file-row[data-rel="sum.js"]')
    for (const text of ['不要打开二号机', '有人说“打开二号机”', '打开十二号机', '二号机和九号机比较一下']) {
      await say(text)
      await page.waitForSelector('#site-choices:visible')
      assert.equal(await el('#dialog').isVisible(), false)
      await page.keyboard.press('Escape')
      assert.equal(await el('#site-choices').isVisible(), false)
      assert.equal(await prompt.inputValue(), text)
    }
    assert.deepEqual(calls, [])
    offline = true
    await say(ask)
    await page.waitForSelector('[data-act=retry-folders]')
    assert.equal(await prompt.inputValue(), ask)
    offline = false
    await el('[data-act=retry-folders]').click()
    await el('#filter-folders').fill('small')
    assert.equal(await el('#project-choices button').count(), 1)
    await el('[data-folder="small project"]').click()
    await page.waitForSelector('.file-row[data-rel="main.js"]')
    assert.equal(await prompt.inputValue(), '我们来改一个代码')
    assert.deepEqual(calls, ['projects', 'projects', 'tree'])
    assert.match(await el('.file-origin').textContent(), /二号机.*small project/)
    const chip = el('#refs [data-act=show-outline]')
    assert.match(await chip.textContent(), /查看目录摘要/)
    await chip.click()
    assert.match(await el('.outline-names').textContent(), /main\.js/)
    await el('#modal [data-act=toggle-outline]').click()
    assert.match(await chip.textContent(), /将附项目名和目录/)
    await el('#refs [data-act=toggle-outline]').click()
    assert.match(await chip.textContent(), /查看目录摘要/)
    assert.deepEqual(calls, ['projects', 'projects', 'tree'])
    assert(await el('#build').isDisabled())
    await el('.file-row[data-rel="main.js"]').click()
    await el('#line-2 button').click()
    await el('[data-act=write-part]').click()
    await el('#draft-code').fill('let b=3')
    await page.keyboard.press('Control+s')
    await page.waitForSelector('#draft-save:visible')
    assert.equal(await el('#draft-save').textContent(), '复制选区草稿')
    await el('#draft-save').click()
    assert.equal(await page.evaluate(() => window.copied), 'let b=3')
    await el('#draft-back').click()
    page.once('dialog', (d) => d.accept())
    await el('#draft-cancel').click()
    await say('帮我去九号机看看 core.py 第 2 行，我要自己改')
    await page.waitForSelector('.current-file[data-line="2"]')
    assert.match(await prompt.inputValue(), /我要自己改/)
    assert(!(await el('#write-current').isVisible()))
    await say('我们就来维护coder的代码吧')
    await el('.source-location').waitFor()
    assert.equal(await el('.source-location code').textContent(), path.resolve(__dirname, '..'))
    await say('coder的代码存在哪里')
    await el('.source-location').waitFor()
    await el('[data-act=copy-source]').click()
    assert.equal(await page.evaluate(() => window.copied), path.resolve(__dirname, '..'))
    await page.keyboard.press('Escape')
    await el('.file-origin [data-act=local-project]').click()
    await page.waitForSelector('.file-origin', { state: 'hidden' })
    await el('[data-tab=files]').click()
    await page.waitForSelector('.file-row[data-rel="sum.js"]')
    assert.equal(app.bench.remote, null)
    assert.equal(p.requests.length, n)
    assert(!ops.some((x) => ['send', 'advise', 'apply', 'authorSave'].includes(x)))
    assert.deepEqual(errors, [])
    const entry = await require('../lib/server.cjs').start(p.root, { site: choose.name })
    try {
      await page.goto(entry.bootstrap)
      await page.waitForSelector('#project-choices')
      assert.equal(await el('[data-folder]').count(), 2)
      await page.keyboard.press('Escape')
      assert.equal(entry.bench.remote, null)
      await say('本机 Coder 的代码在哪里')
      await el('#site-choices [data-act=coder-source]').click()
      await page.waitForSelector('.current-file[data-rel="bin/coder.cjs"]')
      assert.equal(entry.bench.root, path.resolve(__dirname, '..'))
      assert.equal(ops.includes('send'), false)
      assert.deepEqual(errors, [])
    } finally {
      entry.close()
    }
    console.log('free-form navigation · opt-in project picker · isolated draft · no automatic send or write')
  } finally {
    links.Remote = Original
    await page.close()
    app.close()
  }
}
