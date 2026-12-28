'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { tmpdir } = require('node:os')
const { randomUUID } = require('node:crypto')
process.env.CODER_HOME = path.join(tmpdir(), 'coder-stream-' + randomUUID())
const { Bench } = require('../lib/bench.cjs')
const { mergeDelta } = require('../web/stream.js')
const { ReplyStream, missingReply } = require('../lib/replies.cjs')
const { errorText } = require('../lib/acp.cjs')

function bench(t) {
  const b = new Bench(__dirname)
  t.after(() => b.dispose())
  return b
}
const wire = (v) => JSON.parse(JSON.stringify(v))
const options = (state) => ({ delta: true, generation: state.generation, revision: state.revision })
const since = (b, state) => wire(b.snapshot(state.revision, options(state)))
const say = (b, text, id = 'reply') =>
  b.update({ sessionUpdate: 'agent_message_chunk', messageId: id, content: { type: 'text', text } })
const tool = (b, id, text) =>
  b.update({
    sessionUpdate: text ? 'tool_call_update' : 'tool_call',
    toolCallId: id,
    status: text ? 'completed' : 'in_progress',
    content: text ? [{ type: 'content', content: { type: 'text', text } }] : [],
  })

test('checkpoint summaries are not answers, even when streamed a character at a time', (t) => {
  const b = bench(t)
  const before = wire(b.state())
  const marker = '\n\n<conversation-checkpoint>internal-only</conversation-checkpoint>'
  for (const ch of marker) say(b, ch)
  b.finishReply()
  assert.equal(b.reply.checkpoint, true)
  assert.deepEqual(wire(b.state()), before)
  assert.match(missingReply(b.items, 0, b.reply.checkpoint), /摘要/)
  say(b, '真实结论', 'next')
  assert.equal(missingReply(b.items, 0, true), '')
  assert.equal(b.items[0].text, '真实结论')
  assert.doesNotMatch(JSON.stringify(since(b, before)), /internal-only/)
  for (let split = 0; split <= marker.length; split++) {
    const s = new ReplyStream()
    const answer = s.feed('a', marker.slice(0, split)) + s.feed('a', marker.slice(split) + '实际回复')
    assert.equal(answer, '实际回复')
  }
  const actual = '示例 \n' + marker
  const s = new ReplyStream()
  assert.equal(s.feed('x', actual), actual)
  s.reset()
  assert.equal(s.feed('x', '<co') + s.end(), '<co')
  s.reset()
  assert.equal(s.feed('x', '<conversation-checkpoint>partial') + s.end(), '')
})
test('failed compaction and tool exhaustion give distinct actionable feedback', (t) => {
  const b = bench(t)
  const cause = 'Internal error: Compaction summary reached the output token limit'
  b.update({
    sessionUpdate: 'compaction_update',
    status: 'failed',
    summary: [{ text: 'internal-only' }],
    error: cause,
  })
  assert.equal(b.reply.failed, errorText(new Error(cause)))
  assert.match(b.reply.failed, /摘要超过/)
  assert.doesNotMatch(JSON.stringify(b.state()), /internal-only/)
  b.update({ sessionUpdate: 'compaction_summary_chunk', content: { type: 'text', text: 'internal-only' } })
  tool(b, 'read', 'Tools are disabled on the last step.')
  assert.match(missingReply(b.items, 0, false), /步骤/)
  say(b, 'result')
  assert.equal(b.reply.failed, '')
  assert.equal(missingReply(b.items, 0, false), '')
})

test('coalesced changes preserve late results, equal-length edits and Unicode suffixes', async (t) => {
  const b = bench(t)
  for (let i = 0; i < 4; i++) b.add('note', 'history'.repeat(200))
  tool(b, 'a')
  b.add('note', 'working')
  b.add('note', 'waiting')
  tool(b, 'b', '错误甲')
  say(b, '第一段🌳')
  const first = wire(b.state())
  const another = wire(first)
  const pending = b.invoke('poll', options(first))
  say(b, '追加')
  tool(b, 'a', '迟到的结果')
  tool(b, 'b', '错误乙')
  say(b, '🌳')
  const delta = wire(await pending)
  assert.equal(delta.from, first.revision)
  assert.equal(delta.revision, first.revision + 4)
  assert.deepEqual(
    delta.changes.map((c) => c.index),
    [8, 4, 7]
  )
  assert.deepEqual(delta.changes[0], { index: 8, id: 'reply', offset: 5, append: '追加🌳' })
  assert.equal(delta.history, undefined)
  assert.equal(delta.items, undefined)
  assert.equal(JSON.stringify(delta).includes('historyhistory'), false)
  assert.deepEqual(delta, since(b, another))
  const current = mergeDelta(first, delta)
  assert.deepEqual(current, wire(b.state()))
  assert.equal(mergeDelta(current, delta), null)
  say(b, '！')
  assert.deepEqual(mergeDelta(another, since(b, another)), wire(b.state()))
  assert.deepEqual(mergeDelta(current, since(b, current)), wire(b.state()))
})

test('invalid baselines, offsets, identities and gaps reject the entire update before mutation', (t) => {
  const b = bench(t)
  tool(b, 'a')
  say(b, 'answer')
  b.session = { id: 'session' }
  const before = wire(b.state())
  tool(b, 'a', 'ready')
  say(b, '!')
  b.add('note', 'done')
  const fresh = since(b, before)
  for (const breakIt of [
    (d) => d.from++,
    (d) => d.from--,
    (d) => d.generation++,
    (d) => (d.id += '-other'),
    (d) => (d.root += '-other'),
    (d) => d.changes[1].offset++,
    (d) => (d.changes[0].item.id = 'other'),
    (d) => (d.changes[1].id = 'other'),
    (d) => d.changes[2].index++,
    (d) => d.changes.push(d.changes[0]),
    (d) => d.changes.pop(),
    (d) => d.length++,
  ]) {
    const delta = wire(fresh),
      client = wire(before)
    breakIt(delta)
    assert.equal(mergeDelta(client, delta), null)
    assert.deepEqual(client, before)
  }
  assert.deepEqual(mergeDelta(before, fresh), wire(b.state()))
})

test('history, plan, usage, approval and the first append are synchronized at independent cursors', (t) => {
  const b = bench(t)
  const first = wire(b.state())
  tool(b, 'edit')
  b.pending.set('request', {
    toolId: 'edit',
    id: 'request',
    reply: () => {},
    files: [],
    display: { files: [{ diff: '-old\n+new' }] },
  })
  b.changed()
  const middle = mergeDelta(first, since(b, first))
  assert.equal(middle.approval.id, 'request')
  b.answer('request', false)
  b.history = [{ id: 's', title: 'session' }]
  b.changed('history')
  b.update({ sessionUpdate: 'plan', entries: [{ status: 'completed', content: 'done' }] })
  b.update({ sessionUpdate: 'usage_update', used: 80, size: 120 })
  say(b, 'Hello')
  say(b, ' world')
  const result = mergeDelta(middle, since(b, middle))
  assert.deepEqual(result, wire(b.state()))
  assert.equal(result.items[0].approval, 'rejected')
  assert.equal(result.items[2].text, 'Hello world')
  const next = wire(b.state())
  b.update({ sessionUpdate: 'usage_update', used: 90, size: 120 })
  const info = since(b, next)
  assert.deepEqual(info.changes, [])
  assert.deepEqual(mergeDelta(next, info), wire(b.state()))
})

test('old clients, lost revisions and resetting the same session receive complete snapshots', async (t) => {
  const b = bench(t)
  b.add('note', 'old')
  const start = wire(b.state())
  for (let i = 0; i < 300; i++) say(b, '字')
  assert.deepEqual(since(b, start), wire(b.state()))
  const recent = wire(b.state())
  say(b, '!')
  assert.deepEqual(wire(await b.poll(recent.revision)), wire(b.state()))
  assert.deepEqual(wire(await b.invoke('poll', { ...options(recent), generation: 0 })), wire(b.state()))
  b.blank()
  say(b, 'fresh')
  assert.deepEqual(since(b, recent), wire(b.state()))
  const fresh = wire(b.state())
  b.reset(__dirname)
  assert.deepEqual(since(b, fresh), wire(b.state()))
})

test('dropped, duplicated and reordered responses converge on the canonical snapshot', (t) => {
  const b = bench(t)
  let seed = 73
  const pick = (n) => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n
  let current = wire(b.state())
  let delayed
  for (let i = 0; i < 500; i++) {
    const r = pick(23)
    if (r === 0) b.blank()
    else if (r < 8) tool(b, 'tool-' + pick(4), 'status ' + pick(6))
    else if (r === 8) b.add('user', 'next')
    else if (r === 9) b.update({ sessionUpdate: 'usage_update', used: i, size: 4096 })
    else say(b, 'a字' + i, 'r' + Math.floor(i / 20))
    if (pick(4) === 0) continue
    const reply = since(b, current)
    if (pick(5) === 1) {
      delayed = reply
      continue
    }
    current = reply.items ? reply : mergeDelta(current, reply)
    assert.deepEqual(current, wire(b.state()))
    if (delayed && !delayed.items) assert.equal(mergeDelta(current, delayed), null)
    delayed = null
  }
})
