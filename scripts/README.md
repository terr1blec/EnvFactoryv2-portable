# ToolAgent scripts 使用指南

所有命令默认从仓库根目录运行。各目录按职责分工，不需要依次执行全部脚本。

| 目录 | 作用 | 主要入口 |
|---|---|---|
| `gen/` | 生成任务、环境与生态；重放参考轨迹 | [run_gen.py](gen/run_gen.py)、[run_rollout.py](gen/run_rollout.py) |
| `data/` | 按评测证据分流、导出训练数据并打包冻结环境 | [split_training_data.py](data/split_training_data.py)、[process_data.sh](data/process_data.sh) |
| `ms-swift/` | MS-Swift 4.6.2 原生 full SFT，无 ToolAgent 训练插件 | [run_sft.sh](ms-swift/run_sft.sh)、[setup_swift.sh](ms-swift/setup_swift.sh) |
| `slime/` | GRPO/PPO；转换 HF 权重为 Megatron 格式 | [run_grpo.sh](slime/run_grpo.sh)、[run_ppo.sh](slime/run_ppo.sh)、[convert_ckpt.sh](slime/convert_ckpt.sh) |
| `eval/` | 准备 AutomationBench 环境和启动前检查 | [setup_automationbench.sh](eval/setup_automationbench.sh)、[automationbench_launch.sh](eval/automationbench_launch.sh) |
| `analysis/` | 查看生态质量与环境分布，不作为训练入口 | [ecosystem_quality_report.py](analysis/ecosystem_quality_report.py)、[visualize_envs.py](analysis/visualize_envs.py) |
| `utils/` | checkpoint 转换任务准备与运行收尾辅助 | 按所用工具的参数说明执行 |

常见顺序：生成任务与有效评测证据 → `data/` 分流/导出 → `ms-swift/` 或 `slime/` 训练 → 转换 checkpoint、评测与分析。先固定 train/holdout 边界。

## data：训练数据分流

默认策略为 `success-count-v1`。student 与 teacher 都必须有完整的 8 次有效评测。

| Student 成功次数 | Teacher 成功次数 | 去向 |
|---|---|---|
| 0/8 | 至少 1/8 | SFT |
| 6/8、7/8、8/8 | 任意 | SFT |
| 其余，包括双方 0/8 | 任意 | RL |

成功次数来自完整成功 verdict，不从连续奖励均值推算。任务必须通过质量和指纹门槛；SFT 分流不代表一定有可训练示范。没有合格轨迹的任务保留零行记录，不静默改分到 RL。

选择不存在的输出目录：

```bash
python -m scripts.data.split_training_data \
  --task-root /path/to/training-task-roots \
  --output-dir /path/to/new-export \
  --split-policy success-count-v1 \
  --sft-policy all-distinct-teacher \
  --sft-schema reasoning-action
```

旧 reward-band manifest 默认被拒绝，只有显式 `--split-policy legacy-reward --split-manifest ...` 才回放旧分流。旧分流兼容不保证新版 mask 与旧数据逐字相同。

## ms-swift：原生数据与 batch 监督

- 正式版本锁定 **ms-swift==4.6.2**；[上游 PR #9968](https://github.com/modelscope/ms-swift/pull/9968) 的修复已包含在该版本。Qwen3.5 native formatter 输出 `null/true/false`，字符串 `None/True` 不改成 JSON 值。
- [process_data.py](../src/data/process_data.py) 导出 Swift agent JSONL：`messages` 包含 `system/user/assistant/tool_call/tool_response`，`tools` 为 JSON 字符串，assistant/tool_call 的 `loss` 为明确布尔值。直接交给 Swift，不再离线渲染 labels 或加载 DatasetDict。
- 一个实际输出的连续 tool-call batch 中，只要一条调用被 mask，整个 batch 及其对应 reasoning 都不参与 loss。包括执行失败、已有 `loss=false`、紧邻同名同参数同响应调用、损坏配对；策略为 `any-masked-call-masks-batch-and-reasoning-v2`。
- 不删除 reasoning/调用/响应，不把 parallel calls 拆成串行回合。与被 mask batch 无关的独立恢复与 final reply 保留各自监督；历史 false 不恢复。
- Swift 合并并行调用只取首条有值的 flags，**上游并不执行 batch AND**，所以必须由导出器提前统一；启动器直接消费导出结果，不做第二遍数据转换。
- 必须用 `--template_backend swift`。该路径原生将相邻 assistant 的文本、loss、loss_scale 拼成对应片段，能同时监督 reasoning、mask 后接 calls；Jinja backend 不等价。
- 数值权重使用 message 字段 **`loss_scale`**，不是 LLaMA-Factory V1 的 `loss_weight`。启动器明确使用 `--is_binary_loss_scale false`；否则 default 策略的 binary 模式会忽略小数权重。一个正监督的并行 batch 内权重必须相同，不支持无插件逐调用不同权重。示例：`{"role":"assistant","content":"回答","loss":true,"loss_scale":0.5}`。
- 严格 reasoning-action 模式仍要求当前真实 reasoning、至少一个可监督 schema-valid action 与 final reply。

旧 per-call 数据或旧版仅 mask calls、未同步 mask 对应 reasoning 的数据，需要从原任务重新导出到新目录。不要直接复用旧 JSONL；不再保留一次性迁移/归一化脚本。重新导出也会重新检查当前 reasoning、action 与 final reply 的有效监督。

### reasoning_loss_weight：只调整 reasoning 监督

两个导出入口均支持 `--reasoning_loss_weight` / `--reasoning-loss-weight`，默认 `1`。接受有限非负数。

| 参数 | 原本可监督 reasoning | Swift 数据字段 |
|---|---|---|
| `1` | 原强度 | `loss=true`，省略 `loss_scale`，与不传参数一致 |
| `0.5` | token CE 权重为一半 | `loss=true, loss_scale=0.5` |
| `0` | 不监督，仍保留文本 | `loss=false, loss_scale=0` |

原本受 batch、历史或既有 false 影响的 reasoning 始终不监督。权重也作用于恢复和最终回复前的 reasoning，但不改变工具调用、普通正文、最终答案及 EOS 的监督。它不会反向 mask 正常 tools。

候选质量检查先按原有硬 mask 执行，之后才施加 reasoning 权重。因此 `0` 不会筛空 reasoning-action 数据，也不会放宽候选准入；三版应保留相同样本和文本。发布校验需要显式提供权重，不从 metadata 自动放宽检查。

```bash
PYTHONHASHSEED=0 python -m scripts.data.split_training_data \
  --task-root ../ToolAgent-data/tasks \
  --split-manifest ../ToolAgent-data/data/data_2069/manifest.json \
  --output-dir ../ToolAgent-data/data/data_2069_reasoning_weight_0.5 \
  --sft-policy all-distinct-teacher --sft-schema reasoning-action \
  --reasoning-loss-weight 0.5

# 通用处理入口也支持同一个参数：
python -m src.data.process_data --raw_data_folder /path/to/tasks \
  --swift_sft_output_path /path/to/new-sft.jsonl --reasoning_loss_weight 0.5
```

Swift 训练使用 `--is_binary_loss_scale false`，现有 launcher 已设置。loss 分母是未 mask 的 label 数量，不是权重之和：`0.5` 保留 reasoning 的计数，`0` 会移除该计数。动作标签未改，但权重为零时其归一化梯度占比可能增加；这不是固定分母的自定义加权 loss。

### 原生 formatter 与模型资产

`--template_backend swift` 使用框架原生 formatter，不通过模型保存的 Jinja 渲染 SFT；旧 Jinja 中的 null/bool 表达式不是启动门槛，也无需提前修改模型资产。启动器不修 tokenizer/processor、不加载项目插件。框架升级及 checkpoint 保存并不自动修复旧 Jinja；后续若改用 Jinja 推理路径，需要独立验证其渲染行为。共享 [qwen_tool_serialization.py](../src/utils/qwen_tool_serialization.py) 仍服务 RL 历史渲染，不是 Swift plugin，不能随训练插件一起删除。

### 启动、依赖与验证

```bash
MODEL_SIZE=4 MODEL_PATH=/path/to/Qwen3.5-4B \
TRAIN_FILE=/path/to/new-sft/train.jsonl \
DRY_RUN=1 bash scripts/ms-swift/run_sft.sh
```

- `DRY_RUN=1` 只验证本地模型/数据路径、解释器可用性、GPU/SP/GBS 配置并打印命令，不调用 Python 或 torchrun，不检查已安装版本、JSONL masks 或模型 Jinja。删去它才启动训练；必须使用 setup 固定的 4.6.2 环境和当前导出器的数据。启动器不安装环境；[setup_swift.sh](ms-swift/setup_swift.sh) 是用户另行显式运行的环境准备脚本，不由 launcher 调用。
- 单节点 8 GPU，GBS64；2B 为 SP2 × micro4 × accumulation4，4B 为 SP2 × micro2 × accumulation8，9B 为 SP4 × micro1 × accumulation32。有效 GBS = GPU/SP × micro × accumulation。
- BF16、FA2、padding-free、gradient checkpointing、DeepSpeed；训练完整 LM，冻结 vision/aligner。默认不使用 Liger，避免自定义数值 loss 被 fused 路径绕开。
- 默认 `MAX_LENGTH=65536`、`TRUNCATION_STRATEGY=delete`，明确 `--lazy_tokenize false` 以提前编码并过滤超长行，不使用 lazy 模式换取其它样本的重试行为，也不默认 right 截断。调整上下文前先审计数据长度；要保留所有行需足够长的 context 并单独验证显存。显式 right 截断可能丢失 final reply。
- 强制 fresh encoding，不复用旧 plugin 或预分词 labels。显式 `--load_args false` 避免旧 checkpoint 配方覆盖 full SFT；同时关闭 remote-plugin trust 和环境 opt-in，不加载 `--external_plugins`。`src/train/` 旧插件包已删除。
- Qwen3.5 模型要求 Transformers `>=5.2.0,<5.27.0`；padding-free/SP1 训练还有 `>=5.9.0` 门槛，setup 因此统一选择 `>=5.9.0,<5.27.0`。GPU/CUDA/FA2/FLA/DeepSpeed 兼容必须在目标训练环境单独确认。本地 tokenizer CPU 测试不是 GPU 训练证明。

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q \
  tests/test_swift_launch.py \
  tests/test_sft_call_masking.py tests/test_qwen_tool_serialization.py \
  tests/test_split_training_multi.py tests/test_split_success_counts.py

# 在 Swift 4.6.2 环境中，以本地 tokenizer metadata 跑真实 native encoding / save-readback：
TOOLAGENT_TEST_TOKENIZER=/path/to/Qwen3.5-metadata \
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 \
python -m pytest -p no:cacheprovider -q tests/test_swift_native.py
```

启动器不修改已发布数据或现有环境；数据重新导出、环境安装与 GPU 训练均需分别显式执行。
