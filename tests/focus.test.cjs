'use strict'
const { test, after } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const os = require('node:os')
const zlib = require('node:zlib')
const { spawnSync } = require('node:child_process')
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'coder-focus-check-'))
const original = process.env.CODER_FOCUS_HOME
process.env.CODER_FOCUS_HOME = path.join(dir, 'cache')
after(() => {
  if (original == null) delete process.env.CODER_FOCUS_HOME
  else process.env.CODER_FOCUS_HOME = original
  fs.rmSync(dir, { force: true, recursive: true, maxRetries: 3 })
})
const core = require('../lib/focus/core.cjs')
const index = require('../lib/focus/indexer.cjs')
const prof = require('../lib/focus/profiles.cjs')
const rank = require('../lib/focus/rank.cjs')
const ev = require('../lib/focus/evidence.cjs')
const cli = require('../lib/focus/cli.cjs')
const { readPprof } = require('../lib/focus/pprof.cjs')
const { readRaw } = require('../lib/focus/cupti.cjs')
const { html } = require('../lib/focus/html.cjs')
const { asMarkdown } = require('../lib/focus/text.cjs')
const opts = { percent: 0.1, minShare: 1, limit: 12, lines: 20, jobs: 2 }
function project(name, files = {}) {
  const p = path.join(dir, name)
  fs.mkdirSync(p, { recursive: true })
  for (const [rel, data] of Object.entries(files)) write(p, rel, data)
  return core.real(p)
}
function write(p, rel, data) {
  const file = path.join(p, rel)
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, data)
  return file
}
const src = 'function burn(xs){\n  for(const x of xs) xs.indexOf(x)\n  return xs\n}\n'
const main = project('A 项目', {
  'src/a.js': src,
  'src/b.js': src,
  'entry.js': 'function begin(xs){ return burn(xs) }\n',
})
const data = project('inputs')
const profile = (rows, more = {}) => ({
  label: 'sample',
  format: 'json',
  metric: 'sample',
  unit: 'hits',
  total: 100,
  rows,
  ...more,
})
const hot = (n = 61) => ({ file: 'src/a.js', symbol: 'burn', line: 2, weight: n, caller: 'begin' })
const file = (name, payload) =>
  write(data, name, typeof payload === 'string' ? payload : JSON.stringify(payload))
const build = () => index.build(main, opts)
test('parallel hashing has the same manifest and notices an edit with the same length', async () => {
  const p = project('parallel')
  for (let i = 0; i < 370; i++) write(p, 'part-' + i + '.js', 'function v' + i + '(){return ' + i + '}\n')
  const sequential = core.list(p)
  assert.deepEqual(await core.parallelList(p), sequential)
  assert.deepEqual(await core.parallelList(p, false, 1), sequential)
  write(p, 'part-157.js', 'function v157(){return 158}\n')
  assert.notEqual((await core.parallelList(p)).digest, sequential.digest)
})
const meta = { schema: 'coder.focus/v1', metric: 'CPU', unit: 'ns', aggregation: 'self' }
test('inventory ignores tests, vendors, generated files and ineligible paths', () => {
  const p = project('exclusions', {
    'a.js': src,
    'tests/test.js': src,
    'vendors/x.js': src,
    'vendor/z.js': src,
    'build/b.js': src,
    '.ssh/w.js': src,
    'test_y.py': 'def x(): pass',
    'node_modules/a.js': src,
    'x.d.ts': src,
    'd.pb.h': 'int f(){}',
    'binary.cpp': Buffer.from([1, 0, 2]),
  })
  const inv = core.list(p)
  assert.deepEqual(
    inv.files.map((f) => f.rel),
    ['a.js']
  )
  assert.equal(inv.skips.binary, 1)
  assert.ok(core.list(p, true).files.length > 2)
  assert.ok(!core.list(p, true).files.some((f) => /\.ssh|node_modules/.test(f.rel)))
  assert.throws(() => core.sourcePath(p, '../inputs/no.js'), /非法/)
  assert.throws(() => core.sourcePath(p, 'C:/a.js'), /非法/)
  assert.equal(core.countLines('a\n\nx\n'), 3)
})
test('Git file set includes untracked sources and honors .gitignore', (t) => {
  const p = project('git', { 'a.js': src, 'generated-b.js': src, '.gitignore': 'generated-*.js\n' })
  const out = spawnSync('git', ['-C', p, 'init', '--quiet'], { windowsHide: true })
  if (out.error?.code === 'ENOENT') return t.skip('Git unavailable')
  assert.equal(out.status, 0)
  const inv = core.list(p)
  assert.equal(inv.policy, 'git')
  assert.deepEqual(
    inv.files.map((f) => f.rel),
    ['a.js']
  )
})
test('C++, CUDA, C#, Java, Python, Rust, Go, JS, TS and TSX AST spans', async () => {
  const p = project('languages', {
    'x.cpp': 'int cppfn(int i){return i;}',
    'x.cu': '__global__ void addGpu() { __syncthreads(); }',
    'x.cs': 'class X { public int CsFn(){return 0;} }',
    'X.java': 'class X { int javaFn(){return 1;} }',
    'x.py': 'def pyfn():\n    return 11\n',
    'x.rs': 'fn rustfn()->i32{12}',
    'x.go': 'package x\nfunc Gofn() int { return 42 }\n',
    'x.js': 'const jsfn = () => 0;',
    'x.ts': 'function tsfn(x:number) { return x }',
    'x.tsx': 'const tsxfn = () => <p/>;',
  })
  const db = await index.build(p, opts)
  assert.equal(db.summary.parseErrors, 0)
  assert.deepEqual(
    db.fns.map((f) => f.symbol).sort(),
    'cppfn addGpu CsFn javaFn pyfn rustfn Gofn jsfn tsfn tsxfn'.split(' ').sort()
  )
  assert.equal(db.fns.find((f) => f.symbol === 'addGpu').cuda, true)
})
test('content cache deduplicates identical bodies, checks hashes and normalizes CRLF', async () => {
  const p = project('cache project', { 'a.js': src, 'b.js': src })
  const a = await index.build(p, opts)
  write(p, 'b.js', src.replace(/\n/g, '\r\n'))
  const b = await index.build(p, opts)
  assert.equal(a.parsed, 1)
  assert.equal(b.parsed, 0)
  assert.equal(a.summary.digest, b.summary.digest)
  write(p, 'a.js', src.replace('xs.indexOf', 'xs.includes'))
  const c = await index.build(p, opts)
  assert.equal(c.parsed, 1)
  assert.notEqual(c.summary.digest, b.summary.digest)
})
test('name-only overload, missing symbols and wrong lines never get a free match', async () => {
  const db = await build(),
    loc = rank.locator(db)
  assert.equal(loc.match({ symbol: 'burn' }).fn, undefined)
  assert.equal(loc.match({ file: 'entry.js' }).fn, undefined)
  assert.equal(loc.match({ kind: 'v8', file: 'entry.js', line: 1, symbol: '' }).fn, undefined)
  assert.equal(loc.match({ file: 'src/a.js', symbol: 'other', line: 2 }).fn, undefined)
  assert.equal(loc.match({ file: 'src/a.js', line: 200 }).fn, undefined)
  assert.equal(loc.match({ file: 'src/a.js', line: 2 }).fn.symbol, 'burn')
  assert.equal(loc.match({ ...hot(), sha256: '0'.repeat(64) }).fn, undefined)
  assert.equal(loc.match({ ...hot(), file: '/elsewhere/folder/nonexistent/a.js' }).fn, undefined)
})
test('remote prefix excludes unrelated absolute paths and handles duplicate relative suffixes', async () => {
  const db = await build(),
    loc = rank.locator(db, '/repo')
  assert.equal(loc.match({ file: '/repo/src/a.js', line: 2 }).fn.file, 'src/a.js')
  assert.equal(loc.match({ file: '/external/src/a.js', line: 2 }).fn, undefined)
  const p = project('ambiguous', { 'a/src/a.js': src, 'b/src/a.js': src })
  const ambiguous = rank.locator(await index.build(p, opts))
  assert.equal(ambiguous.match({ file: '/other/src/a.js', line: 2 }).fn, undefined)
})
test('V8 helpers without a source URL stay unattributed, even for a unique name', async () => {
  const p = project('browser', {
    'server.cjs': 'function json(x) { return JSON.stringify(x) }\n',
    'web.js': 'function render(x) { return x + 1 }\n',
    'cuda.cu': '__global__ void compute() {}\n',
  })
  const db = await index.build(p, opts)
  const { rows } = prof.v8({
    nodes: [
      { id: 1, callFrame: { functionName: 'res.json', url: '', lineNumber: 8 }, hitCount: 40 },
      { id: 2, callFrame: { functionName: 'render', url: 'web.js', lineNumber: 0 }, hitCount: 60 },
    ],
  })
  const report = ev.analyze(db, null, [profile(rows)], opts)
  assert.equal(report.reported, 100)
  assert.equal(report.mapped, 60)
  assert.equal(report.budgets[0].share, 60)
  assert.deepEqual(
    report.budgets[0].selected.map((x) => x.symbol),
    ['render']
  )
  assert.match(report.unmatched[0].name, /V8.*json/)
  assert.equal(report.unmatched[0].share, 40)
  const loc = rank.locator(db)
  assert.equal(loc.match({ kind: 'cuda', symbol: 'compute' }).fn.file, 'cuda.cu')
  assert.equal(loc.match({ kind: 'cuda', symbol: 'json' }).fn, undefined)
})
test('unknown cost remains in the denominator, correct caller and sampled line are retained', async () => {
  const db = await build()
  const report = ev.analyze(db, null, [profile([hot(42), { symbol: 'unknown', weight: 40 }])], opts)
  assert.equal(report.reported, 82)
  assert.equal(report.mapped, 42)
  const b = report.budgets[0]
  assert.equal(b.share, 42)
  assert.equal(b.selected[0].observedLines[0].line, 2)
  assert.equal(b.selected[0].callers[0].symbol, 'begin')
  assert.equal(b.selected[0].anchors.find((a) => a.line === 2).kind, '采样行')
  assert.equal(b.selected[0].anchors[0].code, undefined)
})
test('a comparison checks both manifests and catches same-length edits to either one', async () => {
  const p = project('verify target', { 'src/a.js': src })
  const ref = project('verify reference', { 'src/a.js': src })
  const report = ev.analyze(
    await index.build(ref, opts),
    await index.build(p, opts),
    [profile([hot()])],
    opts
  )
  cli.emit(core.reportDir(p), report)
  const ok = await cli.verified(p)
  assert.equal(ok.root, p)
  write(ref, 'src/a.js', src.replace('indexOf', 'replace'))
  await assert.rejects(cli.verified(p), /参考源码已变更/)
  write(ref, 'src/a.js', src)
  write(p, 'src/a.js', src.replace('indexOf', 'replace'))
  await assert.rejects(cli.verified(p), /项目源码已变更/)
})
test('source drift is excluded, line shifts follow an identical body', async () => {
  const db = await build(),
    ws = [profile([hot()])]
  const p = project('change', { 'src/a.js': '// moved\n\n' + src })
  const shifted = ev.analyze(db, await index.build(p, opts), ws, opts)
  const row = shifted.budgets[0].selected[0]
  assert.equal(row.state, 'surroundings')
  assert.equal(row.observedLines[0].line, 4)
  assert.equal(row.observedLines[0].referenceLine, 2)
  write(p, 'src/a.js', src.replace('indexOf', 'push'))
  const changed = ev.analyze(db, await index.build(p, opts), ws, opts)
  assert.equal(changed.budgets[0].functions, 0)
  assert.match(changed.deferred[0].causes.join(','), /改变/)
  assert.throws(() => ev.analyze(db, null, [profile([hot()], { digest: '1'.repeat(64) })], opts), /摘要/)
})
test('select on the first windows only, then validate on a shifted workload', async () => {
  const db = await build()
  const ws = [profile([hot(60)]), profile([hot(80)]), profile([{ symbol: 'begin', weight: 100 }])]
  const r = ev.analyze(db, null, ws, opts),
    b = r.budgets[0]
  assert.equal(b.holdout.train, 70)
  assert.equal(b.holdout.validation, 0)
  assert.equal(b.holdout.found, 0)
  assert.equal(b.selected[0].support, 2)
  assert.match(r.deferred[0].causes.join(''), /多数窗口/)
})
test('no profile means no performance claims or extrapolated speedups', async () => {
  const db = await build(),
    s = ev.analyze(db, null, [], opts)
  assert.equal(s.observed, false)
  assert.equal(s.budgets[0].share, null)
  assert.equal(s.budgets[0].selected[0].share, null)
  assert.match(asMarkdown(s), /真实负载/)
  assert.equal(rank.select(db.summary, s.candidates, { limit: 12, percent: 0.1 }).functions, 0)
})
test('budget caps function count and physical lines, with inclusive union', () => {
  const summary = { lines: 10000, definitions: 2000 }
  const rows = [
    [1, 8],
    [7, 10],
    [15, 16],
  ].map(([start, end], i) => ({ id: i, file: 'a', start, end, share: 30 - i }))
  const b = rank.select(summary, rows, { percent: 0.1, limit: 12 })
  assert.equal(b.maxCount, 2)
  assert.equal(b.maxLines, 10)
  assert.equal(b.used, 10)
  assert.equal(b.functions, 2)
  assert.equal(
    rank.unionLength([
      [10, 18],
      [2, 12],
      [2, 3],
      [20, 20],
    ]),
    18
  )
})
test('a pair of smaller hot functions can cover more measured time than a single large one', () => {
  const rows = [
    [9, 40],
    [5, 32],
    [5, 27],
  ].map(([end, share], i) => ({ id: i, file: String(i), start: 1, end, share }))
  const b = rank.select({ lines: 1000, definitions: 100 }, rows, { lines: 10, limit: 2 })
  assert.equal(b.selection, 'coverage')
  assert.equal(b.share, 59)
  assert.deepEqual(
    b.selected.map((x) => x.id),
    [1, 2]
  )
})
test('frontier optimizer compared with exhaustive subsets over deterministic random fixtures', () => {
  let seed = 82373
  const rand = (n) => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n
  for (let i = 0; i < 100; i++) {
    const rows = Array.from({ length: 8 }, (_, id) => ({
      id,
      file: String(id),
      start: 1,
      end: rand(15) + 1,
      share: rand(15) + 1,
    })).sort((a, b) => b.share - a.share)
    const lines = rand(38) + 1,
      limit = rand(6) + 1
    const b = rank.select({ lines: 1000, definitions: 100 }, rows, { lines, limit })
    let optimum = 0
    for (let mask = 1; mask < 256; mask++) {
      const pick = rows.filter((_, i) => mask & (1 << i))
      if (pick.length > limit || pick.reduce((n, f) => n + f.end, 0) > lines) continue
      optimum = Math.max(
        optimum,
        pick.reduce((n, f) => n + f.share, 0)
      )
    }
    assert.equal(b.share ?? 0, optimum)
    assert.ok(b.used <= lines && b.functions <= limit)
  }
})
test('folded is self only, retains caller and file location', () => {
  const w = prof.folded('start;begin;burn [src/a.js:2] 45\nmain;src/b.js:3 55')
  assert.deepEqual(w.rows[0], { weight: 45, symbol: 'burn', file: 'src/a.js', line: 2, caller: 'begin' })
  assert.equal(w.rows[1].line, 3)
  assert.equal(w.rows.length, 2)
})
test('Nsight CSV keeps quoted templates and converts units without trusting percent columns', () => {
  const s =
    'Generating...\nTime (%),Total Time (us),Instances,Name\n5,"1,225.5",22,"void ns::cuda_x<float, 4>(int, int)"'
  const w = prof.nsys(s)
  assert.equal(w.rows[0].weight, 1225500)
  assert.equal(rank.bare(w.rows[0].symbol), 'cuda_x')
  assert.equal(rank.bare('_Z17mul_mat_vec_q_moeIL9ggml_type16ELi2ELb1EEvPKv'), 'mul_mat_vec_q_moe')
  assert.throws(() => prof.nsys(s.replace('us', '?')), /单位/)
})
test('custom profile rejects overlapping self totals, bad digest and duplicate or mixed windows', () => {
  const make = (r, more = {}) => file('profile.json', { ...meta, windows: [{ rows: r }], ...more })
  assert.throws(() => prof.load(make([hot()], { aggregation: 'total' })), /self/)
  assert.throws(() => prof.load(make([hot(-1)])), /负权重/)
  assert.throws(() => prof.load(make([hot()], { digest: 'x' })), /摘要/)
  assert.throws(() => prof.validate(profile([hot(101)])), /大于总量/)
  const a = make([hot()]),
    b = file('other.folded', 'x;y 300')
  assert.throws(() => prof.readProfiles({ profiles: [a, a] }), /重复/)
  assert.throws(() => prof.readProfiles({ profiles: [a, b] }), /混合/)
  assert.throws(() => prof.readProfiles({ profiles: [a], windows: [1, 2] }), /不存在/)
  const c = file('routes.json', {
    ...meta,
    windows: [
      { width: 1, rows: [hot()] },
      { width: 4, rows: [hot(33)] },
    ],
  })
  assert.throws(() => prof.readProfiles({ profiles: [c] }), /并发/)
  assert.equal(prof.readProfiles({ profiles: [c], width: 4 })[0].rows[0].weight, 33)
})
test('V8 zero-based site is a declaration only and inactive frames do not count', () => {
  const w = prof.v8({
    nodes: [
      { id: 1, callFrame: { functionName: 'begin', lineNumber: 0 }, children: [2] },
      { id: 2, callFrame: { functionName: 'burn', lineNumber: 0, url: 'src/a.js' } },
    ],
    samples: [2, 2, 2],
  })
  assert.equal(w.rows.length, 1)
  assert.equal(w.rows[0].weight, 3)
  assert.equal(w.rows[0].caller, 'begin')
  assert.equal(w.rows[0].line, 1)
})
test('pprof profile.proto: gzip, packed samples, inline leaves, metric selection, unknown locations', () => {
  const v = (n) => {
    const arr = []
    do {
      arr.push((n & 127) | (n >= 128 ? 128 : 0))
      n = Math.floor(n / 128)
    } while (n)
    return Buffer.from(arr)
  }
  const join = (...xs) => Buffer.concat(xs)
  const num = (i, n) => join(v(i * 8), v(n))
  const msg = (i, ...xs) => {
    const buf = join(...xs)
    return join(v(8 * i + 2), v(buf.length), buf)
  }
  const type = (a, b) => msg(1, num(1, a), num(2, b))
  const fn = (i, n, s) => msg(5, num(1, i), num(2, n), num(4, s))
  const line = (f, l) => msg(4, num(1, f), num(2, l))
  const data = join(
    type(1, 2),
    type(3, 4),
    msg(2, msg(1, v(5)), msg(2, v(3), v(3333))),
    msg(2, msg(1, v(99)), msg(2, v(2), v(120))),
    msg(4, num(1, 5), line(17, 2), line(16, 3)),
    fn(17, 5, 7),
    fn(16, 6, 7),
    ...['', 'samples', 'count', 'cpu', 'nanoseconds', 'burn', 'begin', 'src/a.js'].map((t) =>
      msg(6, Buffer.from(t))
    )
  )
  const out = readPprof(zlib.gzipSync(data))
  assert.equal(out.rows[0].symbol, 'burn')
  assert.equal(out.rows[0].caller, 'begin')
  assert.equal(out.rows[0].weight, 3333)
  assert.equal(prof.validate(out).total, 3453)
  assert.equal(readPprof(data, 'samples').rows[0].weight, 3)
  assert.throws(() => readPprof(data, 'wall'), /维度/)
  assert.throws(() => readPprof(Buffer.alloc(5)), /legacy/)
  assert.throws(() => readPprof(data.subarray(0, -2)), /截断/)
})
test('raw CUPTI clips across both edges, discards CPU runtime, deduplicates GPU busy and checks missing records', () => {
  const input = file('tiny.cupti.json', '{}'),
    at = 1000000000000000000n
  file('tiny.labels', 'T 0 ' + at + '\nL 1 K _Z3fooIL9ggml_type16ELi2ELb1EEv\nL 2 M 1 0 0\nL 3 R launch\n')
  const records = [
    [30, 55, 1],
    [5, 25, 1],
    [18, 33, 2],
    [12, 50, 3],
  ]
  const raw = Buffer.alloc(32 * records.length)
  records.forEach(([a, b, label], i) => {
    raw.writeBigUInt64LE(at + BigInt(a), i * 32)
    raw.writeBigUInt64LE(at + BigInt(b), i * 32 + 8)
    raw.writeUInt32LE(label, i * 32 + 24)
  })
  write(data, 'tiny.records', raw)
  const doc = { windows: [{ width: 2, startNs: '10', endNs: '40' }] }
  const w = readRaw(input, doc)[0]
  assert.deepEqual(w.accounting, { busy: 30, copy: 15, other: 0, kernel: 25, idle: 0, overlap: 10 })
  assert.equal(w.kernelStarts, 1)
  assert.equal(w.kernelCount, 2)
  assert.equal(w.rows[0].symbol, 'foo')
  assert.equal(w.rows[0].breakdown[0].weight, 25)
  assert.throws(() => readRaw(input, { ...doc, recordsSha256: '0'.repeat(64) }), /摘要/)
  fs.appendFileSync(path.join(data, 'tiny.labels'), 'D 1\n')
  assert.throws(() => readRaw(input, doc), /丢失/)
})
test('render and bridge treat code and user-provided strings as data, not executable templates', async () => {
  const p = project('special', { 'mod.js': src, '$bad.js': src })
  const db = await index.build(p, opts)
  const w = profile(
    [
      { ...hot(53), file: 'mod.js' },
      { ...hot(47), file: '$bad.js' },
    ],
    { label: '</script><script>throw "oops"</script>' }
  )
  const r = ev.analyze(db, null, [w], opts)
  const page = html(r)
  assert.equal(page.includes('</script><script>'), false)
  assert.equal(page.includes(p), false)
  assert.equal(ev.excerpt('const api_key = "abcdeF123"'), undefined)
  cli.emit(core.reportDir(p), r)
  const ctx = JSON.parse(Buffer.from(cli.bridge(p), 'base64').toString('utf8'))
  assert.equal(ctx.commands.focus.agent, 'discuss')
  assert.equal(ctx.commands.focus.subagent, false)
  assert.match(ctx.commands.focus.template, /mod\.js/)
  assert.doesNotMatch(ctx.commands.focus.template, /\$bad|oops|indexOf/)
  assert.equal((ctx.commands.focus.template.match(/\$ARGUMENTS/g) || []).length, 1)
  assert.equal(cli.bridge(main), '')
  write(p, 'other.js', 'function unrelated(){return 4}')
  assert.throws(() => cli.bridge(p), /变更/)
})
test('CLI distinguishes new settings, read-only operations, invalid budgets and mixed modes', () => {
  assert.equal(cli.parse(['--root', main, '--percent', '1']).configure, true)
  assert.ok(!cli.parse(['--root', main, '--json']).configure)
  assert.equal(cli.parse(['ask', '2', '检查语义', '--root', main]).question, '检查语义')
  assert.throws(() => cli.parse(['--percent', '0']), /百分比/)
  assert.throws(() => cli.parse(['--limit', '-1']), /正整数/)
  assert.throws(() => cli.parse(['--static', '--profile', 'x']), /不能/)
  assert.throws(() => cli.parse(['show', '2', '--percent', '1']), /已有报告/)
  assert.throws(() => cli.parse(['--reference', main]), /须与/)
})
test('experiments distinguish numerical drift, timing noise and reproducibility without adding hotness', async () => {
  const { attach, summarize, decisions } = require('../lib/focus/trials.cjs')
  const db = await build(),
    r = ev.analyze(db, null, [profile([hot(42)])], opts)
  const pair = { controlUs: 100, variantUs: 80, elements: 80, different: 0, maxAbs: 0 }
  const c = {
    file: 'src/a.js',
    symbol: 'burn',
    line: 1,
    site: 2,
    siteHash: core.sha(src.split('\n')[1].trim()),
    width: 6,
    shape: 'x8',
    control: 'W=2',
    variant: 'W=1',
    pairs: [pair, pair, { ...pair, different: 1, maxAbs: 1e-7 }],
  }
  const trial = (more) =>
    file('trials.json', { schema: 'coder.trials/v1', digest: db.summary.digest, cases: [c], ...more })
  attach(r, db, trial())
  assert.equal(r.budgets[0].share, 42)
  assert.match(decisions(r), /需决定数值容差/)
  const f = r.budgets[0].selected[0]
  f.trials.push({ ...f.trials[0], site: 3, shape: 'Q6_K 2048×8192' })
  const one = cli.discussion(r, 1, '只讨论 L2 的调度')
  assert.match(one, /L2 \| for\(const x of xs\)/)
  assert.match(one, /关键路径.*未知/)
  assert.doesNotMatch(one, /Q6_K/)
  const other = cli.discussion(r, 1, '分析 Q6_K 2048 x 8192 的结果')
  assert.match(other, /L3 \| return xs/)
  assert.doesNotMatch(other, /x8 ·/)
  for (const q of ['比较 L2 与 L3', '概述候选', '查 L23 的条件', '检查 ax8y']) {
    const general = cli.discussion(r, 1, q)
    assert.match(general, /x8 ·/)
    assert.match(general, /Q6_K 2048×8192/)
  }
  assert.equal(summarize({ ...c, pairs: [pair, pair, { ...pair, variantUs: 120 }] }).verdict, '先复核波动')
  assert.equal(summarize({ ...c, pairs: [pair, pair, pair] }).verdict, '可安排复测')
  assert.equal(summarize({ ...c, pairs: [{ ...pair, variantUs: 110 }] }).verdict, '保留对照')
  assert.throws(() => attach(r, db, trial({ digest: '0'.repeat(64) })), /摘要/)
  assert.throws(() => attach(r, db, trial({ cases: [{ ...c, siteHash: '0'.repeat(64) }] })), /调用点/)
  assert.throws(() => attach(r, db, trial({ cases: [{ ...c, line: 2 }] })), /无法唯一/)
  assert.throws(() => summarize({ ...c, variant: '$ARGUMENTS' }), /参数/)
  assert.throws(() => summarize({ ...c, pairs: [{ ...pair, different: 90 }] }), /比对/)
  assert.throws(() => summarize({ ...c, pairs: [{ ...pair, maxAbs: 1e-7 }] }), /误差/)
})
test('candidate numbers are stable across budgets even when a large function enters between two smaller ones', async () => {
  const more = Array.from({ length: 991 }, (_, i) => 'function t' + i + '(){return ' + i + '}').join('\n')
  const p = project('cross-budget', {
    'a.js':
      'function large(){\n return 1\n}\nfunction small(){ return 0 }\n' +
      more +
      '\n' +
      more.replaceAll('function t', 'function u'),
  })
  const db = await index.build(p, opts)
  const ws = [
    profile([
      { symbol: 'large', weight: 70 },
      { symbol: 'small', weight: 30 },
    ]),
  ]
  const report = ev.analyze(db, null, ws, { ...opts, lines: undefined })
  const [a, b] = report.budgets
  assert.equal(a.selected[0].symbol, 'small')
  assert.equal(b.selected[0].symbol, 'large')
  assert.equal(b.selected[0].number, 2)
  assert.equal(a.selected[0].number, b.selected[1].number)
  assert.match(cli.discussion(report, 2), /large/)
  cli.emit(core.reportDir(p), report)
  assert.match(Buffer.from(cli.bridge(p), 'base64').toString(), /2 large/)
})
test('capture metadata retains only aligned bounds, counters and digests', () => {
  const { bounds, create } = require('../lib/focus/capture.cjs')
  const log = JSON.stringify({
    summary: { tag: 'foo', n: 2, offset: 7, case: 'code', prompt: 'ignored content' },
    rows: [
      { first: 1, last: 3, head: 'unrelated' },
      { first: 2, last: 4, token: 'discard' },
    ],
  })
  const w = bounds(log, 'foo')
  assert.deepEqual(w, [{ width: 2, offset: 7, workload: 'code', startNs: '2150000000', endNs: '2900000000' }])
  const dir = project('prepare inputs')
  const req = write(dir, 'requests.jsonl', log)
  write(dir, 'foo.labels', 'T 0 0\nL 0 K burn\n')
  const row = Buffer.alloc(32)
  row.writeBigUInt64LE(2200000000n)
  row.writeBigUInt64LE(2250000000n, 8)
  const records = write(dir, 'foo.records', row)
  const out = create(records, req, main, 'foo')
  assert.doesNotMatch(fs.readFileSync(out, 'utf8'), /unrelated|ignored|discard/)
  assert.equal(prof.load(out)[0].accounting.kernel, 50000000)
  assert.throws(() => create(records, req, main, 'foo'), /已经存在/)
  assert.throws(() => bounds(log, 'missing'), /未找到/)
})
