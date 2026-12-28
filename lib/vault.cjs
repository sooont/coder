'use strict'
const fs = require('node:fs')
const { createHash } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const { check } = require('./focus/core.cjs')

// Secret bytes travel over anonymous pipes. Only DPAPI ciphertext goes to settings.
function protect(input, binding, encrypt) {
  check(process.platform === 'win32', '此系统请使用 CODER_API_KEY 和 CODER_API_URL 环境变量。')
  check(/^[0-9a-f]{24}$/.test(binding), '无效的模型连接')
  const code = [
    "$ErrorActionPreference='Stop'",
    'Add-Type -AssemblyName System.Security',
    '$data=[Convert]::FromBase64String([Console]::In.ReadToEnd())',
    "$salt=[Text.Encoding]::ASCII.GetBytes('coder-" + binding + "')",
    '$out=[Security.Cryptography.ProtectedData]::' +
      (encrypt ? 'Protect' : 'Unprotect') +
      '($data,$salt,[Security.Cryptography.DataProtectionScope]::CurrentUser)',
    '[Console]::Out.Write([Convert]::ToBase64String($out))',
  ].join('\n')
  const result = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', code], {
    input: input.toString('base64'),
    windowsHide: true,
    timeout: 10000,
    encoding: 'utf8',
  })
  check(result.status === 0 && result.stdout?.trim(), 'Windows 无法处理密钥，请在当前账户重新输入。')
  return Buffer.from(result.stdout.trim(), 'base64')
}
function seal(text, binding) {
  return protect(Buffer.from(text), binding, true).toString('base64')
}
function resolve(file, binding) {
  const { custom: s } = JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\ufeff/, ''))
  const match = createHash('sha256')
    .update(s.baseURL + '\n' + s.model)
    .digest('hex')
    .slice(0, 24)
  check(binding === match, '连接已切换，请重新打开会话')
  if (s.sealed) return protect(Buffer.from(s.sealed, 'base64'), binding, false).toString('utf8')
  if (process.env.CODER_API_KEY && process.env.CODER_API_URL?.replace(/\/+$/, '') === s.baseURL)
    return process.env.CODER_API_KEY
  return 'local-no-key'
}
if (require.main === module) {
  try {
    process.stdout.write(resolve(process.argv[2], process.argv[3]))
  } catch {
    process.stderr.write('Coder connection unavailable\n')
    process.exitCode = 1
  }
}
module.exports = { seal, resolve }
