'use strict'
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const { chromium } = require(process.env.CODER_PLAYWRIGHT || 'playwright-core')
const { fixture } = require('./fixture.cjs')

function watchStream() {
  const original = window.fetch
  const probe = (window.streamProbe = { snapshots: 0, fault: false, rejected: 0, leaked: false })
  window.fetch = async (...args) => {
    const response = await original(...args)
    if (args[0] === '/api/state') probe.snapshots++
    if (args[0] === '/api/poll') {
      const parse = response.json.bind(response)
      response.json = async () => {
        const data = await parse()
        if (probe.fault && data.result?.changes?.length) {
          probe.fault = false
          probe.rejected++
          data.result.from++
          data.result.changes.at(-1).append = 'INVALID_DELTA'
        }
        return data
      }
    }
    return response
  }
}

async function checkStream(page, app) {
  const b = app.bench
  const tool = (id, text) =>
    b.update({
      sessionUpdate: text ? 'tool_call_update' : 'tool_call',
      toolCallId: id,
      name: 'read',
      status: text ? 'completed' : 'in_progress',
      content: text ? [{ type: 'content', content: { type: 'text', text } }] : [],
    })
  const say = (text) =>
    b.update({
      sessionUpdate: 'agent_message_chunk',
      messageId: 'reply',
      content: { type: 'text', text },
    })
  const ready = (text) =>
    page.waitForFunction((s) => document.querySelector('#messages').textContent.includes(s), text)
  const markup = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('#messages > div')].map((node) => {
        const copy = node.cloneNode(true)
        for (const detail of copy.querySelectorAll('details')) detail.removeAttribute('open')
        return copy.innerHTML
      })
    )
  b.add('user', '示例问题', 'example')
  tool('a')
  tool('b', '消息甲')
  say('开始')
  await ready('开始')
  await page.locator('#messages details summary').first().click()
  const snapshots = await page.evaluate(() => {
    window.firstItem = document.querySelector('#messages').firstElementChild
    return window.streamProbe.snapshots
  })
  tool('a', '迟到的结果')
  tool('b', '消息乙')
  say('追加')
  await ready('追加')
  const text = await page.locator('#messages').textContent()
  assert.match(text, /迟到的结果/)
  assert.match(text, /消息乙/)
  assert.doesNotMatch(text, /消息甲/)
  assert.equal(
    await page
      .locator('#messages details')
      .first()
      .evaluate((e) => e.open),
    true
  )
  assert.ok(
    await page.evaluate(() => document.querySelector('#messages').firstElementChild === window.firstItem)
  )
  assert.equal(await page.evaluate(() => window.streamProbe.snapshots), snapshots)
  await page.evaluate(() => {
    window.streamProbe.fault = true
    const list = document.querySelector('#messages')
    new MutationObserver(() => {
      if (list.textContent.includes('INVALID_DELTA')) window.streamProbe.leaked = true
    }).observe(list, { subtree: true, childList: true, characterData: true })
  })
  say('重新同步')
  await ready('重新同步')
  const status = await page.evaluate(() => window.streamProbe)
  assert.equal(status.rejected, 1)
  assert.equal(status.snapshots, snapshots + 1)
  assert.equal(status.leaked, false)
  say('正常继续')
  await ready('正常继续')
  const actual = await markup()
  await page.reload()
  await ready('正常继续')
  assert.deepEqual(await markup(), actual)
  console.log('late tools · equal-length updates · stale delta recovery · full DOM parity')
}

async function main() {
  const p = await fixture()
  const app = await require('../lib/server.cjs').start(p.root)
  let browser, page
  const errors = []
  async function screenshot(name) {
    if (!process.env.CODER_SCREENSHOTS) return
    const dir = path.resolve(process.env.CODER_SCREENSHOTS)
    fs.mkdirSync(dir, { recursive: true })
    await page.screenshot({ path: path.join(dir, name + '.png') })
  }
  try {
    browser = await chromium.launch({ channel: process.env.CODER_BROWSER || 'chrome', headless: true })
    page = await browser.newPage({ viewport: { width: 1396, height: 856 } })
    await page.addInitScript(watchStream)
    page.setDefaultTimeout(12500)
    page.on('pageerror', (e) => errors.push(e.message))
    await page.goto(app.bootstrap)
    const el = (s) => page.locator(s)
    const wait = (s) => el(s).first().waitFor()
    const click = async (s) => el(s).first().click()
    const submit = async (text) => {
      await el('#prompt').fill(text)
      await click('#send')
    }
    const idle = () =>
      page.waitForFunction(
        () => document.querySelector('#pulse').hidden && !document.querySelector('#send.stop')
      )
    await wait('#service .live')
    assert.equal(new URL(page.url()).hash, '')
    await wait('.file-row')
    assert.equal(await el('#discuss').getAttribute('aria-pressed'), 'true')
    console.log('ready · OpenCode ACP')
    await click('.file-row[data-rel="sum.js"]')
    await click('#line-1 button')
    await click('[data-act=quote]')
    assert.match(await el('#refs').textContent(), /sum\.js:1/)
    p.actions.push(p.read, '**第 1 行** · `sum.js:1` 需要更正。\n\n```js\nreturn a+b\n```')
    await submit('检查求和，暂时别改')
    await wait('.bot .inline-code')
    await idle()
    assert.deepEqual(p.requests.find((x) => !x.title).tools.sort(), ['glob', 'grep', 'read'])
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a-b'))
    await screenshot('discussion')
    console.log('read · selection · markdown')
    await click('#build')
    p.actions.push(p.read, p.edit)
    await submit('我先看差异')
    await wait('#approval .diff')
    assert.match(await el('#approval .diff').textContent(), /\+module\.exports.*a\+b/)
    await screenshot('approval')
    await click('#approval [data-act=reject]')
    await idle()
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a-b'))
    p.actions.push(p.read, p.edit, p.test, '测试通过')
    await submit('只改这行并运行单元测试')
    await wait('#approval .diff')
    await click('#approval [data-act=allow]')
    await wait('#approval pre.command')
    assert.equal(await el('#approval pre.command').textContent(), 'node --test sum.test.js')
    await screenshot('command')
    await click('#approval [data-act=allow]')
    await page.waitForFunction(() => document.querySelector('#messages').textContent.includes('测试通过'))
    await idle()
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a+b'))
    assert.ok(app.bench.items.some((x) => x.kind === 'execute' && x.exit === 0))
    await click('[data-tab=changes]')
    await wait('[data-act=undo]')
    await click('[data-act=changes]')
    await wait('.modal-body .diff .add')
    await click('#modal [data-act=dismiss]')
    await click('[data-act=undo]')
    await wait('[data-act=apply]')
    await click('[data-act=apply]')
    await el('#dialog').waitFor({ state: 'hidden' })
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a-b'))
    console.log('edit · reject · accept · shell · Git · undo')
    await click('[data-tab=files]')
    await click('.file-row[data-rel="sum.js"]')
    await click('[data-act=edit-file]')
    await el('#editor').fill('module.exports = (a,b)=>a+b\n')
    await click('[data-act=preview]')
    await wait('#modal .diff .add')
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a-b'))
    await click('[data-act=apply]')
    await el('#dialog').waitFor({ state: 'hidden' })
    assert.ok(fs.readFileSync(p.file, 'utf8').includes('a+b'))
    await click('[data-tab=focus]')
    await click('#panel [data-act=scan]')
    await el('#lines').fill('20')
    await click('[data-act=do-scan]')
    await wait('#panel .metric')
    assert.match(await el('.metric-label').textContent(), /静态/)
    console.log('manual preview · static scan')
    await click('#new-session')
    await wait('.welcome')
    await click('.history-row')
    await wait('#messages .bot')
    await idle()
    assert.equal(await el('#discuss').getAttribute('aria-pressed'), 'true')
    assert.match(await el('#messages').textContent(), /测试通过/)
    await click('#new-session')
    await wait('.welcome')
    p.actions.push('DELAY')
    await submit('试一下中断')
    await wait('#send.stop')
    await page.waitForTimeout(550)
    await click('#send.stop')
    await idle()
    await wait('#messages .message-note')
    await click('#new-session')
    await wait('.welcome')
    await click('[data-tab=files]')
    await click('.file-row[data-rel="sum.js"]')
    await click('#line-1 button')
    await click('[data-act=quote]')
    p.actions.push('<conversation-checkpoint>private checkpoint</conversation-checkpoint>')
    await submit('只核对这一行')
    await idle()
    await wait('[data-act=retry-new]')
    assert.doesNotMatch(await el('#messages').textContent(), /private checkpoint/)
    const beforeRetry = p.requests.filter((r) => !r.title).length
    await click('[data-act=retry-new]')
    await wait('.welcome')
    await page.waitForFunction(() => document.querySelector('#prompt').value === '只核对这一行')
    assert.match(await el('#refs').textContent(), /sum\.js:1/)
    assert.equal(await el('#discuss').getAttribute('aria-pressed'), 'true')
    assert.equal(p.requests.filter((r) => !r.title).length, beforeRetry)
    assert.equal(app.bench.session, null)
    console.log('checkpoint recovery · draft and references · no automatic resubmission')
    await checkStream(page, app)
    await click('.sidebarBottom [data-act=settings]')
    await wait('#url')
    assert.equal(await el('#url').inputValue(), p.address)
    assert.equal(await el('#model').inputValue(), 'tiny-model')
    await click('#modal [data-act=dismiss]')
    await page.setViewportSize({ width: 390, height: 844 })
    await click('#toggle-tools')
    await wait('.mobile-tools #panel')
    await click('#tools .mobile-close')
    await click('#show-nav')
    await wait('.mobile-nav #project')
    await click('#project')
    await wait('#folder')
    assert.equal(await el('#folder').inputValue(), p.root)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    assert.deepEqual(errors, [])
    console.log('resume · stop · settings · narrow layout · OK')
  } catch (e) {
    console.error(
      'UI state:',
      JSON.stringify({
        errors,
        busy: app.bench.busy,
        error: app.bench.error,
        tools: app.bench.items.map((x) => x.name || x.type),
      })
    )
    if (page) await screenshot('failure')
    throw e
  } finally {
    app.close()
    await browser?.close()
    await p.close()
  }
}
main().catch((e) => {
  console.error(e.message)
  process.exitCode = 1
})
