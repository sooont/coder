'use strict'

// Validate every entry before changing the shared list. Callers discard a
// rejected delta and request a fresh snapshot. Offsets use JS string units.
function mergeDelta(current, delta) {
  const { from, length, changes, ...next } = delta
  if (
    !current ||
    current.revision !== from ||
    !Number.isSafeInteger(next.revision) ||
    next.revision <= from ||
    current.generation !== next.generation ||
    current.root !== next.root ||
    (current.id && current.id !== next.id) ||
    !Number.isSafeInteger(length) ||
    !Array.isArray(changes) ||
    (next.history !== undefined && !Array.isArray(next.history))
  )
    return null
  const items = current.items
  let size = items.length
  const replacements = new Map()
  for (const change of changes) {
    const index = change?.index
    if (!Number.isSafeInteger(index) || index < 0 || index > size || replacements.has(index)) return null
    const old = items[index]
    if (change.item) {
      const item = change.item
      if (!item.type || (old && (old.id !== item.id || old.type !== item.type))) return null
      if (index === size) size++
      replacements.set(index, item)
    } else {
      if (
        !old ||
        old.id !== change.id ||
        typeof old.text !== 'string' ||
        old.text.length !== change.offset ||
        typeof change.append !== 'string'
      )
        return null
      replacements.set(index, { ...old, text: old.text + change.append })
    }
  }
  if (size !== length) return null
  for (const [index, item] of replacements) items[index] = item
  return { ...next, items, history: next.history ?? current.history }
}

if (typeof module === 'object') module.exports = { mergeDelta }
