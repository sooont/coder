# Coder

[English](README.md) · [最新版本](https://github.com/sooont/coder/releases/latest) · [从源码构建](docs/python.md) · [参与开发](CONTRIBUTING.md)

Coder 是给程序员用的原生桌面和命令行助手。一个聊天框里可以直接写代码、贴半截伪代码、问问题、随时改口。需要动文件时，先看草稿和差异，最后由你确认写入。

![在同一轮协作里把 result 改成 pending，再改成 ready_ids，右侧同步显示未保存的选区](docs/desktop.png)

## 下载

| 系统 | 安装包 | 便携版 |
| --- | --- | --- |
| Windows x64 | [下载安装程序](https://github.com/sooont/coder/releases/latest/download/Coder-Windows-x64-Setup.exe) | [ZIP](https://github.com/sooont/coder/releases/latest/download/Coder-Windows-x64.zip) |
| Linux x64 | [DEB](https://github.com/sooont/coder/releases/latest/download/Coder-Linux-x64.deb) | [tar.gz](https://github.com/sooont/coder/releases/latest/download/Coder-Linux-x64.tar.gz) |
| macOS Apple 芯片 | [DMG · arm64](https://github.com/sooont/coder/releases/latest/download/Coder-macOS-arm64.dmg) | |
| macOS Intel 芯片 | [DMG · x64](https://github.com/sooont/coder/releases/latest/download/Coder-macOS-x64.dmg) | |

[SHA-256 校验值](https://github.com/sooont/coder/releases/latest/download/SHA256SUMS.txt) · [历史版本和 Python wheel](https://github.com/sooont/coder/releases)

桌面包自带 Python、Qt Widgets 和 C/C++ 加速模块，无需 Java、Node.js 或浏览器。Windows 安装包未做发布者签名，macOS 为本机签名，未做 Apple 公证。安装要求和命令行位置见[安装说明](docs/python.md)。

## 开始使用

1. 按 `Ctrl+O` 选项目，`Ctrl+P` 找文件。左右面板按需展开，默认只保留一个输入框。
2. 点顶部的设置图标或按 `Ctrl+,`。填入兼容 OpenAI Chat Completions 的 Base URL、模型名和可选 API Key。支持 HTTPS 和本机 HTTP 地址。下载包不带模型权重和账号密钥。
3. 在聊天框下方选择资料范围。想让 Coder 自己找代码，选「按需检索仓库」。还要用终端、文档、联网等工具，选「完整访问」。模型会收到本次请求需要的资料，运行命令前请先检查内容。
4. 输入「把 reader.py 里的 result 改成 pending」，接着说「还是叫 ready_ids」。右侧预览会跟着变化。按 `Ctrl+S` 看差异，点「确认写入」才会把草稿写进源文件。

Windows 使用当前账户加密自定义密钥。Linux 和 macOS 在本次运行中保留输入的密钥。也可以使用 `CODER_API_URL`、`CODER_MODEL` 和 `CODER_API_KEY` 环境变量。模型地址与模型名同时设置后会优先于界面配置。

## 快捷键

| 操作 | 快捷键 |
| --- | --- |
| 发送消息、输入换行 | `Enter`、`Shift+Enter` |
| 对右侧选区动手写 | `Ctrl+E` |
| 按当前输入补齐、接受显示中的补齐 | `Ctrl+Enter`、`Tab` |
| 撤销草稿、预览差异 | `Ctrl+Z`、`Ctrl+S` |
| 展开会话、切换项目面板 | `Ctrl+B`、`Ctrl+Alt+B` |
| 新会话、命令面板 | `Ctrl+N`、`Ctrl+K` |

macOS 的 Ctrl 组合键对应 Command。工具和草稿使用同一个聊天框。通过右侧锁按钮可以保护特定代码段，保护范围只覆盖 Coder 自身的编辑流程。

## 只看最值得读的部分

```sh
coder stats --lines
coder focus
coder focus --profile samples.csv
coder chat --repo
coder write src/reader.py:12-19
```

文件统计和热点筛选可以离线运行。Coder 用源码总行数的 **0.1% 和 1%** 作为两档阅读上限，挑选能完整放下的函数。没有采样时，循环、同步、数据搬运等特征只能提供排查线索。导入行级采样后可按实际权重排序。

[采样格式](docs/profiles.md) · [架构与权限](docs/architecture.md) · [第三方说明](THIRD_PARTY.md) · [MIT 许可](LICENSE)
