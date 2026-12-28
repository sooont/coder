'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { execFile, spawn } = require('node:child_process')
const { promisify } = require('node:util')
const { HOME } = require('./profile.cjs')
const { check } = require('./focus/core.cjs')
const run = promisify(execFile)
const win = process.platform === 'win32'

async function launch(command, args) {
  // The command here is the user's browser. SW_HIDE also suppresses Edge's first app window.
  const child = spawn(command, args, { windowsHide: false, stdio: 'ignore', detached: true })
  await new Promise((resolve, reject) => {
    child.once('error', () => reject(new Error('未能启动本机浏览器。')))
    child.once('spawn', () => {
      child.unref()
      resolve()
    })
  })
}
function browser() {
  if (!win) return null
  const bases = [process.env['ProgramFiles(x86)'], process.env.ProgramFiles, process.env.LOCALAPPDATA].filter(
    Boolean
  )
  for (const file of ['Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe'])
    for (const base of bases) if (fs.existsSync(path.join(base, file))) return path.join(base, file)
  return null
}
async function openURL(target, window = false) {
  const url = new URL(target)
  check(
    url.protocol === 'file:' || (url.protocol === 'http:' && url.hostname === '127.0.0.1'),
    '无效的本地地址'
  )
  const exe = window && browser()
  if (exe)
    return launch(exe, [
      '--user-data-dir=' + path.join(HOME, 'window'),
      '--app=' + url.href,
      '--window-size=1480,956',
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-sync',
      '--disable-background-networking',
      '--disable-features=msEdgeFirstRunExperience,msEdgeSignin',
    ])
  if (win) return launch('rundll32.exe', ['url.dll,FileProtocolHandler', url.href])
  return launch(process.platform === 'darwin' ? 'open' : 'xdg-open', [url.href])
}
async function choose(root, file = false) {
  check(win, '此平台请直接输入绝对路径。')
  const script = [
    "$ErrorActionPreference='Stop'",
    '[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)',
    'Add-Type -AssemblyName System.Windows.Forms',
    '[System.Windows.Forms.Application]::EnableVisualStyles()',
    '$parent=[System.Windows.Forms.Form]::new()',
    '$parent.ShowInTaskbar=$false',
    '$parent.Opacity=0',
    '$parent.TopMost=$true',
    '$parent.Show()',
    file
      ? "$d=[System.Windows.Forms.OpenFileDialog]::new();$d.InitialDirectory=$env:CODER_PICK_ROOT;$d.Title='Coder - Open profile'"
      : "$d=[System.Windows.Forms.FolderBrowserDialog]::new();$d.Description='Coder - Open project';$d.SelectedPath=$env:CODER_PICK_ROOT;$d.ShowNewFolderButton=$true",
    'if($d.ShowDialog($parent) -eq [System.Windows.Forms.DialogResult]::OK){[Console]::Write(' +
      (file ? '$d.FileName' : '$d.SelectedPath') +
      ')}',
    '$d.Dispose()',
    '$parent.Dispose()',
  ].join('\n')
  try {
    const r = await run('powershell.exe', ['-NoProfile', '-STA', '-Command', script], {
      env: { ...process.env, CODER_PICK_ROOT: root },
      windowsHide: true,
      timeout: 5 * 60000,
    })
    return r.stdout.trim()
  } catch {
    throw new Error('未能启动文件选择器。可以直接输入绝对路径。')
  }
}
module.exports = { choose, openURL, browser }
