# Qwen3.5 & DeepSeek V4 Flash — Evaluation Results

报告日期：2026-10-15。Qwen 原始 Grade 核对时间为11:41，DeepSeek 原始记录核对时间为15:38（北京时间）。本轮直接追加已保存的测量结果，未重跑模型或评分器。

**当前三模型主表使用共同完整判分的119题、每题8次，各952次采样。** 原128题中，`task-0083`为原始grader异常；DeepSeek另有8题受到上下文超限影响，按本次约定作为运行损耗整题排除。损耗题不补零、不补跑。第2–8节保留原Qwen两模型127题的分项统计，不能与119题主表混用分母。

## 1. Main Results — Three Models, 119 Common Tasks

| Metric | Qwen3.5-35B-A3B | Qwen3.5-4B | DeepSeek-V4-Flash |
| --- | ---: | ---: | ---: |
| **Mean Strict Success Count (out of 8)** | **3.92** | **3.13** | **4.82** |
| **Mean Grade Reward (0–1)** | **0.6536** | **0.5703** | **0.7534** |
| **pass@8** | **68.07% (81/119)** | **64.71% (77/119)** | **82.35% (98/119)** |
| Strict Attempt Success Rate | 48.95% (466/952) | 39.18% (373/952) | 60.29% (574/952) |

三者均使用数据自带的原始`grade_fcn`。严格成功要求全部约束与子目标通过，且rollout正常返回最终答复；平均分包含部分得分。上述成绩均未混入LLM Judge。DeepSeek在这个119题集合的平均成功次数、Grade平均分和pass@8均更高；8题损耗的排除会影响比较范围，这不是完整128题成绩。

### 1.1 Success Distribution — 119 Tasks

| Strict Successes (out of 8) | Tasks: 35B-A3B | Tasks: 4B | Tasks: DeepSeek-V4-Flash |
| --- | ---: | ---: | ---: |
| 0 | 38 | 42 | 21 |
| 1 | 5 | 13 | 11 |
| 2 | 9 | 8 | 9 |
| 3 | 4 | 9 | 5 |
| 4 | 6 | 6 | 4 |
| 5 | 6 | 5 | 5 |
| 6 | 9 | 6 | 5 |
| 7 | 13 | 8 | 13 |
| 8 | 29 | 22 | 46 |
| Total | 119 | 119 | 119 |

### 1.2 Construction Difficulty — 119 Tasks

| Difficulty | Tasks | Model | Mean Strict Success Count (out of 8) | Mean Grade Reward | pass@8 |
| --- | ---: | --- | ---: | ---: | ---: |
| easy | 90 | Qwen3.5-35B-A3B | 4.54 | 0.7161 | 75.56% (68/90) |
| easy | 90 | Qwen3.5-4B | 3.61 | 0.6287 | 72.22% (65/90) |
| easy | 90 | DeepSeek-V4-Flash | 5.68 | 0.8380 | 90.00% (81/90) |
| medium | 17 | Qwen3.5-35B-A3B | 2.00 | 0.4695 | 41.18% (7/17) |
| medium | 17 | Qwen3.5-4B | 1.53 | 0.3914 | 47.06% (8/17) |
| medium | 17 | DeepSeek-V4-Flash | 2.18 | 0.5316 | 58.82% (10/17) |
| hard | 12 | Qwen3.5-35B-A3B | 1.92 | 0.4462 | 50.00% (6/12) |
| hard | 12 | Qwen3.5-4B | 1.83 | 0.3854 | 33.33% (4/12) |
| hard | 12 | DeepSeek-V4-Flash | 2.17 | 0.4332 | 58.33% (7/12) |

### 1.3 Run Coverage and DeepSeek Losses

| Item | Qwen3.5-35B-A3B | Qwen3.5-4B | DeepSeek-V4-Flash |
| --- | ---: | ---: | ---: |
| Planned Rollouts | 1,024 | 1,024 | 1,024 |
| Completed Rollout Records | 1,024 | 1,024 | 1,008 |
| Rollout Error Records (current samples) | 0 | 0 | 16 |
| Valid Grade Judgments | 1,017 / 1,024 | 1,020 / 1,024 | 1,001 / 1,024 |
| Grade Error Records | 7 | 4 | 7 |
| Tasks with All 8 Valid Judgments | 127 | 127 | 119 |
| Comparison Tasks | 119 | 119 | 119 |

DeepSeek于13:47:47结束rollout，13:49:00结束Grade；1,007条正常最终答复、1条生成截断，另16条HTTP400上下文超限。服务实际上下文131,072 tokens，评测预算262,144、单次生成上限65,536；例如输入66,160加生成65,536超过服务上限。16个故障采样分布于`task-0001/0007/0020/0025/0047/0058/0077/0097`这8题。另有`task-0083`的7条grader类型错误，与Qwen同类问题。

DeepSeek当前全128题正式pass@8仍为空；119题结果按上表使用。DeepSeek自己的轨迹尚未追加LLM Judge，当前在运行的是两个Qwen的LLM Judge。模型为HPC3现有`DeepSeek-V4-Flash`服务，thinking开启，最终rollout并发10；温度、采样参数和64轮预算沿用Qwen实验设置，实际服务上下文上限不同。

证据：[既有三模型汇总](../../tmp/hpc3_qwen_judge_1015/ds4_results_snapshot.json) · [已核实指标](../../tmp/hpc3_qwen_judge_1015/ds4_metrics.json) · [DeepSeek原始记录核验](../../tmp/hpc3_qwen_judge_1015/ds4_raw_verification.json)。完整DeepSeek结果在`hkust-hpc3:/data/user/hxu827/Envfactory/ToolAgent/Evalsystem/output/runs/ds4_flash_slime_pass8_1015_c10/`，其中`results.json`包含全部轨迹，`summary_grade.md`包含原始逐题汇总。

以下保留原Qwen两模型127题对照：平均成功次数3.75/2.98，平均Grade分0.6397/0.5537，pass@8为66.14%/61.42%；它们使用不同分母。

## 2. Strict Success Count Distribution

**统计范围：共同 127 题。** 每题均有 8 次采样，下面列出每题严格通过次数的完整分布。

| Strict Successes (out of 8) | Tasks: 35B-A3B | Tasks: 4B |
| --- | ---: | ---: |
| 0 | 43 | 49 |
| 1 | 7 | 13 |
| 2 | 9 | 8 |
| 3 | 4 | 9 |
| 4 | 6 | 6 |
| 5 | 6 | 6 |
| 6 | 9 | 6 |
| 7 | 13 | 8 |
| 8 | 30 | 22 |
| Total | 127 | 127 |

35B-A3B 有 **30 题（23.62%）**在 8 次采样中全部通过，4B 为 **22 题（17.32%）**；8 次均未通过的任务分别为 **43 题（33.86%）**和 **49 题（38.58%）**。

## 3. Paired Task Coverage

按同一道题是否至少成功一次配对比较，可区分两个模型共同覆盖和各自独有的任务。

| Task Outcome | Task Count | Share of 127 Tasks |
| --- | ---: | ---: |
| Both Models Passed at Least Once | 70 | 55.12% |
| Only 35B-A3B Passed at Least Once | 14 | 11.02% |
| Only 4B Passed at Least Once | 8 | 6.30% |
| Neither Model Passed | 35 | 27.56% |
| Total | 127 | 100.00% |

35B-A3B 的总体覆盖率更高，但并未覆盖 4B 通过的所有题目；4B 独自通过的 8 题予以保留。

## 4. Results by Construction Difficulty

**统计范围：共同 127 题。** 难度使用数据包原有 `construction_difficulty.level` 标签，主要来自构题时的 Solver probe，另有 assessment；不根据本次成绩重新划分。`unknown` 表示没有明确难度标签。

| Difficulty | Tasks | Model | Mean Strict Success Count (out of 8) | Mean Grade Reward | pass@8 |
| --- | ---: | --- | ---: | ---: | ---: |
| easy | 94 | 35B-A3B | 4.44 | 0.7082 | 73.40% (69/94) |
| easy | 94 | 4B | 3.51 | 0.6212 | 70.21% (66/94) |
| medium | 18 | 35B-A3B | 1.89 | 0.4712 | 38.89% (7/18) |
| medium | 18 | 4B | 1.44 | 0.3928 | 44.44% (8/18) |
| hard | 14 | 35B-A3B | 1.71 | 0.3981 | 50.00% (7/14) |
| hard | 14 | 4B | 1.57 | 0.3348 | 28.57% (4/14) |
| unknown | 1 | 35B-A3B | 1.00 | 0.6250 | 100.00% (1/1) |
| unknown | 1 | 4B | 0.00 | 0.1667 | 0.00% (0/1) |

35B-A3B 在各难度组的平均严格通过次数和平均分均较高；**medium 组的 pass@8 由 4B 更高**，为 8/18 对 7/18。整体结果以 easy 任务为主（94/127）；其余组样本较少，难度标签也不保证与本次实测通过率单调对应。

## 5. Evaluation Setup

两模型使用相同任务、评分函数、采样参数和运行预算。每次采样从对应任务保存的初态独立开始，不接续前一次采样；跨阶段任务也按各阶段保存的开局独立评测。先行 smoke 不计入正式分母。

| Setting | Value |
| --- | --- |
| Dataset | `toolagent_slime_rl_20261014-1` |
| Input Format | Slime RL JSONL |
| Dataset Composition | 121 train tasks + 7 val tasks |
| Planned Tasks per Model | 128 |
| Samples per Task | 8 |
| Planned Rollouts per Model | 1,024 |
| Comparison Tasks / Attempts per Model | 127 / 1,016 |
| Evaluation Backend | SGLang; Qwen tool-call format: `qwen3_coder` |
| Grading Method | Original per-task `grade_fcn`; no manual score adjustment |
| Thinking Mode | 默认 thinking 设置，未关闭 thinking |
| Rollout Concurrency | 2 |
| Maximum Interaction Turns | 64 |
| Maximum Context Length | 262,144 tokens |
| Total Generation Budget per Rollout | 131,072 tokens |
| Maximum New Tokens per Model Call | 65,536 tokens |
| Tool Observation Truncation | Disabled; retain complete tool responses |
| Sampling Parameters | `temperature=1.0`, `top_p=0.95`, `top_k=20`, `min_p=0.0` |
| Penalties | `presence_penalty=1.5`, `repetition_penalty=1.0` |
| Runtime Versions | Python 3.12.3; SGLang 0.5.17; PyTorch 2.11.0; Transformers 5.12.1; CUDA 13.0 |
| Code Baseline | `15b225b`，含本次 Evalsystem 未提交适配；以运行目录冻结实现为准 |

本次合并统计 train 和 val 文件中的全部任务，主表不是仅基于 7 条 val 的成绩。两模型 GPU 数量和 tensor parallel 配置不同，见下一节。

## 6. Run Completion and Termination

**统计范围：全部 128 题、各 1,024 条 rollout。** 时间均为北京时间，日期为 2026-10-15。

| Item | Qwen3.5-35B-A3B | Qwen3.5-4B |
| --- | ---: | ---: |
| GPUs | 2 × NVIDIA A100-SXM4-80GB | 4 × NVIDIA A100-SXM4-80GB |
| Tensor Parallel Size | 2 | 4 |
| Completed Rollout Records | 1,024 / 1,024 | 1,024 / 1,024 |
| Infrastructure Error Records | 0 | 0 |
| Termination: Assistant Final | 1,023 | 1,011 |
| Termination: Maximum Turns | 1 | 12 |
| Termination: Malformed Tool Calls | 0 | 1 |
| Valid Grade Judgments | 1,017 / 1,024 | 1,020 / 1,024 |
| Grade Error Records | 7 | 4 |
| Tasks with All 8 Valid Judgments | 127 / 128 | 127 / 128 |
| Rollout Completion Time | 02:21:28 | 06:41:26 |
| Grade Completion Time | 02:23:00 | 06:43:01 |
| Runner Exit Code | 2 | 2 |

`complete` 表示 rollout 记录已完成保存；达到轮数上限或工具调用格式异常也可能保存为 `complete`，但不会被计为严格成功。两组 runner 退出码 2 来自未解决的 Grade 异常。现有轨迹已保存，后续追加 LLM Judge 或修正评分器后重判，可直接使用这些轨迹。

## 7. Metric Definitions and Known Limitations

### 7.1 Metric Definitions

以下公式示例对应第2–8节原Qwen127题对照，令共同题目数 `N=127`（第1节三模型改用119），每题采样数 `n=8`，第 `t` 题的严格成功次数为 `c_t`，第 `j` 次采样的原始 Grade 分数为 `r_tj`。

| Metric | Calculation | Interpretation |
| --- | --- | --- |
| Mean Strict Success Count | `sum(c_t) / N` | 同一道题尝试 8 次，平均严格通过几次 |
| Mean Grade Reward | `sum(r_tj) / (N × 8)` | 全部采样的原始平均分，含部分得分 |
| pass@8 | `count(c_t >= 1) / N` | 8 次采样至少成功一次的任务比例 |
| Strict Attempt Success Rate | `sum(c_t) / (N × 8)` | 单次采样的经验严格通过率；也对应这 8 次采样的 pass@1 估计 |

平均严格通过次数分别为 `476/127` 和 `378/127`；平均分直接读取原始 `grade_report.reward`。当全部 constraints 通过时，reward 为通过的 subgoals 数除以 subgoals 总数；任一 constraint 未通过时 reward 为 0。只有全部 constraints 和 subgoals 均通过、且正常返回最终答复，最终 `success` 才为 true。

平均分包含成功与失败采样，不叠加训练 penalty 或 success bonus。各题均采样 8 次，因此整体平均分也等于先对每题求均值、再对 127 题求均值。表中数值由未四舍五入的数据计算后分别显示。

### 7.2 Unresolved Grading Error

异常均集中于铁路预订任务 `task-0083`：原始 grader 对整数执行 `charge.get(...)`，触发 `AttributeError: 'int' object has no attribute 'get'`，造成 35B-A3B 的 7 条和 4B 的 4 条判分异常。为保持可比性，两模型均排除该题的全部 8 次采样，没有只删除出错的单次记录，也没有把异常记作零分。

| Full-Set Metric (128 Tasks) | Qwen3.5-35B-A3B | Qwen3.5-4B |
| --- | ---: | ---: |
| Final pass@8 | Pending | Pending |
| pass@8 Range with 1 Unresolved Task | 65.63%–66.41% (84–85/128) | 60.94%–61.72% (78–79/128) |

这个范围只表示未决题最终失败或成功的两种边界，**不是置信区间**。全量 Grade 平均分和严格通过率同样尚未定稿。

### 7.3 Interpretation Limits

- **评分器存在已知误判。** 同一数据包此前的报告型任务出现过正确 Markdown 表格未被识别的情况；本次保留原始 grader、原始分数与判定，未按人工判断改分。当前严格通过率不能直接视为人工确认的真实完成率，也不能据此量化误判影响。
- **LLM Judge 与 Grade 应分别报告。** 上述主表仍为原始 Grade 成绩，未合并少量 LLM Judge 试跑。两模型的全量独立 LLM 判分已启动，当前状态见第 9 节；待完成后，再比较 LLM 成功次数、LLM pass@8 及两套判分分歧。
- **结论限定于本批任务。** 当前结果支持 35B-A3B 在本批共同题目上的三项总体指标更高；保留 4B 独有通过任务及 medium 组 pass@8 更高的结果。本轮未作显著性检验或跨数据集推广。

## 8. Artifacts and Provenance

### 8.1 Complete Evaluation Outputs

完整结果及服务日志已复制到 HPC3，ailab1 原件保留。两模型共 5,609 个文件、2,664,493,701 bytes；复制核对见下方来源。

| Model | Host | Complete Run Directory |
| --- | --- | --- |
| Qwen3.5-35B-A3B | ailab1 | `/data/001/ToolAgent/Evalsystem/output/runs/qwen35_slime_pass8_1014/` |
| Qwen3.5-4B | ailab1 | `/data/001/ToolAgent/Evalsystem/output/runs/qwen35_4b_slime_pass8_1015/` |
| Qwen3.5-35B-A3B | hkust-hpc3 | `/data/user/hxu827/Envfactory/ToolAgent/Evalsystem/output/runs/qwen35_slime_pass8_1014/` |
| Qwen3.5-4B | hkust-hpc3 | `/data/user/hxu827/Envfactory/ToolAgent/Evalsystem/output/runs/qwen35_4b_slime_pass8_1015/` |

| File or Directory | Contents |
| --- | --- |
| `results.json` | 全部任务、每题 8 次采样、逐轮工具调用与返回、最终答复、状态和评分 |
| `summary_grade.md` | 原始逐题 Grade 汇总 |
| `details/summary_grade.json` | 机器可读逐题统计与全量判分完整性 |
| `details/attempts/` | 原始 rollout 记录 |
| `details/judgments/grade/` | 原始 Grade 分数、逐项检查与异常 |
| `details/manifest.json` | 冻结配置和代码基线；实现快照位于 `details/implementation/` |

### 8.2 Sources Used in This Report

- [本次原始 Grade 逐条复算与细分统计](../../tmp/qwen4b_pass8_1015/report_detail_metrics.json)：通过 `ssh ailab1` 只读核对共同 127 题的各 1,016 条原始判分，检查逐题成功数和 reward 和与汇总一致；分布、难度与配对覆盖由同批记录计算。
- [既有三项主指标复算](../../tmp/qwen4b_pass8_1015/report_metrics.json)及[两模型完成情况和异常明细](../../tmp/qwen4b_pass8_1015/completion_comparison.json)。
- [原始汇总和运行环境快照](../../tmp/qwen4b_pass8_1015/completion_snapshot.json)：运行版本、GPU、完成时间与退出码。
- [HPC3 复制核对](../../tmp/hpc3_qwen_judge_1015/transfer_verification.json)：相对路径及文件大小一致，原件保留。
- 配置：[35B-A3B](../../configs/eval/slime_20261014_qwen35_pass8.yaml)、[4B](../../configs/eval/slime_20261015_qwen35_4b_pass8.yaml)。
- 口径实现：[Grade 接入与正常结束规则](../../src/eval/toolagent/evaluation/grade.py)、[原始 reward / success 计算](../../src/gen/grade_gen/grade.py)、[汇总与不完整判分处理](../../src/eval/toolagent/evaluation/metrics.py)。操作见[ToolAgent Evaluation](../../src/eval/toolagent/README.md)，已知 Markdown 误判说明见[历史运行记录](history.md)。

上述 Grade 统计来自已有结果的整理和复算，没有重跑 rollout 或修改原始 grader。后续 LLM 判分独立追加，状态如下。

## 9. Full LLM Judge Run

2026-10-15 12:49（北京时间）在 HPC3 的 ACD-Login-3 启动。两模型各128题×8次，共2,048条保存轨迹；使用指定`/data/user/hxu827/Envfactory/api.md`中的`DeepSeek-V4-Flash`。按用户明确的“每个Judge并发10”，13:57:49重启为**每组10、总并发20**，已核实两组均实际并行。判定提示词和预算不变，重启前两组159/158条完整评分、2/3条评分错误及全部原始Grade保留；仅未完成的Judge检查重做，未重采样。

截至14:05:28，35B有193条有效LLM判分、3条错误、10条运行中；4B有194条有效、6条错误、10条运行中，各目标1,024条，尚无完整LLM pass@8。5.61分钟负载观察中，健康检查11/11正常、等待队列0、已结束记录中API失败事件0；58条有效判分和4条判分错误，约10.3条有效判分/分钟。总处理速度约11.1条/分钟，此前每组5时约10.0；完整Judge平均耗时约53→91秒，提速有限。新错误为2条输出截断、2条判定格式错误。前后任务与共享服务负载不同，这次短时观察只支持继续以当前并发运行；[观测与保留核验](../../tmp/hpc3_qwen_judge_1015/concurrency20_verification.json)。

正式结果继续写入第8节列出的原run：`details/judgments/primary/`保存逐条LLM判分、设置和实现快照，`progress.json`实时显示各1,024条进度。结束时`results.json`同时保留Grade与LLM；`summary_primary.md`和`comparison_primary_grade.md`分别保存LLM成绩及两种判分对照。日志、PID、runtime和退出码在对应原`services/<run名>/llm_judge.*`，没有新建正式run目录。

HPC3活跃运行区的8个历史smoke run、两组试跑判分目录及试跑tmp，共11个目录已移入`Evalsystem/output/archive/`，历史证据保留。全量Judge未重跑Solver或Grade；原grader异常仍独立记录，不阻断LLM判分。
