'use strict'

// ACP may replay an internal compaction message as ordinary assistant text.
// Recognize its envelope at a message boundary, including across split chunks.
// Leave inline mentions and code samples in ordinary replies alone.
const open = '<conversation-checkpoint>'
const close = '</conversation-checkpoint>'
class ReplyStream {
  constructor() {
    this.reset()
  }
  reset() {
    this.id = null
    this.pending = ''
    this.mode = 'prefix'
    this.checkpoint = false
    this.failed = ''
  }
  end() {
    const text = this.mode === 'prefix' && this.pending.trim() ? this.pending : ''
    this.id = null
    this.pending = ''
    this.mode = 'prefix'
    return text
  }
  feed(id, text) {
    this.id = id || this.id
    if (this.mode === 'visible') return text
    let value = this.pending + text
    this.pending = ''
    while (true) {
      if (this.mode === 'skip') {
        const end = value.indexOf(close)
        if (end < 0) {
          this.pending = value.slice(1 - close.length)
          return ''
        }
        value = value.slice(end + close.length)
        this.mode = 'prefix'
      }
      const head = value.trimStart()
      if (head.length < open.length && open.startsWith(head)) {
        this.pending = head ? value : value.slice(-80)
        return ''
      }
      if (!head.startsWith(open)) {
        this.mode = 'visible'
        return value
      }
      this.checkpoint = true
      this.mode = 'skip'
      value = head.slice(open.length)
    }
  }
}

function missingReply(items, start, checkpoint) {
  for (let i = items.length - 1; i >= start; i--) {
    const item = items[i]
    if (item.type === 'user') break
    if (item.type === 'assistant' && item.text.trim()) return ''
    if (item.type === 'tool') {
      if (/tools are disabled on the last step/i.test(item.output || ''))
        return '检索已用完本轮步骤，模型还没有给出结论。请缩小问题范围，或选中关键代码再问。'
      return '最后一次工具调用后没有收到模型回复。可以选中关键代码，带上问题重新讨论。'
    }
  }
  if (checkpoint) return '模型只返回了上下文摘要，没有给出结论。请减少引用，或带上问题重新讨论。'
  return '模型没有返回可显示的消息，请核对服务的工具调用和流式输出支持。'
}

module.exports = { ReplyStream, missingReply }
