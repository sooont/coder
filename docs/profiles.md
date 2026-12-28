# 采样与证据

## 先确定分母

| 输入 | 默认计算 | 注意 |
| --- | --- | --- |
| Node、Chrome `.cpuprofile` | V8 叶帧样本数 | 缺少源码路径的帧保留在总样本数中，列为未归因。JIT 内联可能让样本归到调用者 |
| Go 或其他符号化 pprof，`.pprof`、`.pb.gz` | 叶位置的采样权重 | 用 `--metric cpu` 等指定采样类型，未解析的权重留在分母中 |
| 折叠栈 `.folded` | 每条栈最末帧的权重 | 一行如 `main;parse;decode 190`，或 `main;src/file.c:47 20` |
| Nsight Systems `cuda_gpu_kern_sum` 的 CSV | 每个内核总时间除以全部内核总时间 | 不能当成墙钟时间或 GPU 利用率 |
| 自定义 CUPTI 活动流 | 内核活动与窗口交集的时长除以窗口长度 | 活动会重叠，合计可能超过 100% |
| `coder.focus/v1` | 自定义互斥权重 | 同一窗口的所有记录必须使用同一单位 |

输入文件上限为 256 MiB。压缩 pprof 解压也有限额。大规模活动记录应先按需要的窗口导出。不要把同一运行的原始明细和摘要同时导入。`.nsys-rep` 需先导出 CSV。

```powershell
coder focus --profile cpu.pb.gz --metric cpu --percent 1
coder focus --profile a.cpuprofile --profile b.cpuprofile --profile c.cpuprofile --lines 200
coder focus --profile kernels.csv --reference D:\src\at-capture --prefix /srv/build/src
coder focus --profile run.cupti.json --width 4 --windows 1,2,3
```

`--reference` 指定采样版本的源文件夹。`--prefix` 对应采样机的源目录前缀。引用不同版本时，只把能唯一匹配且函数体未变的观测映射到目标项目。调用上下文、编译选项和输入仍可能不同。`--trials` 附加配对实验，独立于排名。`--out` 可另存到一个空目录。分析会更新本机的项目报告，调整条件时应重新提供原始采样。

## 通用 JSON

用 `coder focus digest` 取得采样时的清单摘要，作为顶层可选字段 `digest`。不提供时，报告会说明采样版本未核验。以下是说明格式的假设数据。

```json
{
  "schema": "coder.focus/v1",
  "metric": "CPU self",
  "unit": "ns",
  "aggregation": "self",
  "windows": [
    {
      "label": "run-1",
      "total": 1000000,
      "width": 4,
      "rows": [
        {
          "symbol": "decode",
          "file": "src/decoder.cpp",
          "line": 47,
          "weight": 230000,
          "instances": 800,
          "caller": "worker"
        }
      ]
    }
  ]
}
```

示例只列出了 23% 的权重。其余 77% 仍在分母中。若省略 `total`，输入行之和即为分母。行号从 1 开始。优先同时提供相对路径、函数名和行号。不同并发宽度应分别分析。重复窗口、负权重和互斥权重之和大于总量都会被拒绝。

## 如何形成候选列表

1. 在 Git 根目录优先使用已跟踪及未忽略文件清单。其他目录遍历文件系统。默认过滤测试、构建产物、依赖、常见敏感文件、二进制、链接和大于 8 MiB 的源文件。`--all` 放宽测试和依赖等筛选。对比摘要前统一换行。
2. Tree-sitter 解析 C/C++、CUDA、HIP、Python、Go、Rust、Java、JavaScript、TypeScript、TSX 和 C#。CUDA 使用保留位置的 C++ 适配。宏、内联、生成代码、重载和优化后的符号都可能降低可定位率。
3. 运行样本按叶位置归属。歧义和改动过的函数会被暂缓或计入未归属权重。默认候选须在过半窗口出现且占比至少为 1%。V8 还要求至少 5 个叶帧样本。`--min-share` 修改占比门槛。
4. 预算同时限制物理行数与函数个数。整段计入，嵌套行取并集。对规模可控、范围不重叠的候选采用动态规划最大化覆盖权重。超过 512 个可选项、达到工作量上限或函数范围重叠时，使用排序后的贪心选择。报告记录选择方式。编号在同一报告的预算页间保持稳定。
5. 至少三个窗口时，用前序窗口选出列表，再检查最后一个窗口能覆盖多少。这个检查只能说明这批样本中的稳定性。对不同负载的泛化能力要另测。
6. 无采样时仅使用循环层次、分配、拷贝、同步和重复查找等静态信号。候选行用于核对逻辑。不能把整个函数的样本归给其中某一行。

## 实验记录与原始活动

一个 `coder.trials/v1` 文件包含目标清单的 `digest` 与 `cases` 数组。每个案例给出 `file`、`line`、`symbol`、`shape`、`width`、`control`、`variant`、`site`、`siteHash` 和 `pairs`。`site` 是对应的调度行，`siteHash` 是该行去除两端空白后的 UTF-8 SHA-256。每个配对样本包含 `controlUs`、`variantUs`、`different`、`elements` 和 `maxAbs`。计时单位为微秒，差异单位为输出元素。详见[校验器](../lib/focus/trials.cjs)与[示例测试](../tests/focus.test.cjs)。

在 GUI 的 `/focus 1` 或命令行的 `coder focus ask 1` 后指定实验调用点（如 `L120`）或完整形状。如果只匹配一个实验，Coder 会核对文件摘要，把对应实验和调用点附近最多 5 行源码摘录交给所选模型。请在连接外部模型前确认这些内容可以发送。没有唯一匹配时仍提供候选概览。

整体采样占比与某一形状的微基准耗时变化不能直接相乘。要推断整机吞吐，还需要明确该形状在关键路径上的占比、并行重叠以及实际负载，并用端到端实验复核。

原始 CUPTI 输入是配套采集器的文件组 `run.records`、`run.labels`、`run.cupti.json`。其他二进制采集器通常需要自己的转换器。`node lib/focus/capture.cjs run.records requests.jsonl SOURCE_DIR TAG` 可以为匹配的记录生成时间窗口元数据。记录布局和时钟处理见[读取器](../lib/focus/cupti.cjs)。旧的 `triad.focus/v1`、`triad.trials/v1` 与 `triad.cupti/v1` 数据格式仍可读取。

## 决策要求

一次微基准的耗时下降不足以证明实际吞吐增加。先决定是否允许数值变化，再选择验收输入、精度界限、吞吐、尾延迟和回退阈值。保留原版和候选的完整配对记录。改变批宽、精度或输入规模后重新采样。
