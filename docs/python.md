# Coder · Python 原生工作台

Coder 用 Python 实现命令行、会话、模型通信和桌面控件。桌面基于 PySide6 / Qt Widgets。大项目筛选可启用 C17 与 C++17 加速。运行不需要 Node.js、浏览器、WebView 或本地 Web 服务。

## Windows 安装

在可信的源码目录打开 PowerShell。已有 Python 3.11 或更高版本时运行

```powershell
.\Install-Python.ps1
```

也可以用 `uv` 创建 Python 环境。安装脚本优先使用 `uv`，否则使用本机 Python 和 pip。默认安装 C/C++ 编译工具到独立虚拟环境并在本地编译。传入 `-PythonOnly` 可以跳过加速库。脚本创建单独的 Coder Python 桌面入口，不会改动经典版的连接、会话和启动脚本。

## 从源码运行

在 Windows、Linux 或 macOS 的独立 Python 环境中运行

```sh
python -m pip install -e ".[native]"
python -m coder.build_native
python -m coder gui --project .
```

已有 C 和 C++ 编译器并提供 `cc`、`c++` 时也可只安装 `python -m pip install -e .`。编译器只在手动构建时使用。加速库只从当前安装包的固定路径加载。使用 `CODER_PY_ONLY=1` 可关闭额外加速。两种路径都用 Tree-sitter 做解析。主要测试平台为 Windows x64、Python 3.12。

## 模型连接

在「模型设置」里输入 OpenAI 兼容的 API Base URL、模型 ID 和密钥。例如本机服务可以填写 `http://127.0.0.1:8000/v1` 和实际的模型 ID。支持 Chat Completions 的 SSE 流和普通 JSON 返回。远端地址使用 HTTPS。连接不会自动跟随重定向。服务支持 JSON Schema 时，可在 `setup` 加 `--structured` 开启单行补齐和选区评审的结构化回复。加 `--no-structured` 切回普通文本协议。

```sh
coder setup --url http://127.0.0.1:8000/v1 --model my-model --context 8192
coder doctor --probe
coder gui --project .
```

密钥在提示时输入，不要放进命令行或仓库。Windows 用 DPAPI 按当前用户、地址和模型绑定保存。更换地址或模型需重新授权。其他平台可设置 `CODER_API_URL`、`CODER_MODEL`、`CODER_API_KEY`，可选 `CODER_CONTEXT`。当 URL 和模型环境变量同时存在时，它们优先于保存的连接。已有的 Coder 本机连接可通过设置或 `coder setup --existing` 切回。

## 让 Coder 读仓库

新对话和代码草稿共用一个聊天框。打开本机项目后，点击输入框下方的资料范围，选择「按需检索仓库」。显示「仓库只读」时，可以直接问「这个项目是做什么的」「多少是 C，多少是 Python」「这个函数在哪里被调用」。在同一段对话里，可以接着问「那它最后调了谁」。右侧打开文件后，提到「这个文件」可以让检索从当前位置开始。

- **读取范围**按本机项目绝对路径、模型地址和模型 ID 绑定。切换为「仅附目录摘要」或「不附项目资料」会关闭该仓库授权。选区引用优先于仓库检索。关闭检索不会清除已经写入对话的历史，想从空白上下文开始可按 Ctrl+N。
- **本机统计**读取工作区内存在的文件，包括 Git 跟踪和未忽略的新增文件。按扩展名分类，头文件单列，测试文件通过路径和名称识别。行数含空行与注释。目录有读取限制或达到 150,000 个候选时会标记部分结果。明确的文件数量问题可直接在本机回答，`stats` 不需要模型连接。
- **按需查证**会把筛选过的路径、语言统计、部分定义名称与相关代码行发送给当前模型。工作台可根据回答所需的信息，最多再进行三轮查询。工具支持查目录、搜字面量、按行读取、查看函数位置、列出 Git 改动文件和筛选静态热点。每轮对话最多引用八段源码。点击回复下方的来源可回到对应文件。Esc 停止当前请求。
- **边界**检索会跳过隐藏项、部分依赖和构建目录、被忽略文件、常见密钥文件和链接。单个源码文件须为 2 MiB 以内的 UTF-8 文本。文件名和内容过滤无法识别全部敏感资料，请只对适合交给该模型的代码库授权。在大型项目中，搜索和索引有预算。没有匹配时，可直接点名相对路径或引用选区。调用关系由模型根据片段解释，重要结论请点击来源核对。
- **只读工具**不能执行自定义命令、运行项目或修改文件。SSH 仍按独立的浏览与显式引用规则工作。临时授权可以在 CLI 使用 `--repo`，`--plain` 仅发送问题和会话历史，`--outline` 只附根目录摘要，`--ref` 只附指定行。

- **阅读重点**可以直接说「只看 Python，找出最值得读的千分之一」。聊天中的静态筛选默认排除测试，按筛选范围内的源码行数计算预算。点名 0.1% 或 1% 时只列对应范围。这里只能说明代码值得检查，实际耗时需要带行号的采样数据。

## 讨论与选区

- 直接在聊天框输入伪代码或半句需求。`print（ab)` 这类明确的标点错误会在本机提示。按 Ctrl+Enter 请求模型补齐，选中输入框里的行可以缩小范围。打字时不会发送请求，原文改变会使旧建议失效。没有关联文件时接收的补齐只留在输入框里。
- 在右侧选中关键代码后，点文件名旁的锁。可以先在聊天框写一句维护理由，再点锁并选择「把输入作为理由并保护」。保护记录单独保存在本机。修改其他行时保护范围会跟随移动。外部编辑导致文件版本不同，先核对版本再解除或重设保护。该约束只覆盖当前原生安装的写入和撤回操作。
- 可以直接描述问题。提到项目内文件或行号时，右侧会定位。重名时列出候选，`./main.py` 明确指定根目录。也可以按「只讨论原话」。
- 在文件预览里点击行号，按住 Shift 再点结束行。最多选择连续 120 行，点击「我来写」或按 Ctrl+E。上下文只读，草稿可以直接编辑。
- 按 Ctrl+Enter 主动询问。文件选区评审只附本次草稿、相对路径、行号和评审问题。聊天框里原先未发送的文字留在本机。要把它用作修改意图，点「附上原话」后按 Ctrl+Enter。
- 随时点「补一句」调整方向。例如，先说“空列表返回 0”，看过建议后再说“改成返回 None，保留参数名”。Coder 会带上你之前明确提供的要求，提醒模型优先采用最新补充。Coder 追问时，点「回答问题」。在原聊天框按 Enter 发送，或按 Esc 取消。回到草稿时还保留原选区、光标和撤销记录。说明文字不会插进文件。点「已附说明 ×」可以移除已附的要求。
- 例如，评审求平均值的函数时，空列表该返回零还是抛出异常由你决定。明确约定后，Coder 可以只建议把返回行改成 `return sum(values) / len(values) if values else 0`。如果代码已经清楚且满足约定，保留原文即可。
- 使用结构化评审时，模型选择保留、追问或建议修改。只有最后一种有机会显示接受按钮。两种协议都限制为一段，替换前后各最多 6 行。两端相同的上下文会自动缩短，插入或删除时会留下必要的定位行。普通文本协议中，若本机连接只返回可验证的单段替换而未提供依据，Coder 至多再请求一次评审。缺少理由或复核未通过时无法接受。
- Tab 接受到草稿，Esc 忽略或停止，Ctrl+Z 撤销。没有建议时 Tab 用于缩进。Ctrl+S 仅显示本机差异，点「确认写入」才会保存。文件内容变化时拒绝写入。文件标题右侧可撤回最近一次写入，撤回前再次核对版本。
- 模型没有写文件、执行命令或运行测试的工具。独立程序使用相同账户时仍可在 Coder 外修改文件。需要跨应用强制保护时，应使用独立账户和操作系统文件权限。
- Ctrl+N 新会话，Ctrl+P 查找文件，Ctrl+K 命令，Ctrl+B 切换左栏，Ctrl+Alt+B 切换项目栏。Enter 发送，Shift+Enter 换行，Esc 取消。
- 自定义连接默认不携带项目资料。可以单次引用、在设置中开启目录摘要，或为指定仓库开启按需检索。引用选区后可在输入框上方预览或移除。原有的本机连接对介绍项目的问题可以同时带 README 开头。开启目录摘要不会自动发送远程文件正文。
- 会话按项目和模型连接隔离。最近对话会作为上下文，自动附加的源码正文不会另存为会话资料。用户输入和模型回复可能包含代码。SQLite 数据库和本机设置位于 `~/.local/share/coder/native`。可用 `CODER_HOME` 指定完全独立的用户目录。

## 命令行

```sh
coder --version
coder source
coder ls --project .
coder stats --project . --lines
coder stats --project . --no-tests
coder ask --repo "查一下 complete_input 的调用者"
coder chat --repo
coder find main.py --project .
coder complete "遍历 scores，能被 3 整除时打印"
coder ask --outline "项目入口可能在哪里？"
coder ask --ref src/coder/cli.py:1-25 "这个入口依赖什么？"
coder suggest src/coder/cli.py:1-25 "核对一处值得改的细节"
coder write src/coder/cli.py:1-25
coder sessions
coder chat
coder gui --open src/coder/cli.py:12
```

`coder complete "print（ab)"` 可在没有模型时离线补齐明确的标点错误。`ask`、`chat`、`gui` 可以加 `--session ID` 继续同一项目和模型的会话。`chat` 接受 `/ref path:4-9`、`/new`、`/source`、`/exit`。`suggest` 只打印建议。`write` 把选区放入主窗口的聊天框。使用 Windows 安装脚本时运行 `~\.local\bin\coder-py.cmd`。激活虚拟环境后也可以把上述 `coder` 改为 `python -m coder`。

## 只读 SSH

只从用户目录的 `remote.json` 加载目标。使用已有 SSH 别名和已信任的主机，远程需要 Linux 和 Python 3。固定目录相对于远程家目录。示例文件如下。

```json
[
  {"name":"实验室","host":"lab","aliases":["lab"],"root":"work/model","project":"Model"},
  {"name":"工作机","host":"workstation","aliases":["work"],"choose":true,
   "drafts":true,"outline":["benchmark"]}
]
```

```sh
coder sites
coder ls --site work
coder gui --site work --folder benchmark
coder gui --site lab
```

名称或登记的别名可用于 `--site`。固定目录不能被对话替换。`choose` 允许选择一个可见的顶层目录。`drafts` 只允许在本机写草稿和复制，远程没有写回入口。`outline` 仅在对应模型也启用目录摘要时生效。摘要最多 36 个过滤后的根目录条目。连接后不会自动发送对话或文件。SSH 命令固定，路径通过标准输入传递，文件树会跳过链接、密钥文件、环境文件等。文件名过滤不能识别文件内容中的所有敏感数据，请在发送前检查引用。

## 热点和行号采样

```sh
coder focus --project .
coder focus --project . --profile samples.csv --json
coder focus --project . --stored
```

行号采样支持 CSV、JSON 数组或 `{"samples":[...]}`。`file` 是项目内相对路径，`line` 从 1 开始，`weight` 是正值，所有样本必须使用同一单位。可选 `sha256` 是将 CRLF 和 CR 转换为 LF 后的 UTF-8 内容摘要。

```csv
file,line,weight
src/compute.py,48,34
src/compute.py,53,9
src/io.cpp,72,17
```

阅读上限按实际纳入的源码行数计算，只选择能放入预算的完整函数。0.1% 和 1% 各自独立选择。样本归属最内层函数，权重占比包含未映射样本，嵌套函数不会作为两处重叠范围重复占用预算。静态排序用循环、同步、分配和数据搬运等特征，只提供待验证的线索。小仓库可能放不下完整候选。支持 Python、C、C++、CUDA、JS/TS、Go、Rust，跳过部分依赖和构建目录、过大或非 UTF-8 文件。CUDA 通过 C++ 语法恢复解析，需核对范围。

命令行报告会列出实际阅读行数和入选函数的采样权重。JSON 的每个阅读范围中，`used` 是已用行数，`share` 是入选函数占总权重的百分比，静态结果或无入选函数时为 `null`。

旧版 Focus 报告通过 `--stored` 或桌面「热点」读取，并逐个验证入选文件。该操作不重写旧报告。原有的高级采样转换、自动化 Build 和旧会话仍由经典版提供。两版保留独立历史。

## 测试

```sh
python -m pip install -e ".[test,native]"
python -m coder.build_native
python -m pytest -q
python -m ruff check src tests_python
```

测试使用临时项目、模拟模型和离屏 Qt。手动实测请使用独立副本，不要把本机设置、真实会话或私有采样提交到仓库。
