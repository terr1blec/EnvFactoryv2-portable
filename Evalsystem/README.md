# EnvEval

读取 pipeline 导出的 **RL JSONL** 或 QueryGen 原始 JSON，从每条任务保存的初态独立 rollout。RL 数据可用原始 grade function 和 LLM Judge；无评分函数的 QueryGen JSON 用 LLM Judge。支持 DeepSeek API、OpenAI 兼容中转与已有 Qwen/SGLang 服务。

## 文件结构与运行逻辑

```text
Evalsystem/
  __init__.py, __main__.py, run.py  Python/CLI 入口与流程调度
  configs/                       独立默认预算及 RL、QueryGen JSON 实验配置
  core/                          读取任务、冻结配置和保存记录
  runtime/                       模型后端、工具会话与独立 rollout
  evaluation/                    原始 Grade、LLM Judge、对照与汇总
  ui/                            终端显示
  output/                        本地运行产物，不纳入 Git
```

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

Slime 与 verl RL JSONL 均可直接读取；输入也可使用加引号的 glob。环境注册表与 Python 工具代码必须随数据可访问，单个 JSONL 不包含整个可执行环境。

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

**构题难度** `low / medium / high` 来自 QueryGen Forward Judge：看求解者要发现和推导哪些信息、处理多少相互作用的条件，不按工具调用数判断。它不由 grade function 产生。EnvEval 保留输入中已有的标签，若 JSON 含理由则一并保存；缺失时显示“未标注”。**实测通过率**由独立 rollout 的 Judge 结果计算，两者分开看。 评分表同时显示**Grade 平均 reward**：全部计划采样的原始 `grade_report.reward` 均值（0–1），包含未完全成功的尝试，不叠加训练 penalty / success bonus；缺少有效 Grade 判分时显示 `—`。通过率采用当前表所选 Judge 的通过次数／计划次数，Judge ID 显式标注，LLM 表也只读取已保存的 Grade 分数，不调用评分器或 API。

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

可选参数：`row`、`config`、`judge_mode="grade"/"llm"/"both"`、`display="normal"/"full"/"quiet"`。默认双Judge、quiet。省略 `run_dir` 自动创建时间戳目录；`await evaluate(run_dir=previous_run_dir)` 按冻结配置续跑，已完成的采样不重跑。不要对同一目录并发启动多个评测。

QueryGen JSON 的 Python 入口为 `await evaluate(query_json="/path/to/query_checkpoint.json", samples=4)`；其默认 Judge 模式为 `llm`。若显式要求 `grade`，缺少合格评分函数会在准备阶段报错。

## 输出与终端

结果统一保存于 `Evalsystem/output/runs/<运行名>/`：

| 文件 | 用途 |
| --- | --- |
| `README.md` | 本次输入与结果入口 |
| `summary_grade.md` / `summary_primary.md` | 原始Grade / LLM 的逐题通过数/总次数、通过率 |
| `comparison_primary_grade.md` | 同一条轨迹的判分分歧 |
| `console.log` | 完整输入、可用的思考正文或摘要、工具参数及结果，按时间记录 |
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
```

自定义Judge配置只包含 `judge:` 下的字段。已有运行配置冻结；改变设置须用新运行目录，改变判分须用新Judge ID。退出码0表示流程完整，2表示仍有未解决判分/任务问题，1表示执行入口错误。

## ailab1 环境复现与本地模型运行（2026-09-30）

**当前代码（2026-10-02）：**本机与 `ailab1:/data/001/ToolAgent` 均使用 `minrui/long-horizon-pipeline @ d84de14`，已核对该远端分支最新提交。EnvEval、Qwen runner、reward 展示及 Luna Responses 推理接入在两端保持未提交，临时分支 `cyborvirtue/qwen35-eval` 已删除。上一轮服务器 48 项 EnvEval 回归通过，本机原 47 项及新增失败响应检查通过，后续两端终端记录及只读回放检查通过；本轮 Luna 参数对齐的 6 项受影响检查在两端均通过，真实中转的小型逐轮工具调用及 Judge 请求通过。真实 Luna 请求在本机执行；服务器仅运行 mock / CPU 检查，没有复制 `.env` 或测试服务器 API 连通性。固定依赖与模型分片保留；前次同步备份在 `tmp/minrui_sync_1001/`，Responses 接入证据在 `tmp/luna_responses_1002/`，本轮参数对齐前的服务器源文件、检查日志与原始响应在 `tmp/luna_gen_align_1002/`。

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

[run_enveval_sglang.sh](../scripts/gen/run_enveval_sglang.sh) 在 Clusterx 作业内启动独立 SGLang，先一题一次 Grade smoke，再原三题四次 rollout 和 Grade。实际为 2×A100 80GB、SGLang 0.5.17、Torch 2.11.0 / CUDA 13.0、TP=2；服务参数与公开输入已核对，原评分器未修改。[iter6_qwen35_pass4.yaml](configs/iter6_qwen35_pass4.yaml) 保留 API 基线的采样和预算。训练流程仍独立于本次评测。

推理依赖在 `.venv-sglang-server`，评测复用共享 `.venv`，runner 在作业内核对固定依赖。GPU 节点没有外网，不在线安装依赖，不执行 API Judge；LiteLLM 的价格表直接使用包内备份。服务日志在 `output/services/<运行目录名>/`，结果在 `output/runs/<运行目录名>/`。SGLang 0.5.18 的 NVIDIA RC 依赖下载失败及首次 GPU 依赖安装失败已保留于执行证据。

新建一次独立运行时，在 ailab1 使用现有 Clusterx 配置：

```bash
source /data/001/cluster/env.sh
clusterx-exec --cwd /data/001/ToolAgent -- run \
  -J toolagent-qwen35-new -N 1 --gpus-per-task 2 --cpus-per-task 16 \
  --memory-per-task 192 --shm-size-gib 32 --priority 1 --no-env \
  -e EVAL_RUN_DIR=/data/001/ToolAgent/Evalsystem/output/runs/qwen35_new \
  bash /data/001/ToolAgent/scripts/gen/run_enveval_sglang.sh
```

GPU 完成后，将整个运行目录同步到能访问 Judge API 的主机，在 ToolAgent 根目录对保存的轨迹判分；不会重采样。此次服务器开发端也无法连接 API，因此本机完成了 local_api 判分，配置与 API 基线 compact_context 逐项相同。

```bash
python -m Evalsystem judge --run-dir Evalsystem/output/runs/qwen35_new \
  --judge-mode llm --judge-id local_api
```

模型部署依据：[Qwen3.5-35B-A3B 官方说明](https://huggingface.co/Qwen/Qwen3.5-35B-A3B)。实际 GPU 与判分记录已保存；GPU 资源已释放。
