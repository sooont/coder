'use strict'
// An intentionally simple implementation, so a user can inspect actual CPU samples.
function countMatches(catalog, requests) {
  let matched = 0
  for (const id of requests) {
    for (let i = 0; i < catalog.length; i++) {
      if (catalog[i] === id) {
        matched++
        break
      }
    }
  }
  return matched
}

function makeBatch(count) {
  const ids = Array.from({ length: count }, (_, i) => i)
  const queries = Array.from({ length: count }, (_, i) => (i * 37) % (count * 2))
  return { ids, queries }
}
module.exports = { countMatches, makeBatch }

if (require.main === module) {
  const { ids, queries } = makeBatch(3200)
  const expected = queries.filter((id) => id < ids.length).length
  const begin = performance.now()
  do {
    if (countMatches(ids, queries) !== expected) throw new Error('Unexpected match count')
  } while (performance.now() - begin < 550)
}
