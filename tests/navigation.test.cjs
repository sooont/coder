'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const { remoteRequest, sourceQuestion } = require('../web/file-panel.js')

const lab = { id: 'alpha', name: '二号机', aliases: ['lab02'], choose: true }
const code = { id: 'beta', name: '九号机', project: 'demo', aliases: ['studio'] }
const route = (text) => remoteRequest(text, [lab, code])
test('the app source is distinct from the project the user has open', () => {
  assert.equal(sourceQuestion('coder的代码存在哪里'), 'location')
  assert.equal(sourceQuestion('我们就来维护coder的代码吧'), 'project')
  assert.equal(sourceQuestion('我想给 Coder 本体加个快捷键'), 'project')
  assert.equal(sourceQuestion('Where is the Coder source?'), 'location')
  for (const text of [
    '这个代码库是讲什么的',
    'Coder，你帮我看这个项目',
    '打开 src/coder.cjs',
    '把 mycoder 代码找出来',
    'coder 的建议很好',
  ])
    assert.equal(sourceQuestion(text), false)
})
test('routing preserves the task and keeps a sentence out of the file path', () => {
  const exact = route('打开二号机我们来改一个代码')
  assert.equal(exact.site, lab)
  assert.equal(exact.task, '我们来改一个代码')
  assert.equal(exact.path, '')
  for (const text of [
    '想改个东西，今天我们就用 2 号机吧',
    '帮我把２号机调出来看看',
    '试着跳到2号那儿',
    '咱们去二号服务器上调试一下吧',
    '咱俩来改个东西，先连一下二号机呗',
    '麻烦把项目切到 LAB02 上',
    'can we switch over to lab02, please',
    '这次在二号机写点东西',
    '二号机',
    '打开二号机我们来讨论怎么优化',
  ])
    assert.equal(route(text)?.site, lab, text)
  assert.equal(route('切到九号机的 demo 目录').path, '')
  assert.equal(route('打开studio的 src/ui.js:4').path, 'src/ui.js:4')
  const task = route('在九号机看看 src/code.py 第 30 行，我有个改法')
  assert.equal(task.path, 'src/code.py:30')
  assert.match(task.task, /我有个改法/)
  assert.equal(route('咱们去九号机写个函数').path, '')
  assert.equal(route('打开 src/二号机.js'), undefined)
  assert.equal(route('检查 lab02.py'), undefined)
  assert.equal(route('帮我看 mylab02 这个变量'), undefined)
})
test('mentions, uncertainty and unknown machines cannot silently select a connection', () => {
  for (const text of [
    '请不要打开二号机',
    '那次我们在二号机改了哪处？',
    '你知道二号机的代码在哪吗',
    '明天再打开二号机',
    '假如我要打开九号机，会不会影响现在的任务',
    'Do not open lab02',
    '我以前打开九号机出过错',
    '前两天打开二号机就慢',
    '下周再用九号机吧',
    '切到二号机会断开吗',
    '切到二号机要几秒',
    'someone told me to open lab02',
    'I used to connect to lab02',
    'README 里有打开二号机这一句',
    '我上次连二号机时的表现',
    '二号机不要打开',
    '为什么打不开二号机',
    '他写了“打开二号机”这句话',
    '`打开二号机` 的意思是什么',
    '九号机和二号机到底该选哪个',
    '打开二号机还是 9 号机？',
    '打开12号机',
    '打开十二号机',
    '打开未知的 6 号服务器',
  ]) {
    assert.equal(route(text)?.site, undefined, text)
    assert.ok(route(text)?.choices, text)
  }
  assert.equal(route('打开十二号机').unknown, true)
  assert.equal(route('打开没有配置的6号机').unknown, true)
  assert.equal(route('打开九号机和二号机').choices.length, 2)
  assert.equal(remoteRequest('打开二号机', [lab, { ...lab, id: 'second' }]).choices.length, 2)
  assert.equal(route('打开 local/file.js'), undefined)
})
