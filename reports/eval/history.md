# ToolAgent Evaluation · Historical Notes

> 本文保留迁移前的实验记录；正文中的 `Evalsystem`、命令和服务器路径反映当时布局。
> 当前入口为 `python -m src.eval.toolagent`，配置位于 `configs/eval/`，新运行位于
> `outputs/eval/`。操作请以 [当前评测文档](../../src/eval/toolagent/README.md) 为准。
> 历史运行和临时证据仅在保留这些文件的机器上可访问。

读取 pipeline 导出的 **RL JSONL** 或 QueryGen 原始 JSON，从每条任务保存的初态独立 rollout。RL 数据可用原始 grade function 和 LLM Judge；无评分函数的 QueryGen JSON 用 LLM Judge。支持 DeepSeek API、OpenAI 兼容中转与已有 Qwen/SGLang 服务。

## 文件结构与运行逻辑

当前代码基线已同步至 `minrui/long-horizon-pipeline @ 0b7d62d`。Evalsystem 保留独立的采样预算与原始评分口径；生成流程默认参数的变化不会自动改变已有实验配置。

```text
Evalsystem/
  __init__.py, __main__.py, run.py  Python/CLI 入口与流程调度
  configs/                       独立默认预算及 RL、QueryGen JSON 实验配置
  core/                          读取任务、冻结配置和保存记录
  runtime/                       模型后端、工具会话与独立 rollout
  evaluation/                    原始 Grade、LLM Judge、对照与汇总
  ui/                            终端显示
  view/                          本地交互式评测汇报前端
  evaldata/                      输入任务包与环境快照，不纳入 Git
  result/                        人工汇总的可读结果文档
  output/                        本地运行产物，不纳入 Git
```

交互式汇报页见 [Results Viewer](view/README.md)：支持导入完整 `results.json`、轻量 `report.json` 和当前结果 Markdown。横向主表分别展示 GradeGen 与 LLM Judge 指标，LLM 尚未完成时保持空值；支持模型／难度筛选、逐题证据、图表导出和独立 HTML。现有结果导出会额外生成 `report.json`，原 `results.json` 格式保持不变。

Git 保存评测代码、配置、测试、汇总文档与可视化源码；`view/src/data.json` 是可复现默认面板所需的三模型轻量结果快照。原始 `evaldata/`、`output/`、`tmp/`、前端 `dist/`、`.data-app-assets/` 和 `.data-app-offline/` 不提交，ignore 不删除磁盘数据。新机器需单独放置输入任务包，再按下方 `TOOLAGENT_ROOT` 配置运行。

`run.py` 读取 RL 行或 QueryGen JSON 中的公开请求、历史与环境初态，冻结本次输入与环境代码；每次采样从同一初态单独求解。RL 可交给两种 Judge；没有合格 grade function 的 JSON 仅用 LLM Judge。失败记录保留在运行目录，续跑跳过已完成采样。求解模型只收到公开输入，不收到评分材料。

预算和交互逻辑在 `Evalsystem/` 内配置与实现；不读取 Slime 训练配置，也不改训练 rollout。执行时仍使用项目现有的环境工具、工具解析器和评分函数。

## 一条命令运行

在 `ToolAgent/` 根目录、已安装项目 `requirements.txt` 和 `Evalsystem/requirements.txt` 的 Python 环境中执行。本机可用 `conda activate toolagent`。
`.env` 沿用 `DEEPSEEK_OFFICIAL_API_KEY`、`DEEPSEEK_OFFICIAL_BASE_URL`。

```bash
# DeepSeek API：求解 + 两种 Judge
python -m Evalsystem --input path/to/train_slime_rl.jsonl

# 使用 .env 的 OPENAI_MODEL / OPENAI_BASE_URL / OPENAI_API_KEY：单题联调
python -m Evalsystem --config Evalsystem/configs/rl_openai.yaml \
  --input path/to/train_slime_rl.jsonl --row 0 --samples 1

# Qwen：使用服务器上已经启动的 SGLang；两种 Judge 中的 LLM 仍走 DeepSeek API
export QWEN_CHECKPOINT=/absolute/path/to/Qwen-checkpoint
export QWEN_ENDPOINT=http://127.0.0.1:30000
python -m Evalsystem --input path/to/train_slime_rl.jsonl --backend sglang
```

`rl_openai.yaml` 的 solver 和 LLM Judge 均走 `.env` 中的 Luna 中转，使用 `api_mode: responses`；原始 Grade 仍在本机执行。`OPENAI_MODEL=openai/gpt-6-luna` 可直接使用：配置与记录保留该值，API 请求按项目现有约定去掉 `openai/` 路由前缀。默认仍是每题 8 次，`--samples 1` 仅用于联调。

请求参数已与 `minrui @ d84de14` 的 `Gen._load_model_setting()`、`GenConfig` 和 `QueryGenConfig` 对齐：`reasoning.effort: medium`、`parallel_tool_calls: false`、1800 秒超时、最多 5 次连接重试，等待 10、20、40、80、160 秒；solver 单次输出上限 131,072，Judge 单次上限 32,768。原有 `store: false` 与加密推理状态请求也一致。不发送 DeepSeek 专用 thinking / sampling 参数。另保留用户要求的 `reasoning.summary: auto`，上游只设置 effort，未显式请求摘要。需要更高推理投入时修改对应角色的 `generation.reasoning.effort`，另建运行目录；摘要长度由 API 决定。

EnvEval 的总生成预算、上下文预算、64 轮交互、完整工具观察、采样次数和判分标准不随构题流程参数改变。逐次执行工具可能增加轮数及累计输入 tokens；对齐前的批量调用轨迹仍按其冻结配置解释，不能当作新参数的成绩。

**对齐后联调（2026-10-02）：**真实中转接受 solver 131,072 / Judge 32,768 的单次上限；小型算术任务按两轮各一次工具调用、第三轮最终回答完成，Judge 请求也正常返回，均无重试。solver 三轮均报告 reasoning 用量，合计 97 tokens，后两轮有摘要。6 项受影响检查覆盖上游参数一致性、指数重试、Responses 求解与 Judge 状态衔接、旧 Chat 协议和总预算。原始响应与摘要在 [联调证据](../tmp/luna_gen_align_1002/summary.json)。这次验证请求与工具往返，没有重跑三题评测或原审核题。

Responses 以 `store: false` 调用，保留每轮完整 output，并在工具结果返回后原样带回 reasoning item、加密状态和 assistant phase。函数 schema 使用 `strict: false`，保留现有工具参数的可选性。已有 API 配置默认仍走 `api_mode: chat_completions`，旧运行按其冻结配置续跑。

可读摘要单独保存在 `steps[].assistant_message.reasoning_summary`，原始 Responses 数据在 `steps[].raw_model_output.responses_response`。`console.log`、`--display full` 和回放会显示摘要；它不是完整思考正文，不写入 DeepSeek 的 `reasoning_content` 字段。每轮 usage 保留 reasoning token 统计；顶层 `reasoning_usage` 分别记录 `reported_tokens`、`reported_turns`、`missing_turns`，缺失统计不算成零。加密状态保存在原始记录供衔接，不在终端打印，也不作为文本训练目标。[OpenAI 推理与状态衔接说明](https://developers.openai.com/api/docs/guides/reasoning)。

**Luna Responses 实测（2026-10-02）：**本机使用同一中转、原审核题一次采样完成求解与双判分：8 轮、33 次工具调用，8/8 轮返回摘要和加密推理状态，累计 reasoning 1,478 tokens，正常结束；原 Grade 与 Luna Judge 均为 1/1，reward 1.000，无重试或执行错误。Judge 也返回摘要及 reasoning 332 tokens。`quiet` 模式现在仍会记录完整输入与逐轮日志；本次原日志已追加只读回放，未追加模型请求。源码、配置与证据同步 ailab1，继续保持未提交。[本次成绩与逐轮摘要](output/runs/luna_responses_smoke_1002/README.md)。此前 [Chat Completions 联调](output/runs/luna_proxy_smoke_1001/README.md) 的 8 轮、29 次调用、reward 0.600 失败结果保留。两次均是单题单次，不并入此前三题×四次的模型比较，也不据此归因或排名。

`QWEN_CHECKPOINT` 必须包含本地 tokenizer，并与 SGLang 返回的 `model_path` 一致；服务需支持配置的上下文长度。Qwen3.5-35B-A3B 已在双 A100 上完成原三题实测，见 [与 DeepSeek 的合并结果及分析](output/runs/qwen35_iter6_pass4_0930/README.md)。

Slime 与 verl RL JSONL 均可直接读取；输入也可使用加引号的 glob。新 Slime 数据的 `metadata.envs` 直接保存每个可用环境的 `{path, sha256}`，评测使用这些冻结文件并校验哈希，无需环境注册表。Python 工具代码必须随数据可访问，单个 JSONL 不包含整个可执行环境。旧数据仍可使用其记录的环境注册表。

`evaldata/toolagent_slime_rl_20261014-1/` 已包含 121 条 train、7 条 val，以及全部 100 份注册表和 318 个环境快照。其 `task/...` 路径相对于数据包根目录；运行时设置 `TOOLAGENT_ROOT`，无需将任务目录复制到仓库根部：

```bash
export TOOLAGENT_ROOT="$PWD/Evalsystem/evaldata/toolagent_slime_rl_20261014-1"
python -m Evalsystem --config Evalsystem/configs/rl_openai.yaml \
  --input "$TOOLAGENT_ROOT/toolagent_slime_train.jsonl" \
  --row 66 --samples 1 --judge-mode grade
```

上述命令使用 `.env` 当前配置的 `OPENAI_MODEL`，只求解一条一次并运行原始 Grade。去掉 `--row` 才会选择整份文件；采样次数仍由 `--samples` 或配置决定。

```bash
# 每题4次，仅评测第0行
python -m Evalsystem --input path/to/train_slime_rl.jsonl --samples 4 --row 0

# 自定义模型、并发、预算等；--input 可覆盖配置中的数据选择
python -m Evalsystem --config Evalsystem/configs/iter6_pass4.yaml
```

此前 `iter6_fullobs_pass4_0929` 的 3 题 × 4 次真实运行使用了 `iter6_pass4.yaml`，12 次 rollout 均正常结束；记录保存在本地 `Evalsystem/output/runs/iter6_fullobs_pass4_0929/`。

### QueryGen JSON 直接 rollout

使用原始 QueryGen checkpoint JSON（包含已提交 `best_task`、该轮 `init_state` 和环境注册路径），无需 RL 导出或 grade function。默认读取所有已提交任务，每题 4 次、只用 LLM Judge；参考终态仅供 Judge 只读核验，不进入求解模型输入。设置见 [query_json.yaml](configs/query_json.yaml)。

```bash
python -m Evalsystem --query-json /path/to/query_checkpoint.json --run-dir Evalsystem/output/runs/query_eval
```

也可在 YAML 中填写 `tasks: [{checkpoint: /path/to/query_checkpoint.json, committed_only: true}]`，并用 `--config` 运行。只需某一道题时再指定 `scenario`、`turn`。`query_*_sft.jsonl` 包含示范答案且缺环境初态，不能代替 checkpoint。`ToolAgent_iter6_20260928` 当前快照没有保留日志指向的原始 QueryGen checkpoint；要评测那两条未导出 RL 的任务，须先找回相应 JSON。

默认配置使用 DeepSeek API；若使用 SGLang，在自定义 YAML 中设置 solver 的 `backend`、模型与 endpoint，同时保留 `judge_modes: [llm]`。

**构题难度**优先读取 RL 的 `metadata.difficulty`（verl 对应 `extra_info.difficulty`），完整保留 `level`、`source`、Solver probe、调用数和 levers。2026-10-14 数据包的标签为 `easy / medium / hard / unknown`，来源主要是 `solver_probe`，另有 assessment；这是生成时的测量，不代表本次 Solver 的成绩。旧数据仍读取 `metrics.difficulty` 的 `low / medium / high`，来源标为 QueryGen Forward Judge；缺失时显示“未标注”。这些字段只进入私有评测记录，不改变 Solver 的公开输入。**实测通过率**由独立 rollout 的 Judge 结果计算，两者分开看。评分表同时显示**Grade 平均 reward**：全部计划采样的原始 `grade_report.reward` 均值（0–1），包含未完全成功的尝试，不叠加训练 penalty / success bonus；缺少有效 Grade 判分时显示 `—`。通过率采用当前表所选 Judge 的通过次数／计划次数，Judge ID 显式标注，LLM 表也只读取已保存的 Grade 分数，不调用评分器或 API。

**独立 Grade 的轨迹契约：**评分器收到本次实际执行的工具调用、原始返回、初态、终态和真实最终答复；跳过未执行调用，不提供参考答复。最终答复以 `final_reply` 事件传入，是否检查它由数据自带的 grader 决定。这使当前数据中的两条历史报告型任务能够按原检查项评分；不修改其检查项、阈值或 reward 公式。共享 `GradeFCN.evaluate` 的 `include_final_reply` 默认仍为 `False`，构题与资格验证保持工具／状态口径；仅独立 Eval 显式启用。新判分记录使用 `executed_calls_raw_results_and_current_final_reply_v2`，旧判分不会自动改写。

**2026-10-14 验证：**该数据包 128 条参考调用重放均匹配保存终态并通过原始 Grade；两条报告型任务的参考 reward 恢复为 1.0，无效报告仍失败，全部难度元数据保留。真实 train row 66 使用当前 `.env` 的 `openai/gpt-6.1-sol`，22 轮、21 次调用，无执行错误，正常返回最终答复；原始 Grade 为 0.5。人工复核发现正确的经理差异表格未被 grader 识别，按用户选择保留原始 grader、分数和判定，只标注表格解析误判。首次尝试在 20 次调用后因中转服务数据库连接满返回 403，故障记录保留；上述结果来自同题重试。没有整批真实测量或 LLM Judge。[原始结果与复核](output/runs/slime_20261014_1_row66_smoke_retry/summary_grade.md) · [离线与真实验证证据](../tmp/evalsystem_adapt_1014/verification.json)。

两个简洁入口默认：**每题8次、并发2、完整工具返回、64轮、累计生成131,072 / 单次65,536 tokens、solver上下文262,144**。这些参数只在 EnvEval 配置中设置，不改变训练配置或训练 rollout。Judge独立使用262,144上下文、8轮、单次16,384 / 累计32,768生成tokens。评测默认值见 [runtime_defaults.yaml](configs/runtime_defaults.yaml)，实验覆盖值见 [API配置](configs/rl_api.yaml) / [SGLang配置](configs/rl_sglang.yaml)。API请求沿用现有ds4.1别名，真实返回模型名记录在轨迹中，不能仅凭别名确认checkpoint。

## Python 接口

导出 RL 文件之后调用同一套执行接口，无需启动子进程：

```python
from Evalsystem import evaluate

# 在现有 async 主流程中
result = await evaluate(
    exported_rl_path,
    backend="api",             # 或 "sglang"，使用上述 Qwen 环境变量
    samples=4,
    run_dir="Evalsystem/output/runs/pipeline_eval_001",
)
print(result["run_dir"])
print(result["complete"])       # 判分覆盖完整，不表示所有题答对
print(result["reports"]["grade"]["groups"])  # 每题通过次数、总次数、success_rate（通过率）
print(result["reports"]["llm"]["groups"])
print(result["comparison"])     # 两种 Judge 的一致与分歧
```

同步入口使用 `asyncio.run(evaluate(exported_rl_path, samples=4))`。接口不切换调用方工作目录、不退出主进程；配置/输入错误抛异常，执行或判分故障保存在结果中并令 `complete=False`。不自动筛掉任务或改写导出数据。

可选参数：`row`、`config`、`judge_mode="grade"/"llm"/"both"`、`display="normal"/"full"/"quiet"/"progress"`。默认双Judge、quiet。省略 `run_dir` 自动创建时间戳目录；`await evaluate(run_dir=previous_run_dir)` 按冻结配置续跑，已完成的采样不重跑。不要对同一目录并发启动多个评测。

QueryGen JSON 的 Python 入口为 `await evaluate(query_json="/path/to/query_checkpoint.json", samples=4)`；其默认 Judge 模式为 `llm`。若显式要求 `grade`，缺少合格评分函数会在准备阶段报错。

## 输出与终端

结果统一保存于 `Evalsystem/output/runs/<运行名>/`：

| 文件 | 用途 |
| --- | --- |
| `README.md` | 本次输入与结果入口 |
| `results.json` | 整批任务、每次采样的完整轨迹、最终答复／状态、原始 Grade 与统计，直接打开检查 |
| `progress.json` | 实时阶段、采样进度条、已完成任务数和异常数；也保留上一阶段进度 |
| `summary_grade.md` / `summary_primary.md` | 原始Grade / LLM 的逐题通过数/总次数、通过率 |
| `comparison_primary_grade.md` | 同一条轨迹的判分分歧 |
| `console.log` | 按时间记录；normal/full/quiet 保留逐轮内容，progress 只记录简洁进度，完整轨迹见 results.json / details |
| `details/` | 冻结配置、环境、原始轨迹、判分及JSON统计 |


```bash
# 只准备输入，不调用模型
python -m Evalsystem prepare --input path/to/train_slime_rl.jsonl --run-dir Evalsystem/output/runs/check
# 续跑：已完成采样不重跑
python -m Evalsystem --run-dir Evalsystem/output/runs/check
# 只读回放某一次真实轨迹
python -m Evalsystem replay --run-dir Evalsystem/output/runs/check --task task-0000 --sample 0
# 用新Judge设置重判已有轨迹，保留旧判定，不重新rollout
python -m Evalsystem judge --run-dir Evalsystem/output/runs/check --judge-mode llm --judge-id review2 --judge-config path/to/judge.yaml
# 不调用模型或评分器，只汇总已保存记录并刷新 results.json
python -m Evalsystem summarize --run-dir Evalsystem/output/runs/check
```

自定义Judge配置只包含 `judge:` 下的字段。已有运行配置冻结；改变设置须用新运行目录，改变判分须用新Judge ID。LLM Judge 仅改变调度用的 `concurrency` 时，可以在停止旧进程后沿用原Judge ID续跑，已完成评分保持不变；模型、提示词、预算及其他判分设置仍须一致。退出码0表示流程完整，2表示仍有未解决判分/任务问题，1表示执行入口错误。

## 当前 Qwen pass@8 测量（2026-10-14）

35B-A3B 与 4B 的正式汇报汇总见 [Evaluation Results](result/Qwen3.5-35B-A3B_vs_Qwen3.5-4B_Results.md)，包含共同 127 题的三项核心指标、通过次数分布、配对覆盖、难度分组、运行设置和评分异常。

使用 [slime_20261014_qwen35_pass8.yaml](configs/slime_20261014_qwen35_pass8.yaml)：新版数据包全部 121 条 train + 7 条 val，各独立采样 8 次，共 **128 条任务、1,024 次正式 rollout**。两个 phase 均从各自保存的初态开始；额外的一题一次 smoke 单独保存，不计入正式分母。原始 Grade 是唯一评分口径，保留报告表格解析误判，不加 LLM Judge 或人工改分。

模型为服务器已有 BF16 `Qwen3.5-35B-A3B`，TP=2、rollout 并发 2。采样采用官方通用 thinking 设置：temperature=1.0、top_p=0.95、top_k=20、presence_penalty=1.5、min_p=0、repetition_penalty=1。完整工具返回、64 轮、262,144 上下文、累计生成 131,072／单轮 65,536 tokens 保持不变。[模型说明](https://huggingface.co/Qwen/Qwen3.5-35B-A3B)。

每题 pass@8 为 8 次原始 Grade 中至少一次成功；整批取 128 题的均值。单次通过率另报通过次数／1,024。所有计划判分有效且齐全后才给出整批 pass@8；未完成时显示空值及已覆盖数量，不把部分任务成绩当整批成绩。基础设施错误最多补试一次，旧错误保留，正式采样数仍为 8。

工具执行沿用当前 SolverAgent 的 ToolManager：工具返回的错误（包括超时）原样交给模型继续处理，记录拒绝调用数并交给原始 Grade；环境注册／会话建立或运行框架异常才标为基础设施故障，不把工具错误触发的新采样混入 pass@8。首次真实 Qwen smoke 发现 UCC 任务的融资记录缺 `debtor_id`，过滤工具因而报错；原数据和 grader 保留，已修复 Eval 提前终止该轨迹的行为。首次失败运行和服务日志保存为对应目录名加 `_before_tool_feedback/`。修正后真实 smoke 完成 21 轮／20 次工具调用、10 次拒绝调用，原始 Grade 1.0；模型收到错误后继续并完成任务。

**2026-10-15 运行结果：**正式作业`qwen35-slime-p8-1014-r1`于北京时间02:21完成1024/1024次rollout，执行故障0；02:23结束判分，1017条有效、7条grader异常，runner退出码2。异常均为`task-0083`铁路预订任务：原始grader在整数上调用`charge.get`触发AttributeError。共同完成判分的127题中，84题八次至少成功一次，**该子集pass@8=84/127=66.14%**；全128题正式pass@8仍为null，可能范围65.625%–66.40625%，不能把子集值当全量成绩。原始grader未修改，没有重跑rollout。与4B的共同题目比较及原始汇总快照见[核实结果](../tmp/qwen4b_pass8_1015/completion_comparison.json)。

`--display progress` 在交互终端显示动态进度条；重定向到日志时每次采样结束打印一行，同时更新 `progress.json`，展示已处理采样／1,024 和完成全部采样的任务／128。rollout 与 Grade 分阶段显示。`results.json` 按 `tasks[].samples[]` 组织：公开输入、难度来源、逐轮回答／工具参数／原始返回、最终答复／状态、用量和原始评分；失败与重试历史一并保留。准备时生成 pending 清单，流程结束自动刷新，运行途中可用 `summarize` 查看当前结果快照。`details/` 继续支持断点续跑和保存模型原始响应。

服务器目录为 `/data/001/ToolAgent`；正式运行目录 `Evalsystem/output/runs/qwen35_slime_pass8_1014/`，smoke 为同名 `_smoke/`，服务日志在 `Evalsystem/output/services/qwen35_slime_pass8_1014/`。本机和服务器代码基线均为 `15b225b`，修改保留未提交。同步前的服务器源码和补丁在 `tmp/qwen_pass8_sync_1014/`，本机同步包和检查日志在 `tmp/qwen_pass8_1014/`。

当时使用专用脚本在 Clusterx GPU 作业内部署 SGLang、先 smoke 再整批评测。该历史启动脚本已清理；当前先部署支持上述模型与上下文预算的 SGLang 服务，再从 ToolAgent 根目录使用统一评测入口：

```bash
export QWEN_CHECKPOINT=/data/002/models/Qwen3.5-35B-A3B
export QWEN_ENDPOINT=http://127.0.0.1:30000
export TOOLAGENT_ROOT="$PWD/Evalsystem/evaldata/toolagent_slime_rl_20261014-1"
.venv/bin/python -m Evalsystem \
  --config Evalsystem/configs/slime_20261014_qwen35_pass8.yaml \
  --run-dir Evalsystem/output/runs/qwen35_new --display progress
```

## HPC3 DS V4 Flash pass@8（2026-10-15）

初始配置为 [slime_20261015_ds4_flash_pass8.yaml](configs/slime_20261015_ds4_flash_pass8.yaml)，当时使用专用 HPC3 API 启动脚本。该脚本已清理，当前使用 `python -m Evalsystem`。10月15日按用户要求，将调度并发从 2 提至 10，当前配置为 [slime_20261015_ds4_flash_pass8_c10.yaml](configs/slime_20261015_ds4_flash_pass8_c10.yaml)。沿用上述 Qwen 实验的同一数据包：121 条 train + 7 条 val，各 8 次，共 1,024 次正式 rollout；64 轮、完整工具返回、单轮 65,536／累计 131,072 生成 tokens、原始 Grade、重试及 pass@1／pass@8 统计均未改变。val row 0 的一题一次 smoke 单独保存，不进入正式分母。

Solver 通过 `http://ACD1-8:30000/v1` 调用 `DeepSeek-V4-Flash`，使用原生工具调用并显式开启 thinking。temperature=1.0、top_p=0.95、top_k=20、presence_penalty=1.5、min_p=0、repetition_penalty=1 与 Qwen 配置一致；SGLang 扩展参数通过 API 的 `extra_body` 传递。内部服务无需认证，启动环境设置 SDK 所需的占位 key，不改现有 `.env`。

```bash
export HPC3_DS4_API_KEY=local-no-auth
export TOOLAGENT_ROOT="$PWD/Evalsystem/evaldata/toolagent_slime_rl_20261014-1"
.venv-hpc3/bin/python -m Evalsystem \
  --config Evalsystem/configs/slime_20261015_ds4_flash_pass8_c10.yaml \
  --run-dir Evalsystem/output/runs/ds4_flash_new --display progress
```

**上下文限制：**现有服务报告 checkpoint `/data/user/mxubh/models/DeepSeek/DeepSeek-V4-Flash-0731`，实际 context_length=131,072。按用户选择，评测配置仍保留 262,144 上限，不缩小采样或生成预算。10月15日上午已出现8个未恢复的上下文超限HTTP400采样位；缺少有效判分时整批pass@8仍为空。重新核对的[官方0731配置](https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash-0731/blob/main/config.json)中 max_position_embeddings=1,048,576，模型规格不止128K；当前私有checkpoint的config.json读取被拒绝，未确认其是否另有修改。[SGLang启动参数](https://docs.sglang.io/docs/advanced_features/server_arguments)可设置 `--context-length 262144`，但[0.5.17动态配置接口](https://github.com/sgl-project/sglang/blob/v0.5.17/python/sglang/srt/managers/scheduler.py#L3912-L3927)不支持热改context_length。扩容需要部署方调整配置、重启并验证显存／并发；本轮只读取信息，未改服务或当前评测设置。

仓库位置为 `hkust-hpc3:/data/user/hxu827/Envfactory/ToolAgent`。API 客户端作为后台进程运行在 `ACD-Login-2`，模型计算由现有 DS 服务完成。评测环境为仓库内 `.venv-hpc3`，Python 3.12.4，原 Qwen 环境的 15 项直接依赖固定版本均一致；完整安装版本、配置对照和准备记录保存在 `tmp/hpc3_ds4_pass8_1015/`。

当前正式结果在 `Evalsystem/output/runs/ds4_flash_slime_pass8_1015_c10/`，日志在 `Evalsystem/output/services/ds4_flash_slime_pass8_1015_c10/`，该日志目录的 `runner.sh` 保存本次续跑命令。原并发 2 目录 `ds4_flash_slime_pass8_1015/` 已停止并保留，独立 smoke 仍在原同名 `_smoke/`。`runner.pid` 标识后台进程，`runner.exit` 在脚本结束时写入；进度读取当前正式目录的 `progress.json`，整批结束自动更新 `results.json` 和原始 Grade 汇总。

程序支持按采样断点续跑：`complete` 记录跳过，未完成采样从保存初态重新执行，旧轨迹留在 `details/attempts/history/`，不能接续某条轨迹的中间轮次。运行配置写入 manifest 后冻结，不能靠修改 YAML 热改并发；本次用原 `prepare` 创建仅并发不同的新目录，继承 370 条已结束采样、8 条故障及完整重试历史，再由原 CLI 续跑。停止时的 2 条在运行轨迹已归档并重新开始；没有重置故障补试额度。配置、128 条冻结任务与原始 Grade 对照证据为 `tmp/hpc3_ds4_pass8_1015/c10_comparison.json`，暂停与迁移记录为同目录 `c10_resume_record.json`。再次启动前须确认当前进程已退出；当前 nohup 进程继承了忽略 SIGINT 的设置，不能假定发送 SIGINT 已经停下，停止后应核实进程退出，再续跑。

```bash
ssh hkust-hpc3 'tail -f /data/user/hxu827/Envfactory/ToolAgent/Evalsystem/output/services/ds4_flash_slime_pass8_1015_c10/runner.log'
```

## Qwen3.5-4B Night Mode 对照（2026-10-15）

[4B 配置](configs/slime_20261015_qwen35_4b_pass8.yaml) 沿用同批128条、每题8次、并发2、原始Grade、同一采样参数和生成／上下文／轮数预算；仅更换Solver身份与模型路径。四卡单节点TP=4，16 CPU、192 GiB内存，端口30001，与35B使用独立运行目录。真实smoke与正式1024次采样均已运行，模型实际使用4张A100-SXM4-80GB。

Night Mode记录：`/data/001/cluster/night-mode/tasks/nm-20261015-edd5c29a38ad.md`，日期2026-10-15、北京时间02:00–10:00。用户授权后，远端《查看默认申卡流程》会话在02:12激活真实Goal，session为`night-2026-10-15-7ffbfa7d`。02:26取得单节点四卡并提交，实际节点`host-10-140-45-96`；02:35真实smoke结束，随后完成整批。06:41完成1024/1024次rollout，执行故障0；06:43结束判分，1020条有效、4条grader异常，runner退出码2，平台状态FAILED。异常均为与35B相同的`task-0083`整数调用`charge.get`；平台FAILED由判分异常引起。共同完成判分的127题中，78题八次至少成功一次，**该子集pass@8=78/127=61.42%**；全128题正式pass@8仍为null，可能范围60.9375%–61.71875%。两模型同127题比较，35B高4.72个百分点。保留原始grader，未重跑；Go继续负责10点截止清理及最终核查，其完成状态以远端session为准。[核实结果](../tmp/qwen4b_pass8_1015/completion_comparison.json)。

模型已完整保存到 `/data/002/models/Qwen3.5-4B`，服务器`tmp/qwen4b_pass8_1015/model_ready.json`为`complete=true`；全部文件长度核对通过，两片权重共9,319,828,096字节。服务器HF及CDN下载失败后改由本机从Qwen官方ModelScope发布源向服务器传输；两份权重的发布方大小与SHA元数据和HF当前官方清单一致，未重算模型文件哈希。HF镜像旧索引指向3分片，当前官方发布为2分片，因此以完整官方发布包替换，不混用旧索引。

正式目录：`/data/001/ToolAgent/Evalsystem/output/runs/qwen35_4b_slime_pass8_1015/`；同名加`_smoke/`保存先行真实验证，服务日志在`Evalsystem/output/services/qwen35_4b_slime_pass8_1015/`。整批JSON与进度规则同上；本轮没有修改共享runner、评测器或运行中的35B程序，所有代码保持未提交。

## HPC3 Qwen结果迁移与LLM Judge试跑（2026-10-15）

35B与4B的完整正式运行目录、对应服务日志已从ailab1复制到`hkust-hpc3:/data/user/hxu827/Envfactory/ToolAgent`，相对路径保持`Evalsystem/output/runs/qwen35_slime_pass8_1014/`、`Evalsystem/output/runs/qwen35_4b_slime_pass8_1015/`及同名`services/`。共5,609文件、2,664,493,701字节，SSH/tar传输退出0，逐文件相对路径和大小核对一致，ailab1原件保留。原manifest中的历史机器路径保留为运行来源；LLM Judge直接读取冻结任务、轨迹和状态，不重启SGLang或执行业务工具。

用户指定的`/data/user/hxu827/Envfactory/api.md`指向现有`DeepSeek-V4-Flash`服务。真实服务上限为131,072，试跑Judge设置8轮、单轮16,384／累计32,768输出、temperature=0、请求thinking启用、并发2；原Solver的262,144上下文与生成设置不变。当前API无需鉴权，SDK使用独立环境变量的占位key，不修改`.env`。实际运行主机ACD-Login-3，复用`.venv-hpc3`及现有Judge实现，核心代码与本机逐文件文本比较一致。

两模型各选task-0003、0066、0083的sample_index=0，共6条。依次验证每模型1条后，其余4条并发2；全部完成，退出0，API错误0、重试0。单条17.5–56.7秒，平均40.5秒、中位46.5秒；6条共144.4秒，后4条102.8秒，约2.34条／分钟。31次API调用、43次只读状态检查，累计输入1,299,863／输出15,905 tokens，单请求输入最大64,627。输入用量含工具验证多轮重发，不能视为互不重复的文本量；同服务同时承担DS rollout，指定6样本不是全量随机速度样本。

task-0003两模型原Grade1.0、LLM均通过；task-0066两模型原Grade0.5、LLM均通过；task-0083两模型原grader报错、LLM均未通过，主要证据为预订乘客姓名不符。LLM结论与Grade分开保存，本次只验证通路和速度，未完成全量人工语义校准。新增目录为各run的`details/judgments/hpc3_ds4_smoke_1015/`，配置和实现快照随判分保存。试跑脚本、日志、runtime与summary在服务器`tmp/hpc3_qwen_judge_1015/`；本机同目录保存传输核对和server_snapshot。原整批results.json及抽样涉及的原轨迹／Grade文件大小均未改变，未启动全量LLM判分，未commit。

[结果表](result/Qwen3.5-35B-A3B_vs_Qwen3.5-4B_Results.md) · [试跑统计](../tmp/hpc3_qwen_judge_1015/server_snapshot/tmp/hpc3_qwen_judge_1015/summary.json) · [传输核对](../tmp/hpc3_qwen_judge_1015/transfer_verification.json)。

### 全量追加LLM Judge（2026-10-15）

用户授权清理smoke并判两模型全部128×8条轨迹。HPC3活跃runs中的8个历史smoke目录、两组试跑Judge目录与本次试跑tmp，共11个目录/1,833文件，已移到`Evalsystem/output/archive/`；清单为该目录的`smoke_cleanup_20261015.json`。原正式run与Grade保留。

当时使用专用 HPC3 Judge 启动脚本，配置为[judge_hpc3_ds4.yaml](configs/judge_hpc3_ds4.yaml)。读取指定api.md，沿用试跑API、提示词和预算，各追加1,024条判分。客户端为ACD-Login-3后台进程；按用户明确的“每个Judge并发10”，13:57:49重启为**每组10、总并发20**。新启动进程PID为2277286、2277294，runtime与真实运行记录均确认各10条Judge并行。

该历史脚本已清理。当前按 `api.md` 设置 `HPC3_JUDGE_MODEL`、`HPC3_JUDGE_ENDPOINT` 和 `HPC3_JUDGE_API_KEY` 后，使用统一重判入口：

```bash
.venv-hpc3/bin/python -m Evalsystem judge \
  --run-dir Evalsystem/output/runs/qwen35_new \
  --judge-mode llm --judge-id primary \
  --judge-config Evalsystem/configs/judge_hpc3_ds4.yaml --display progress
```

13:59:52–14:05:28连续观察5.61分钟，11次健康检查均200、服务总请求数24–27、等待队列始终0，已结束的Judge记录中API失败事件为0。相比此前每组5的5分钟窗口，合计处理速度从10.0升至11.1条/分钟；本窗口58条有效判分、4条判分错误，有效速度10.3条/分钟。单条完整Judge平均耗时从约53秒增至91秒（含多轮取证，非单次API延迟）。新错误为2条输出截断、2条判定格式错误。短时运行可承受20并发，但提速有限；前后任务和共享服务负载不同，不能视为严格性能对照，也未完成长时间容量验证。

仅调度并发变化，Judge ID仍为primary。此次重启前35B/4B的159/158条完整LLM评分、2/3条既有错误及全部原始Grade均保留，合计2,370个记录文件大小与修改时间未变；中断的10条Judge检查从头重做，Solver不重跑。此前服务器3项相关检查已覆盖并发续跑与评分保留，本次未改该实现。切换和观察证据在原35B服务目录的`llm_judge_concurrency20_switch.json`、`llm_judge_concurrency20_observation.json`，本地见[核验摘要](../tmp/hpc3_qwen_judge_1015/concurrency20_verification.json)。切换heartbeat保持停用。

结果写在原run的`details/judgments/primary/`，`progress.json`实时更新；结束时`results.json`同时保留Grade与LLM，`summary_primary.md`及`comparison_primary_grade.md`展示LLM汇总和对照。独立LLM重判现在会自动纳入已有原始`grade`，自定义LLM ID也不另生成Grade副本；LLM任务的完成状态只看请求的LLM判分，原grader异常仍独立保留。服务器4项相关检查通过，覆盖Grade保留、自定义ID、缺失判分、Grade续跑和API/SGLang消费者。

对应原`services/<run名>/`保存`llm_judge.log`、PID、runtime、launch记录及最终`llm_judge.exit`。首次启动脚本遗漏await，未产生判分；已修为`asyncio.run(main(...))`重新启动，失败启动记录以`.before_async_fix`保留。源码未commit。此前6条试跑及其tmp现位于archive，上一节的试跑统计是历史记录。

## 历史 ailab1 环境复现与三题测量（2026-09-30 至 10-02）

**当时代码（2026-10-02）：**本机与 `ailab1:/data/001/ToolAgent` 均使用 `minrui/long-horizon-pipeline @ d84de14`，已核对该远端分支最新提交。EnvEval、Qwen runner、reward 展示及 Luna Responses 推理接入在两端保持未提交，临时分支 `cyborvirtue/qwen35-eval` 已删除。上一轮服务器 48 项 EnvEval 回归通过，本机原 47 项及新增失败响应检查通过，后续两端终端记录及只读回放检查通过；本轮 Luna 参数对齐的 6 项受影响检查在两端均通过，真实中转的小型逐轮工具调用及 Judge 请求通过。真实 Luna 请求在本机执行；服务器仅运行 mock / CPU 检查，没有复制 `.env` 或测试服务器 API 连通性。固定依赖与模型分片保留；前次同步备份在 `tmp/minrui_sync_1001/`，Responses 接入证据在 `tmp/luna_responses_1002/`，本轮参数对齐前的服务器源文件、检查日志与原始响应在 `tmp/luna_gen_align_1002/`。

服务器工作目录为 `/data/001/ToolAgent`。CPU 环境已配置到仓库内 `.venv`：Python 3.12.3，15 个项目及检查依赖与本机 `toolagent` 环境的版本一致；通过 `--system-site-packages` 保留服务器原有 CUDA PyTorch。本机 Python 为 3.12.14，服务器 PyTorch 为镜像自带的 CUDA 版本，不能称为整个环境逐包完全相同。

```bash
ssh ailab1 'cd /data/001/ToolAgent && .venv/bin/python -m Evalsystem --help'
# 在服务器的交互终端中：
cd /data/001/ToolAgent
source .venv/bin/activate
```

服务器实际通过：84 项测试和 2 个 subtest；9 个生成、转换、评测入口导入；v5 的 23 个环境加载及状态编写兼容检查；iter6 三题参考工具调用重放、终态精确匹配、原 Grade 接受参考并拒绝 no-op；RL 和 QueryGen JSON 输入冻结；现有 Qwen3.6-27B 的 tokenizer、XML 工具解析及观察消息追加。依赖版本和完整证据保存在 `tmp/ailab1_repro_0930/`，冻结输入分别在 `output/runs/ailab1_iter6_prepare_0930/` 和 `output/runs/ailab1_query_prepare_0930/`。CPU 复现阶段未调用模型或提交 GPU 作业；下述 Qwen 实测随后单独完成。RL/SFT 训练和新环境生成未在本次环境验证中运行。

**保留的负结果：**旧文件 `data_v5/queries/20260916_171113_evo_deepseek_sol_deepseek_ida9a11eef.json` 可导出 3 行 SFT，但当前转换器拒绝其旧 Turn 格式，verl/Slime RL 均为零行，CLI 仍退出 0。这不是依赖故障，也不是成功的 RL 转换。独立 `scripts/gen/run_rollout.py` 需要保存 Design spec 与 declarative tool calls 的 checkpoint；本轮现有候选中未找到满足该要求的源文件，不能将上述三题 Session 重放冒充该独立命令的成功。新 RL 导出和独立命令验证须使用对应版本的原始 checkpoint，原旧数据不改写。

GPU 通过 Clusterx 作业申请；开发容器没有 GPU 不表示集群没有 GPU。已阅读服务器 `/data/001/clusterx-manage-jobs/skills/clusterx-manage-jobs/SKILL.md` 及配置、CLI 说明。既有保护配置和共享 tmpdir 的开发端预检通过；安装版本为 2026.7.28，已核对其实际 help，skill 的已测试版本为 2026.8.19，本轮作业侧 GPU、共享环境、通信和模型加载均已实际验证。本轮不升级集群工具。

**Qwen3.5-35B-A3B 已完成真实测量：**原三个 query、每题四次，12/12 正常求解；Grade 2/12（16.7%），LLM Judge 3/12（25.0%），两种判分均完整有效，1 条分歧。[同三题合并分析与限制](output/runs/qwen35_iter6_pass4_0930/README.md)。模型使用服务器已有完整 BF16 checkpoint `/data/002/models/Qwen3.5-35B-A3B`；14 个分片与官方清单大小一致，无需重复下载约 67 GiB 权重。

当时的专用 GPU 启动脚本在 Clusterx 作业内启动独立 SGLang，先一题一次 Grade smoke，再原三题四次 rollout 和 Grade。该历史脚本已清理；当前部署服务后使用统一评测入口，复现三题须显式传入原配置和数据根目录。实际为 2×A100 80GB、SGLang 0.5.17、Torch 2.11.0 / CUDA 13.0、TP=2；服务参数与公开输入已核对，原评分器未修改。[iter6_qwen35_pass4.yaml](configs/iter6_qwen35_pass4.yaml) 保留 API 基线的采样和预算。训练流程仍独立于本次评测。

当时推理依赖在 `.venv-sglang-server`，评测复用共享 `.venv`，启动脚本在作业内检查所需依赖的导入并保存实际版本。GPU 节点没有外网，不在线安装依赖，不执行 API Judge；LiteLLM 的价格表直接使用包内备份。服务日志在 `output/services/<运行目录名>/`，结果在 `output/runs/<运行目录名>/`。SGLang 0.5.18 的 NVIDIA RC 依赖下载失败及首次 GPU 依赖安装失败已保留于执行证据。

新建一次独立运行时，先在 GPU 作业中部署 SGLang，再从 ToolAgent 根目录评测：

```bash
export QWEN_CHECKPOINT=/data/002/models/Qwen3.5-35B-A3B
export QWEN_ENDPOINT=http://127.0.0.1:30000
export TOOLAGENT_ROOT="$PWD/Evalsystem/evaldata/toolagent_slime_rl_20261014-1"
.venv/bin/python -m Evalsystem \
  --config Evalsystem/configs/slime_20261014_qwen35_pass8.yaml \
  --run-dir Evalsystem/output/runs/qwen35_new --display progress
```

GPU 完成后，将整个运行目录同步到能访问 Judge API 的主机，在 ToolAgent 根目录对保存的轨迹判分；不会重采样。此次服务器开发端也无法连接 API，因此本机完成了 local_api 判分，配置与 API 基线 compact_context 逐项相同。

```bash
python -m Evalsystem judge --run-dir Evalsystem/output/runs/qwen35_new \
  --judge-mode llm --judge-id local_api
```

模型部署依据：[Qwen3.5-35B-A3B 官方说明](https://huggingface.co/Qwen/Qwen3.5-35B-A3B)。实际 GPU 与判分记录已保存；GPU 资源已释放。
