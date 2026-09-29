# EnvEval

读取 pipeline 导出的 **RL JSONL**，从每条任务保存的初态独立 rollout，再分别用**原始 grade function**和 **LLM Judge**判分。支持 DeepSeek API 与已有 Qwen/SGLang 服务。

## 文件结构与运行逻辑

```text
Evalsystem/
  __init__.py, __main__.py, run.py  Python/CLI 入口与流程调度
  configs/                       独立默认预算及 API、SGLang 实验配置
  core/                          读取任务、冻结配置和保存记录
  runtime/                       模型后端、工具会话与独立 rollout
  evaluation/                    原始 Grade、LLM Judge、对照与汇总
  ui/                            终端显示
  output/                        本地运行产物，不纳入 Git
```

`run.py` 依次读取 RL 行中的公开 prompt、环境初态和评分材料，冻结本次输入与环境代码；每次采样从同一初态单独求解。求解轨迹分别交给两种 Judge，最后汇总通过率与分歧。失败记录保留在运行目录，续跑跳过已完成采样。求解模型只收到公开输入，不收到评分材料。

预算和交互逻辑在 `Evalsystem/` 内配置与实现；不读取 Slime 训练配置，也不改训练 rollout。执行时仍使用项目现有的环境工具、工具解析器和评分函数。

## 一条命令运行

在 `ToolAgent/` 根目录、已安装项目 `requirements.txt` 和 `Evalsystem/requirements.txt` 的 Python 环境中执行。本机可用 `conda activate toolagent`。
`.env` 沿用 `DEEPSEEK_OFFICIAL_API_KEY`、`DEEPSEEK_OFFICIAL_BASE_URL`。

```bash
# DeepSeek API：求解 + 两种 Judge
python -m Evalsystem --input path/to/train_slime_rl.jsonl

# Qwen：使用服务器上已经启动的 SGLang；两种 Judge 中的 LLM 仍走 DeepSeek API
export QWEN_CHECKPOINT=/absolute/path/to/Qwen-checkpoint
export QWEN_ENDPOINT=http://127.0.0.1:30000
python -m Evalsystem --input path/to/train_slime_rl.jsonl --backend sglang
```

`QWEN_CHECKPOINT` 必须包含本地 tokenizer，并与 SGLang 返回的 `model_path` 一致；服务需支持配置的上下文长度。本地模型路径已做模拟服务检查，真实 GPU/checkpoint 验证待服务器完成。

Slime 与 verl RL JSONL 均可直接读取；输入也可使用加引号的 glob。环境注册表与 Python 工具代码必须随数据可访问，单个 JSONL 不包含整个可执行环境。

```bash
# 每题4次，仅评测第0行
python -m Evalsystem --input path/to/train_slime_rl.jsonl --samples 4 --row 0

# 自定义模型、并发、预算等；--input 可覆盖配置中的数据选择
python -m Evalsystem --config Evalsystem/configs/iter6_pass4.yaml
```

此前 `iter6_fullobs_pass4_0929` 的 3 题 × 4 次真实运行使用了 `iter6_pass4.yaml`，12 次 rollout 均正常结束；记录保存在本地 `Evalsystem/output/runs/iter6_fullobs_pass4_0929/`。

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

## 输出与终端

结果统一保存于 `Evalsystem/output/runs/<运行名>/`：

| 文件 | 用途 |
| --- | --- |
| `README.md` | 本次输入与结果入口 |
| `summary_grade.md` / `summary_primary.md` | 原始Grade / LLM 的逐题通过数/总次数、通过率 |
| `comparison_primary_grade.md` | 同一条轨迹的判分分歧 |
| `console.log` | 完整输入、reasoning、工具参数及结果，按时间记录 |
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
