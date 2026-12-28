# Coder 中文指南

[English](README.md) · [实现与数据流](docs/architecture.md) · [采样格式](docs/profiles.md) · [验证和贡献](CONTRIBUTING.md)

Coder 把终端和图形工作台接在同一套 OpenCode 会话上。你可以先用性能采样缩小阅读范围，点开具体行，再和模型讨论是否值得改。默认从只读讨论开始。

## 我来写

在本机项目里打开一个文件，点行号，按住 Shift 点结束行，再点 **我来写**。也可以从终端运行 `coder write web/stream.js:5-19`。左侧是你自己的选区草稿，灰色上下文只读。可以不使用模型直接手写并预览。

| 操作 | 效果 |
| --- | --- |
| Ctrl+Enter | 请 Coder 核对一个具体问题。只在主动请求时发出 |
| Tab | 焦点在代码框并且有可用建议时采纳到草稿，其他时候缩进 |
| Esc | 忽略这条建议，或从差异预览回到草稿 |
| Ctrl+Z | 在代码框中撤销刚采纳的建议 |
| 再推敲 | 把上一条建议放进可编辑的反馈，补充反例后再发 |
| Ctrl+S | 预览差异。点击 **确认写入** 才会保存到本机 |

选区为 1 至 120 行。请求建议时，只发送选区草稿、相对路径、行号和你填写的问题。模型没有文件和命令工具。每次只提供一处可采纳的替换，替换前后各不超过 6 行。改动草稿或问题后，旧建议失效。若其他程序改了文件，先复制草稿，再重新打开文件核对。建议需要自行验证。模型请求和回复可能保存在本机 OpenCode 历史中。

这个流程与 Build 分开。切换到 Build 后仍可以批准工具修改和命令执行。其他程序的写权限由操作系统管理。远程文件始终只读，可按连接单独开启本机草稿。

## 一次完整的使用流程

1. 在项目根目录运行 `coder gui`。也可以点左上角的项目名，换到另一个本机目录。
2. 打开右边的“热点”，点“分析项目”。有采样就选文件。没有采样可以先做静态筛查。小项目可以把行数设为 200。
3. 选 0.1% 或 1% 的阅读预算。点候选函数检查文件、行号、采样窗口和未覆盖的部分。有配对微基准时，先看它对应的输入和输出差异。
4. 点“讨论此处”，改好问题后发送。比如 `/focus 1 哪个条件必须保持？给一个最小反例。`
5. 在“文件”里点文件名，点行号并按住 Shift 选择多行，再点“引用到对话”。引用带有版本信息，文件改变后需要重新选择。
6. 自己动手时选 **我来写**。需要工具提出编辑或运行测试时再切到 Build，逐项核对。只有看到真实的退出码和测试输出，才算完成验证。
7. 在同一目录执行 `coder sessions`，用 `coder resume` 接着聊。图形端点左侧的会话标题可以打开终端里的历史记录。换界面之前先让上一轮执行结束。

要直接打开某段讨论，复制 `coder sessions` 列出的编号，再运行 `coder gui --session 编号`。可以加 `--project 目录` 指定项目，窗口以只读模式打开。

模型有时会在检索中用完步骤，或在长对话中压缩上下文失败。此时可以点 **带问题新聊**。原会话保留，上一个问题和本轮附带的引用进入新草稿，由你检查后发送。从历史恢复的消息可能已把引用展开为文本，请先确认内容仍然有效。

![脚本化测试模型请求纠正单行实现，OpenCode 等待确认](docs/review.png)

### 阅读预算怎样解释

默认按物理源码行数和具名函数数量同时限额，两个上限都向下取整。完整函数超出限额时不会截断。嵌套函数共享的源码行只计一次。默认最多列 12 项。小仓库可能一个函数也装不下，可改用 `--lines 200`。

**0.1% 表示你愿意读多少代码。** 它不能保证找全瓶颈。采样只能说明这次负载下观察到了什么。缓存、并发、硬件、编译参数和数值容差都可能改变优化选择。只有静态信号时，界面明确标记“待测”。详见[采样格式与证据边界](docs/profiles.md)。

## 安装

Windows x64 需要 Node.js 22 以上、npm、Git 和浏览器。解压源码后，在该目录的 PowerShell 中运行

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
coder setup
```

安装在当前用户的 `.local` 目录。安装器优先复用已配置的 OpenCode，否则会下载并校验 Windows x64 版 2.6.7。可以传 `-EnginePath D:\tools\opencode.exe` 显式指定。新终端会读取更新后的 PATH。

桌面和开始菜单中的 **Coder** 打开最近项目的图形工作台，**Coder CLI** 打开终端。首次使用时，在设置里填写模型服务的 Base URL、API Key、模型 ID 和真实上下文长度。服务应支持 OpenAI Chat Completions、流式响应与工具调用。地址通常以 `/v1` 结尾，去掉 `/chat/completions`。

桌面窗口通过临时本机地址连接后台。请用快捷方式启动，收藏旧地址无法重新启动服务。若提示连接中断，先保留未发的草稿。仍未恢复时，双击桌面 Coder 或运行 `coder gui --last`，再从左侧打开历史会话。远程窗口用 `coder gui --remote --last`。后台会在浏览器暂停轮询但窗口连接仍然存在时保持运行。

Windows 下会把填写的密钥用当前用户的 DPAPI 加密。更换模型或地址后需要重新填写。若使用无认证的本机服务，可以留空。其他平台可用 `CODER_API_URL` 与 `CODER_API_KEY` 环境变量，地址要与图形界面一致。选择外部模型服务时，提示、引用代码和工具结果可能离开本机。

如果原来已有名为 `coder` 的工具，安装器会停止。可在源码目录直接使用以下方式，保留原命令。

```powershell
npm ci --ignore-scripts
$env:CODER_ENGINE = 'D:\tools\opencode.exe'
node bin/coder.cjs setup
node bin/coder.cjs gui D:\projects\example
```

## 文件树跟随对话

在输入框中写 `打开 web/stream.js:9`，右侧会展开父目录并定位第 9 行。点高亮文件即可预览。用 `帮我看 web/stream.js 第 9 行，漏了一次更新会怎样？` 可以一边定位一边提问。文件名不唯一时，请从候选里点选，或用 `./` 明确指定项目根目录。含空格的路径请加引号。

你点名的文件优先。没有点名时，文件树跟随本轮成功的读取操作。切换面板、搜索或手动浏览后，模型在这一轮的后续读取不会抢走你的选择。

### 可选的远程只读目录

如果已有可非交互登录的 SSH 别名，在本机的 `%USERPROFILE%\.local\share\coder\remote.json` 保存一份配置。使用 `CODER_HOME` 时放在该目录中。`host` 是本机已有的可信主机别名。`root` 是相对于远端用户主目录的项目路径。不要填密码或密钥。远程主机需要 Linux 和 Python 3。

```json
{
  "name": "开发机",
  "aliases": ["devbox"],
  "host": "my-dev-host",
  "root": "projects/sample",
  "project": "Sample"
}
```

在图形端输入 `打开开发机`，或运行 `coder gui --remote`。也可点左上角项目名选择远程目录。远程会话和本机项目分开，右侧的“返回本机”会回到切换前的项目。

多个目标可以写成列表。旧的单项配置仍然有效。`--remote` 进入第一个固定目录，`coder gui --site 实验机` 按名称或别名进入对应项目或选择器。

```json
[
  {"name":"开发机","host":"my-dev-host","root":"projects/sample","aliases":["devbox"]},
  {"name":"实验机","host":"my-lab-host","choose":true,"drafts":true}
]
```

可以直接说“打开实验机我们一起改个函数”，也可以说“想看 main.py 第 8 行，帮我切到实验机”。界面在本机匹配已配置的名称和别名，保留要做的事。遇到多台机器、引用或含义不明的输入，输入框旁给出选项。可以继续补充、选目标或只讨论原话。识别有局限，项目菜单也能直接选择机器。

`choose` 选择模式会读取远程主目录下可见的一级文件夹名称，供你选定一个项目。它和固定的 `root` 二选一。`drafts` 默认为关闭。开启后，在预览里选行，点“我来写 · 本机草稿”，可在本机编辑，按需发送草稿请模型评审。预览后可以复制所选草稿。远端不提供写入操作。

远程面板只列目录、查找文件、预览不超过 2 MiB 的 UTF-8 文本。浏览文件不会自动把源码交给模型。讨论前点行号，按 Shift 选多行，点“引用到对话”，检查后再发送。发送时会复核文件版本。模型会收到你发送的问题和引用，OpenCode 在本机保存会话。远程模式禁用 Build、改动和热点分析。

## 常用命令

| 命令 | 用途 |
| --- | --- |
| `coder` 或 `coder D:\projects\repo` | 打开 OpenCode 终端 |
| `coder gui` 或 `coder gui --last` | 打开当前目录或最近项目 |
| `coder gui --session ses_…` | 在图形端继续指定会话 |
| `coder gui --remote` | 浏览已配置的远程项目 |
| `coder gui --site 名称` | 按本机配置选择目标 |
| `coder write src/main.js:12-18` | 在图形界面打开选区草稿 |
| `coder suggest src/main.js:12-18 "检查上界"` | 在终端只读评审已保存的选区，显示一条建议 |
| `coder gui --no-open` | 在前台提供本机网页，私密链接仅供本机浏览器使用，Ctrl+C 关闭 |
| `coder doctor` | 核对引擎、ACP 版本和当前项目的会话。自定义服务需另用 `ask` 实测 |
| `coder setup` | 更换连接 |
| `coder ask "用户请求经过哪些函数？"` | 只读问答 |
| `coder review "检查边界和遗漏的测试"` | 只读审阅 |
| `coder sessions`、`coder resume ses_…` | 列出、恢复会话 |
| `coder sample` | 对随包示例做三轮本机 V8 采样，不运行用户项目 |
| `coder focus demo show 1` | 查看本机示例的第一项 |
| `coder focus demo chat` | 在示例目录打开终端 |
| `coder focus --profile cpu.cpuprofile` | 导入真实 CPU 采样 |
| `coder focus --static` | 刷新静态线索，会替换该项目的最新报告 |
| `coder focus show 1`、`coder focus decisions` | 查看证据、时间和数值差异 |
| `coder focus ask 1 "这个优化会改变什么？"` | 带候选证据只读提问 |
| `coder focus open` | 打开离线 HTML 报告 |
| `coder focus help` | 查看完整选项 |

图形端可以按 Ctrl+K 打开命令面板，Ctrl+I 新建会话，Enter 发送，Shift+Enter 换行。输入 `@` 引用源码。输入 `/hotpath` 追踪路径、`/compare` 比较方案、`/measure` 设计实验、`/recheck` 复核判断。`/focus 1` 使用已有报告。终端的 `/focus` 在进入项目时加载，源码变更后请重新分析并重开终端。

## 人工控制和局限

- Discuss 限制为只读文件、搜索和列目录。Build 可以提议修改或运行命令。GUI 仅提供本次允许和拒绝。终端沿用 OpenCode 原生权限窗口。若只想放行一步，选择仅本次允许。
- 审批后的命令使用当前系统账户的权限。检查命令、工作目录和参数。关掉窗口或停止生成不会撤销已经执行的操作。
- “改动”展示 Git 根目录中的文本差异。GUI 能撤回当前窗口中最近 15 次可核对的已有文件修改。撤回前需要再次确认，文件后来被改过就停止。新建文件、终端操作以及外部程序的副作用需要单独处理。
- 浏览器端显示项目内 2 MiB 以内的 UTF-8 文件，最多同时引用 5 段，每段 120 行，合计约 8500 个字符。真实输入还受模型上下文限制。
- 会话、报告和设置保存在本机。报告可能含路径、函数名和代码片段。请勿直接公开这些文件或窗口链接。Coder 不用模型回答替代编译、单测或性能测量。

## 更新与卸载

重新运行安装器会创建新的版本目录并切换入口。没有修改过的旧版本会留在本机。先关闭工作窗口再更新。若曾手工改动启动器，安装器会保留该文件并停止。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1 -WhatIf
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1
```

卸载脚本只移除登记过且摘要仍一致的启动器和快捷方式。保留源文件、已装版本、连接、历史和采样。自定义安装目录要传入与安装时相同的 `-Prefix`。

本项目与 [OpenCode](https://github.com/anomalyco/opencode) 团队及 [Coder 云开发平台](https://github.com/coder/coder) 各自独立。采用 [MIT](LICENSE)，依赖见[第三方说明](THIRD_PARTY.md)。
