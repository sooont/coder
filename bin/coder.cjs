#!/usr/bin/env node
'use strict'
const path = require('node:path')
const fs = require('node:fs')
const { spawn } = require('node:child_process')
const { pathToFileURL } = require('node:url')
const { once } = require('node:events')
const { check, reportDir } = require('../lib/focus/core.cjs')
const profile = require('../lib/profile.cjs')
const { Client, errorText } = require('../lib/acp.cjs')
const { openURL } = require('../lib/desktop.cjs')
const version = require('../package.json').version
process.stdout.on('error', (error) => {
  if (error.code === 'EPIPE') process.exit(0)
  throw error
})
const usage = `
  Coder  ${version}  ·  从源码到可核对的改动

  coder [目录]                       打开终端，默认 Discuss
  coder gui [目录]                   打开图形工作台
  coder gui --last                   继续最近的项目
  coder gui --session ses_…          直接打开本项目的指定会话
  coder gui --remote                 打开本机已配置的只读远程项目
  coder gui --site 名称              选择已配置的远程机器或项目
  coder source                       显示本机 Coder 源码路径
  coder write lib/file.js:12-18      打开选区草稿，按 Tab 采纳建议
  coder suggest lib/file.js:12-18    只读评审选区，可追加一个问题
  coder setup                        图形化设置 API 地址、密钥和模型
  coder ask "问题"                    只读提问
  coder review "问题"                 只读审查，聚焦风险与测试
  coder sessions                     本项目的会话列表
  coder resume [ses_…]               在终端继续指定会话或最近一次
  coder focus [help]                 采样分析和静态筛查
  coder sample                       运行内置的 V8 采样示例
  coder focus show 1                 查看候选证据
  coder focus ask 1 "先改哪里？"       讨论候选
  coder doctor                       检查引擎、模型和本机连接
  coder version                      版本信息

  通用选项  --project 目录  或  --last
  图形选项  --no-open 在前台启动本机网页，终端中的临时链接请勿分享
  讨论命令  /hotpath  /compare  /measure  /recheck  /focus 1
  切到 Build 可申请编辑与运行命令。由你逐项确认。
`
function parse(argv) {
  const args = argv.slice()
  const flags = new Set(['--last', '--no-open', '--foreground'])
  const opts = {}
  for (let i = 0; i < args.length;) {
    if (args[i] === '--') {
      args.splice(i, 1)
      break
    }
    if (flags.has(args[i])) {
      opts[args[i].slice(2)] = true
      args.splice(i, 1)
    } else if (args[i] === '--write' && args[0] === '_window') {
      check(args[i + 1] && !opts.write, '请选择一处要写的代码。')
      opts.write = args[i + 1]
      args.splice(i, 2)
    } else if (args[i] === '--site' && ['gui', '_window'].includes(args[0])) {
      check(args[i + 1] && !args[i + 1].startsWith('-') && !opts.site, '--site 需要一个目标名称。')
      opts.site = args[i + 1]
      args.splice(i, 2)
    } else if (args[i] === '--remote' && ['gui', '_window'].includes(args[0])) {
      opts.remote = true
      args.splice(i, 1)
    } else if (args[i] === '--session' && ['gui', '_window'].includes(args[0])) {
      check(
        !opts.session && /^\w[\w-]{0,199}$/.test(args[i + 1] || ''),
        '--session 需要一个有效的会话编号。可用 coder sessions 查看。'
      )
      opts.session = args[i + 1]
      args.splice(i, 2)
    } else if (args[i] === '--project') {
      check(args[i + 1], '--project 缺少目录')
      opts.project = args[i + 1]
      args.splice(i, 2)
    } else i++
  }
  let cmd = args.shift() || 'terminal'
  if (cmd === '--help' || cmd === '-h') cmd = 'help'
  if (cmd === '--version' || cmd === '-v') cmd = 'version'
  if (cmd === 'gui' || cmd === 'setup' || cmd === '_window') {
    if (args.length && !opts.project) opts.project = args.shift()
    check(!args.length, '图形工作台只需一个项目目录。')
  } else if (
    ![
      'terminal',
      'resume',
      'sessions',
      'version',
      'source',
      'doctor',
      'focus',
      'sample',
      'help',
      'ask',
      'review',
      'write',
      'suggest',
    ].includes(cmd)
  ) {
    check(!args.length && !opts.project && fs.existsSync(cmd), '未知命令。运行 coder help 查看帮助。')
    opts.project = cmd
    cmd = 'terminal'
  }
  check(!opts.last || !opts.project, '--last 不能和明确指定的目录一起用。')
  check(!opts.site || !(opts.remote || opts.session || opts.write), '--site 只能单独选择目标。')
  const root = profile.folder(opts.last ? profile.last() : opts.project || process.cwd())
  return { cmd, args, opts, root }
}
async function engine(root, c, args, overlay) {
  const exe = profile.findEngine()
  check(exe, '未安装 OpenCode。请运行安装脚本或指定 CODER_ENGINE。')
  await profile.ensureOnline(c)
  profile.remember(root)
  // A one-shot request already has its prompt. Do not wait for an inherited pipe to reach EOF.
  const stdio = args[0] === 'run' ? ['ignore', 'inherit', 'inherit'] : 'inherit'
  const child = spawn(exe, args, { cwd: root, stdio, env: profile.environment(c, overlay) })
  const guard = () => {}
  process.on('SIGINT', guard)
  try {
    const [code, signal] = await once(child, 'exit')
    process.exitCode = code ?? (signal === 'SIGINT' ? 130 : 1)
  } finally {
    process.off('SIGINT', guard)
  }
}
async function sessions(root, c) {
  const client = new Client(root, c)
  try {
    await client.open()
    return await client.sessions()
  } finally {
    client.finish()
  }
}
async function terminal(root, c, id, strict = false) {
  if (!c) return gui(root, { setup: true })
  let overlay
  const cli = require('../lib/focus/cli.cjs')
  try {
    const hasReport = fs.existsSync(path.join(reportDir(root), 'report.json'))
    const encoded = hasReport ? cli.bridge(root, await cli.verified(root)) : ''
    if (encoded) overlay = JSON.parse(Buffer.from(encoded, 'base64').toString('utf8'))
    else if (strict) throw new Error('当前项目没有可讨论的候选。')
  } catch (e) {
    if (strict) throw e
    console.error('Coder · 已停用旧的 /focus。' + errorText(e))
  }
  await engine(root, c, ['--standalone', ...(id ? ['--session', id] : [])], overlay)
}
async function ask(root, c, text, review = false, focus = false) {
  check(c, '请先运行 coder setup 配置模型。')
  check(text.trim(), '请写出要讨论的问题。')
  const mode = review ? 'plan' : 'discuss'
  const model = focus ? c.focusModel : c.config.agents?.[mode]?.model || c.model
  return engine(root, c, [
    'run',
    '--standalone',
    '--agent',
    mode,
    '--model',
    model,
    '--title',
    text.trim().slice(0, 56),
    '--',
    text,
  ])
}
async function analyze(args, root) {
  const cli = require('../lib/focus/cli.cjs')
  if (args[0] !== 'demo' && !args.includes('--root')) args = [...args, '--root', root]
  const o = cli.parse(args.slice())
  if (o.mode === 'chat') return terminal(o.root, profile.connection(), null, true)
  if (o.mode === 'ask') {
    const r = await cli.verified(o.root)
    const prompt = cli.discussion(r, o.index || 1, o.question)
    console.log(cli.itemText(r, o.index || 1) + '\n\n以下为模型讨论。')
    return ask(o.root, profile.connection(), prompt, false, true)
  }
  if (o.mode === 'open') {
    await cli.verified(o.root)
    const file = path.join(reportDir(o.root), 'report.html')
    check(fs.existsSync(file), '未找到报告。')
    return openURL(pathToFileURL(file).href)
  }
  return cli.run(args)
}
async function windowServer(root, options) {
  const { start } = require('../lib/server.cjs')
  profile.remember(root)
  const app = await start(root, {
    persistent: !!options['no-open'],
    session: options.session,
    remote: options.remote,
    site: options.site,
    write: options.write,
  })
  process.once('SIGINT', app.close)
  process.once('SIGTERM', app.close)
  if (options['no-open']) {
    console.log(app.bootstrap + (options.setup ? '!setup' : ''))
    return
  }
  try {
    await openURL(app.bootstrap + (options.setup ? '!setup' : ''), true)
    if (process.send) {
      process.send({ ready: true })
      process.disconnect()
    }
  } catch (e) {
    app.close()
    throw e
  }
}
async function gui(root, options) {
  if (options['no-open'] || options.foreground) return windowServer(root, options)
  const args = [__filename, '_window', root]
  if (options.remote) args.push('--remote')
  if (options.site) args.push('--site', options.site)
  if (options.write) args.push('--write', options.write)
  if (options.session) args.push('--session', options.session)
  const child = spawn(process.execPath, args, {
    env: { ...process.env, CODER_SETUP: options.setup ? '1' : '' },
    detached: true,
    windowsHide: true,
    stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
  })
  await new Promise((resolve, reject) => {
    const fail = (message) => {
      clearTimeout(timer)
      reject(
        new Error(
          typeof message === 'string' ? message : '窗口启动失败。运行 coder gui --no-open 查看本机入口。'
        )
      )
    }
    const timer = setTimeout(fail, options.session ? 150000 : options.remote ? 32000 : 20000)
    child.once('error', fail)
    child.once('exit', fail)
    child.once('message', (msg) => {
      if (!msg.ready) return fail(msg.error)
      child.off('exit', fail)
      clearTimeout(timer)
      child.unref()
      resolve()
    })
  })
  console.log('Coder · ' + root)
}
async function main(argv) {
  const { cmd, opts, root, args } = parse(argv)
  profile.focusEnv()
  if (cmd === 'version') return console.log('Coder ' + version)
  if (cmd === 'help') return console.log(usage)
  if (cmd === 'source') {
    const source = profile.sourceRoot()
    check(source, '没有找到源码目录，请核对安装来源。')
    return console.log(source)
  }
  if (cmd === 'sample') return require('../lib/sample.cjs').sample()
  if (cmd === 'focus') return analyze(args, root)
  if (cmd === 'write' || cmd === 'suggest') {
    const writer = require('../lib/author.cjs')
    const ref = writer.reference(root, args[0])
    if (cmd === 'write') {
      check(args.length === 1, '请指定一个选区。')
      return gui(root, { ...opts, write: args[0] })
    }
    const draft = writer.section(root, ref).text
    const { note, change, warning } = await writer.advise(root, profile.connection(), {
      ref,
      draft,
      focus: args.slice(1).join(' '),
    })
    const print = (text) =>
      console.log(text.replace(/[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, ''))
    print(note)
    if (warning) print(warning)
    if (change) {
      print('L' + change.from + '–' + change.to + ' · 建议，未写入')
      print('- ' + change.before.replaceAll('\n', '\n- ') + '\n+ ' + change.after.replaceAll('\n', '\n+ '))
    }
    return
  }
  if (cmd === '_window') return windowServer(root, { ...opts, setup: process.env.CODER_SETUP === '1' })
  if (cmd === 'gui' || cmd === 'setup') return gui(root, { ...opts, setup: cmd === 'setup' })
  const c = profile.connection()
  if (cmd === 'doctor') {
    console.log(
      'Coder ' + version + '  ·  ' + process.version + '  ·  ' + process.platform + ' ' + process.arch
    )
    const installed = profile.verifyEngine(profile.findEngine())
    console.log(
      'OpenCode ' +
        installed +
        (installed !== profile.engineVersion ? '  ·  已验证版本 ' + profile.engineVersion : '')
    )
    check(c, '请运行 coder setup 完成模型配置。')
    console.log(c.label + '  ·  ' + c.model)
    const client = new Client(root, c)
    try {
      await client.open()
      console.log('ACP v' + client.info.protocolVersion + '  ·  项目会话 ' + (await client.sessions()).length)
    } finally {
      client.finish()
    }
    if (c.health) {
      await profile.ensureOnline(c)
      console.log('本机服务可用')
    } else console.log('自定义模型已配置。用 coder ask 验证实际响应。')
    console.log(root)
    return
  }
  if (cmd === 'ask' || cmd === 'review') return ask(root, c, args.join(' '), cmd === 'review')
  if (cmd === 'resume' || cmd === 'sessions') {
    check(c, '请先用 coder setup 配置模型。')
    const list = await sessions(root, c)
    if (cmd === 'sessions') {
      console.log(
        list
          .map((s) =>
            [s.id, s.updated?.slice(0, 16).replace('T', ' '), s.title.replace(/[\x00-\x1f\x7f]/g, ' ')].join(
              '   '
            )
          )
          .join('\n') || '暂无会话'
      )
      return
    }
    const id = args[0] || list[0]?.id
    check(args.length <= 1 && id && list.some((x) => x.id === id), '在此项目中找不到该会话。')
    return terminal(root, c, id)
  }
  return terminal(root, c)
}
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    if (process.send) {
      process.send({ ready: false, error: errorText(e) })
      process.disconnect()
    }
    console.error('Coder · ' + errorText(e))
    process.exitCode = 1
  })
module.exports = { main, parse }
