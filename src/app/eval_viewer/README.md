# ToolAgent Evaluation Viewer

本地交互式评测汇报页面，源码在 `src/app/eval_viewer/`。默认加载已核实的 Qwen3.5-35B-A3B / Qwen3.5-4B / DeepSeek-V4-Flash GradeGen 结果，三模型共同119题；导入新文件后重新统计和绘图，不运行 Solver 或 Judge。评测入口见 [ToolAgent Evaluation](../../eval/toolagent/README.md)。

## Open

在 ToolAgent 根目录启动：

```bash
python3 -m http.server 4177 --bind 127.0.0.1 --directory src/app/eval_viewer/dist
```

完成下方构建后，访问 <http://127.0.0.1:4177/evaluation.html>。`evaluation.html` 是带完整初始数据的独立文件；页面内的 **Save HTML** 可将当前数据、筛选和所选页保存成另一份独立 HTML。

## Import and presentation

- **Import results** 或拖放：支持同时选择多个文件。默认替换当前数据，勾选 **Add to comparison** 后加入当前比较；同一 Solver 的新文件替换旧结果，避免重复计数。
- **results.json**：现有完整导出，包含逐题、逐次判分、最终答复和完整轨迹。
- **report.json**：轻量导出，保留任务、配置、用量和判分，省去初终态、评分代码和逐轮轨迹。之后调用现有评测／汇总入口会自动同时生成 `results.json` 和 `report.json`。
- **结果 Markdown**：支持当前汇报文档的英文表格格式，生成已给出的主指标、分布与难度图；没有逐题明细时不生成逐题轨迹。与 JSON 一起导入时，统计以 JSON 为准，正文在 Run setup 的 Report notes 中保留。
- **evaluation-session.json**：Run setup 可导出包含多个输入的轻量会话，之后可重新导入。
- **Present**：隐藏导入和筛选控件；显示当前比较范围与判分来源。图表原生菜单保留数据来源、图表编辑、图像复制／导出。

## Views and interpretation

**Overview** 先显示横向模型对比表：任务覆盖、每题采样数、每次 rollout 平均工具调用数、平均严格成功次数、平均 reward、GradeGen pass@1 / pass@k、LLM Judge pass@1 / pass@k、Grade 判分完整性。后续图表包括两套判分来源各自的 pass@k、成功次数分布、难度对比和配对任务覆盖。平均工具调用数也进入难度明细、逐题表，以及 GradeGen 失败分析表（后者仅以失败采样为分母）。

**Task explorer** 提供逐题热力图、搜索排序表和每次采样的证据。导入完整 JSON 后，可展开真实最终答复和工具轨迹；轻量文件只展示它实际包含的内容。

**GradeGen failure analysis** 位于 Overview 的单一区域：从 GradeGen 共同有效题集中排除 `verdict.success=true` 的采样，展示失败数、得分均值／中位数、部分得分数及均值，以及五档 reward 分布（百分比分母为各模型失败数）。默认三模型119题、每模型952次采样，失败数依次为486／579／378；Qwen4B的1次满分 `max_turns` 仍计失败。随模型和难度筛选重新统计；只有 Markdown 汇总时提示需要逐次判分文件，不推算未知分布。原始评分统计不等于语义复核，DeepSeek高分失败轨迹尚待复核。

**Run setup** 展示采样、轮数与 token 预算、输入更新时间、指标公式及导入的说明文档。

- **GradeGen** 指数据自带的原始 `grade_fcn`。严格成功使用保存的最终 `verdict.success`；原始 Grade reward 保留部分分。
- **LLM Judge** 独立统计。没有完整有效判分时，指标保持空值，不能继承 GradeGen 数值；默认快照尚无全量 LLM Judge 结果。
- 每种判分来源分别取所选模型共同完成全部计划判分的任务；缺失、过期、错误或 task issues 不计为有效判分。范围筛选后重新计算，分母与排除原因始终可见。
- 任务按 `source.dataset_id` 配对；缺失时使用输入文件名和行号。同来源 ID 的 query 不一致时排除并说明。
- pass@k 为 `mean(1 − C(n−c,k)/C(n,k))`。这是同批 n 次采样的组合估计，不是前 k 次实测；k=n 时表示至少成功一次。
- Mean Grade reward 始终来自 GradeGen，即使切换到 LLM Judge；所选比较集合中的 Grade 未完整时显示空值。
- **Mean Tool Calls / Rollout** = 当前题集全部计划采样的 `num_tool_calls` 总和 / 采样数，包含成功与失败。默认119题×8次的三模型均值分别为16.66／18.34／19.74次；失败分析表仅统计各模型失败采样，分别为17.65／19.97／20.03次。首页使用 GradeGen 共同题集；难度／逐题表跟随当前判分来源与筛选。每次工具执行事件计1，一轮多次调用分别计数，包含工具返回错误；未知工具、非法JSON和因预算跳过的未执行请求不计，也不额外累加 `num_rejected_calls`。缺少任一次应纳入采样的计数时显示 `—`，不补零；实际零调用保留。仅有Markdown时读取明确提供的 `Mean Tool Calls` 行／难度列，未提供则保持空值。
- 当前原始 grader 的类型错误及已知报告表格误判均保留，没有人工改分。
- **Reference Calls** 来自已保存的 `difficulty.reference_calls`。首页主表与难度表显示当前共同题集按题取平均的 **Mean Reference Calls / Task**，每题计一次；逐题表新增共享的整数列。默认119题共998次参考调用，均值8.39；easy／medium／hard均值分别为8.29／8.71／8.67。它是参考解长度，不代表理论最少调用数；缺失值保持 `—`，逐题记录在所选文件中不一致时也显示 `—`。JSON与轻量会话保留原字段，Markdown仅读取明确提供的 `Mean Reference Calls` 行／难度列。

## Source and build

主要维护文件：

```text
src/content/dashboard/DashboardContent.jsx       页面、导入、逐题查看、导出
src/content/dashboard/evaluation-model.mjs       输入解析、任务对齐、指标计算
src/content/dashboard/evaluation.css             页面与横向表格样式
src/content/dashboard/evaluation-model.test.mjs  真实结果与统计口径检查
src/data.json                                   默认真实快照与来源
src/theme.css                                   科研展示配色与主题
```

界面复用 Data dashboard 的 React 图表和来源组件；没有新增服务端或在线分析 API。配色与表格层次参考 [HELM Capabilities](https://crfm.stanford.edu/helm/capabilities/v1.5.0/#/leaderboard) 和 [Artificial Analysis](https://artificialanalysis.ai/evaluations/artificial-analysis-intelligence-index)，不引用其评测数据。

使用已安装的 Data 构建器，无需安装项目 `node_modules`。按 [AGENTS.md](AGENTS.md) 定位本机的 Node 与 Data 插件，将绝对路径分别设为 `EVAL_VIEW_NODE` 与 `EVAL_VIEW_PLUGIN`；以下命令在 ToolAgent 根目录执行：

```bash
"$EVAL_VIEW_NODE" "$EVAL_VIEW_PLUGIN/scripts/data-app.mjs" build --project-dir "$PWD/src/app/eval_viewer" --separate-data
"$EVAL_VIEW_NODE" "$EVAL_VIEW_PLUGIN/scripts/data-app.mjs" export-offline --project-dir "$PWD/src/app/eval_viewer" --output "$PWD/src/app/eval_viewer/.data-app-offline/exports/ToolAgent-Evaluation.html"
cp src/app/eval_viewer/.data-app-offline/exports/ToolAgent-Evaluation.html src/app/eval_viewer/dist/evaluation.html
```

`dist/index.html` 与数据 sidecar 用于常规 HTTP 展示，`dist/evaluation.html` 为独立单文件版本；源码、构建缓存和导出文件各自分开保存。评测运行的实现快照只复制 Python 评测模块及配置，不包含 `src/app/eval_viewer/`。

## Verification

```bash
node --test src/app/eval_viewer/src/content/dashboard/evaluation-model.test.mjs
node src/app/eval_viewer/scripts/verify-protected-runtime.mjs
```

检查覆盖真实两模型主结果、完整次数分布、配对覆盖、筛选后的分母、过期／缺失判分、GradeGen／LLM 独立性、Markdown 和轻量会话。Python 导出与现有 CLI 消费者的验证记录在 `tmp/eval_view_1015/`；该轮未发起模型请求或修改原始评分器。

## DeepSeek snapshot added · 2026-10-15

默认包含Qwen35B、Qwen4B及DeepSeek-V4-Flash三模型原始Grade；三模型共同完整119题，DeepSeek为4.82次/8次、平均Grade 0.7534、pass@8 82.35%。8题上下文故障作为损耗排除，task-0083评分器异常另计；缺失记录仍保留，未补零或重跑。仅选择两个Qwen时仍显示原127题。DeepSeek的LLM Judge尚未运行。轻量快照来自HPC3原results.json，来源保存在src/data.json。
