'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { execFile } = require('node:child_process')
const { promisify } = require('node:util')
const { HOME, settings, patchSettings, focusEnv } = require('./profile.cjs')
const { check, real, reportDir, sha } = require('./focus/core.cjs')

// Run only this shipped example. Never execute an input project to obtain a profile.
async function sample() {
  const parent = path.join(HOME, 'examples')
  fs.mkdirSync(parent, { recursive: true, mode: 0o700 })
  const root = real(fs.mkdtempSync(path.join(parent, 'catalog-')))
  const source = path.resolve(__dirname, '../examples/catalog.cjs')
  const dest = path.join(root, 'catalog.cjs')
  fs.copyFileSync(source, dest, fs.constants.COPYFILE_EXCL)
  const digest = sha(fs.readFileSync(source))
  const dir = reportDir(root)
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 })
  const files = []
  for (let i = 0; i < 3; i++) {
    check(sha(fs.readFileSync(dest)) === digest, '示例源码已变更。')
    const name = 'run-' + (i + 1) + '.cpuprofile'
    await promisify(execFile)(
      process.execPath,
      ['--cpu-prof', '--cpu-prof-dir=' + dir, '--cpu-prof-name=' + name, dest],
      { cwd: root, windowsHide: true, timeout: 15000, env: { ...process.env, NODE_OPTIONS: '' } }
    )
    files.push(path.join(dir, name))
  }
  check(sha(fs.readFileSync(dest)) === digest, '示例源码已变更。')
  await require('./focus/cli.cjs').run([
    '--root',
    root,
    '--lines',
    '20',
    ...files.flatMap((file) => ['--profile', file]),
  ])
  const old = settings()
  if (!old.demo) patchSettings({ demo: root })
  focusEnv()
  console.log('\n本机 V8 示例，已采样 3 个窗口。此项目的结果仅用于学习。')
  console.log('coder gui "' + root + '"')
  return root
}
module.exports = { sample }
