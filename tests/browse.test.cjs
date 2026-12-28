'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const os = require('node:os')
const { mention, locate, target } = require('../lib/browse.cjs')
const { remoteRequest } = require('../web/file-panel.js')

test('file hints support Chinese, spaces, Windows separators, line numbers and local aliases', () => {
  for (const text of [
    '请你帮我看看src/lib/test.py第9行',
    '看 src\\lib\\test.py:9',
    '请查看 @src/lib/test.py#L9',
    '打开 src/lib/test.py 第 9 行',
    '分析 “src/lib/test.py” 第 9 行',
  ]) {
    const result = mention(text)
    assert.equal(result?.value, 'src/lib/test.py', text)
    assert.equal(result.line, 9, text)
  }
  assert.equal(mention('打开 "folder with spaces/文件名.py":8').value, 'folder with spaces/文件名.py')
  assert.deepEqual(mention('请你帮我打开 “我的文件.py” 第 7 行'), {
    value: '我的文件.py',
    line: 7,
    open: true,
  })
  assert.deepEqual(mention('打开 我的文件.py:5'), { value: '我的文件.py', line: 5, open: true })
  assert.equal(mention('打开 ./test.py').open, true)
  assert.equal(mention('帮我看 test.py').open, false)
  for (const text of ['版本 1.2 和 3.4', 'https://example.invalid/demo.js', '/focus 1 read index.js'])
    assert.equal(mention(text), null)
  assert.equal(target(__dirname, { text: '打开 ../../other.py' }), null)
  assert.equal(target(__dirname, { text: '打开 .env.local' }), null)
  assert.equal(target(__dirname, { text: '打开 .ssh/config' }, true), null)
  assert.equal(target(__dirname, { text: '打开 ~/code/project/a.py' }, { base: 'code/project' }).rel, 'a.py')
  assert.equal(target(__dirname, { text: '打开 ~/other/project/a.py' }, { base: 'code/project' }), null)
  const site = { name: '测试机', aliases: ['testbox'] }
  assert.equal(remoteRequest('请打开测试机', site).path, '')
  assert.equal(remoteRequest('打开testbox的 src/demo.py', site).path, 'src/demo.py')
  assert.equal(remoteRequest('切换到测试机', site).path, '')
  assert.equal(remoteRequest('帮我看测试机的 Demo 目录', { ...site, project: 'Demo' }).path, '')
  assert.equal(remoteRequest('打开测试机器之外的东西', site), undefined)
  assert.equal(remoteRequest('打开未配置的机器', site), undefined)
})

test('exact paths pin an item past the directory page limit and ambiguous basenames require a choice', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-locate-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3 }))
  fs.mkdirSync(path.join(dir, 'src', 'lib'), { recursive: true })
  for (const name of ['first.py', 'src/first.py', 'src/lib/next.py', '.env.test'])
    fs.writeFileSync(path.join(dir, name), 'example\n')
  assert.deepEqual(
    new Set((await locate(dir, { text: '检查 first.py' })).matches),
    new Set(['first.py', 'src/first.py'])
  )
  assert.equal((await locate(dir, { text: '打开 ./first.py' })).rel, 'first.py')
  const nested = await locate(dir, { text: '读一下 next.py 第 7 行' })
  assert.equal(nested.rel, 'src/lib/next.py')
  assert.equal(nested.branches.length, 3)
  assert.equal(nested.line, 7)
  assert.equal((await locate(dir, { rel: path.join(dir, 'src', 'first.py') })).rel, 'src/first.py')
  assert.equal((await locate(dir, { text: '展开 src/lib' })).dir, true)
  assert.equal(await locate(dir, { rel: '.env.test' }), null)
  assert.equal(await locate(dir, { rel: '../other/first.py' }), null)
  const many = Array.from({ length: 1501 }, (_, i) => ({
    name: 'file' + i + '.js',
    isSymbolicLink: () => false,
    isDirectory: () => false,
    isFile: () => true,
  }))
  const original = fs.readdirSync
  t.mock.method(fs, 'readdirSync', (folder, ...rest) => (folder === dir ? many : original(folder, ...rest)))
  const last = await locate(dir, { rel: 'file1500.js' })
  assert.equal(last.rel, 'file1500.js')
  assert.equal(last.branches[0].more, true)
  assert.equal(last.branches[0].items.length, 1500)
})
