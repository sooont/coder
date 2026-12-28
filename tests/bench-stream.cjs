'use strict'
// Offline replay of identical events through legacy and incremental responses.
// Count only UTF-8 JSON response bodies. No model, HTTP stack or renderer here.
const assert = require('node:assert/strict')
const os = require('node:os')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
process.env.CODER_HOME = path.join(os.tmpdir(), 'coder-bench-' + randomUUID())
const { Bench } = require('../lib/bench.cjs')
const { mergeDelta } = require('../web/stream.js')

const encode = (result) => JSON.stringify({ result })
function measure(history, frames = 64) {
  const b = new Bench(__dirname)
  try {
    b.session = { id: 'conversation', efforts: ['low', 'check'] }
    b.history = Array.from({ length: 40 }, (_, i) => ({
      id: 'conversation' + (i || ''),
      title: '历史讨论 ' + i,
      updated: '2026-10-22T15:10:00Z',
    }))
    for (let i = 0; i < history; i++) {
      if (i % 4 === 1)
        b.add('tool', '', String(i), {
          name: 'read',
          output: 'function compare(a,b){return a-b}\n'.repeat(48),
          status: i === 5 ? 'in_progress' : 'completed',
          rel: 'lib/analysis.cjs',
        })
      else
        b.add(
          i % 4 === 0 ? 'user' : 'assistant',
          '记录 ' + i + ' 检查函数，核对边界情况。'.repeat(6),
          String(i)
        )
    }
    b.busy = 'working'
    b.add('assistant', 'START', 'tail')
    let state = JSON.parse(encode(b.state())).result
    let fullBytes = 0,
      deltaBytes = 0
    for (let i = 0; i < frames; i++) {
      if (history > 5 && i === Math.floor(frames / 2))
        b.update({
          sessionUpdate: 'tool_call_update',
          toolCallId: '5',
          status: 'completed',
          content: [{ type: 'content', content: { type: 'text', text: 'DONE EARLY' } }],
        })
      b.update({
        sessionUpdate: 'agent_message_chunk',
        messageId: 'tail',
        content: { type: 'text', text: ' 字' + i },
      })
      const full = encode(b.state())
      const delta = encode(b.snapshot(state.revision, { generation: state.generation, delta: true }))
      fullBytes += Buffer.byteLength(full)
      deltaBytes += Buffer.byteLength(delta)
      state = mergeDelta(state, JSON.parse(delta).result)
      assert.ok(state)
      assert.deepEqual(state, JSON.parse(full).result)
    }
    return {
      history,
      frames,
      fullBytes,
      deltaBytes,
      reduction: (100 * (1 - deltaBytes / fullBytes)).toFixed(3) + '%',
    }
  } finally {
    b.dispose()
  }
}
console.table([0, 100, 500, 1000].map((n) => measure(n)))
