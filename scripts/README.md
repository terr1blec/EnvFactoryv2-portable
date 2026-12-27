# ToolAgent scripts 使用指南

命令默认从仓库根目录运行，各目录按职责分工，不需要依次执行全部脚本。

| 目录 | 作用 | 主要入口 |
|---|---|---|
| `gen/` | 生成任务、环境与生态；重放参考轨迹 | [run_gen.py](gen/run_gen.py)、[run_ecogen.py](gen/run_ecogen.py)、[run_envgen.py](gen/run_envgen.py)、[run_rollout.py](gen/run_rollout.py) |
| `data/` | 导出 RL/SFT 训练数据并打包冻结环境（保留任务身份、family 分组与 schema exporter pin） | [process_data.sh](data/process_data.sh)、[process_data.py](../src/data/process_data.py) |
| `sft/` | teacher 数据构建和清理（不是训练 launcher） | [build_teacher_sft.py](sft/build_teacher_sft.py)、[clean_shared_sft.py](sft/clean_shared_sft.py) |
| `ms-swift/` | MS-Swift 4.6.2 原生 full SFT，无 ToolAgent 训练插件 | [run_sft.sh](ms-swift/run_sft.sh)、[setup_swift.sh](ms-swift/setup_swift.sh) |
| `slime/` | GRPO/PPO；转换 HF 权重为 Megatron 格式 | [run_grpo.sh](slime/run_grpo.sh)、[run_ppo.sh](slime/run_ppo.sh)、[convert_ckpt.sh](slime/convert_ckpt.sh) |
| `eval/` | AutomationBench 环境和启动前检查 | [setup_automationbench.sh](eval/setup_automationbench.sh)、[automationbench_launch.sh](eval/automationbench_launch.sh) |
| `analysis/` | 生态质量、任务池质量与环境分布分析，不作为训练入口 | [ecosystem_quality_report.py](analysis/ecosystem_quality_report.py)、[task_quality_report.py](analysis/task_quality_report.py)、[audit_hard_pool.py](analysis/audit_hard_pool.py)、[visualize_envs.py](analysis/visualize_envs.py) |

## 数据契约：不迁移整包协议

本分支不包含 standalone grade/task-dir splitter 或 reward-band manifest 回放，不能照搬未验证缓存替代任务资格门槛。SFT 轨迹选择由 `process_data.py` 的 `--sft-selection-policy` 控制：默认 `clean-first`，可显式使用 `all-distinct`。[process_data.py](../src/data/process_data.py) 提供 `validate_swift_row`，用于检查导出的 native JSONL、boolean loss、batch/reasoning masks 与 final reply。

## ms-swift：原生数据与 batch 监督

- 目标版本锁定 **ms-swift==4.6.2**。[上游 PR #9968](https://github.com/modelscope/ms-swift/pull/9968) 所对应的 native Qwen3.5 formatter 契约为 `null/true/false`，字符串 `None/True` 不应改成 JSON 值；必须在目标版本实测确认。
- [process_data.py](../src/data/process_data.py) 导出 Swift agent JSONL：`messages` 包含 `system/user/assistant/tool_call/tool_response`，`tools` 为 JSON 字符串，assistant/tool_call 的 `loss` 为明确布尔值。直接交给 Swift，不预渲染 labels 或加载旧 DatasetDict。
- 一个实际输出的连续 tool-call batch，只要一条调用被 mask，整个 batch 及其对应 reasoning 都不参与 loss。包括执行失败、已有 `loss=false`、紧邻同名同参数同响应调用、损坏配对；策略为 `any-masked-call-masks-batch-and-reasoning-v2`。
- 保留 reasoning/调用/响应；不把 parallel calls 拆成串行回合。与被 mask batch 无关的独立恢复、普通正文及 final reply 保留各自监督；历史 false 不恢复。
- Swift 4.6.2 合并并行调用取首条 flags，不自动执行 batch AND；必须由导出器提前统一。启动器不做第二遍数据转换。
- 必须用 `--template_backend swift`：native 路径按相邻 assistant 片段的 loss/loss_scale 监督；Jinja backend 不等价。
- 数值权重使用 message 字段 **`loss_scale`**，不是 LLaMA-Factory 的 `loss_weight`。启动器使用 `--is_binary_loss_scale false`，并关闭 Liger。并行正监督 batch 内要求一致权重，不支持无插件逐调用不同权重。
- 显式 reasoning-action 仍要求当前真实 reasoning、至少一个可监督 schema-valid action 和实际 final reply。think-only/unclosed terminal reasoning 及显式生成截断不能冒充 final answer；正常 final-only 回复和普通正文中的 literal tag 不误杀。

旧 per-call 数据或仅 mask calls、未同步 mask 对应 reasoning 的数据，需要从原任务重新导出到新目录，不直接复用旧 JSONL。重新导出也必须重新检查原有身份与源准入门槛。

### reasoning_loss_weight：只调整 reasoning

通用导出入口支持 `--reasoning_loss_weight` / `--reasoning-loss-weight`，默认 `1`，接受有限非负数：

| 参数 | 原本可监督 reasoning | Swift 数据字段 |
|---|---|---|
| `1` | 原强度 | `loss=true`，省略 `loss_scale`，与不传参数一致 |
| `0.5` | token CE 权重为一半 | `loss=true, loss_scale=0.5` |
| `0` | 不监督，仍保留文本 | `loss=false, loss_scale=0` |

原本受 batch、历史或既有 false 影响的 reasoning 始终不监督。权重作用于恢复和最终回复前 reasoning，但不改变 tools、普通正文、最终答案及 EOS。候选准入先按原硬 mask 检查，之后才加权：零权重不放宽源准入，不反向 mask 正常 tools。行校验要显式给权重，不从 metadata 自动放宽。

```bash
python -m src.data.process_data --raw_data_folder /path/to/tasks \
  --swift_sft_output_path /path/to/new-sft.jsonl --reasoning_loss_weight 0.5
```

目标原生 loss 分母为未 mask label 数量，不是权重之和：`0.5` 保留 reasoning 计数，`0` 移除该计数。动作标签虽未改，零权重时其归一化梯度占比可能增加；这不是固定分母自定义 weighted loss。

### DRAW v2（dynamic_cap_v2）：逐块 reasoning 权重

除了全局常数 `reasoning_loss_weight`，导出器还支持 `--reasoning-weight-policy dynamic_cap_v2`（DRAW v2），以**渲染后的真实 token 数** `T_i` 对每个受监督 reasoning 块计算 `loss_scale`：

`u_i = w0 * min(1, (T0 / T_i) ** alpha) * m_role * m_poison * cluster_factor`，`w_i = min(w0, max(0, u_i))`

- `--reasoning-t0`：健康 token 预算，默认 `400`；`alpha=1.0` 时 `T_i > T0` 的块严格满足 `w_i * T_i <= w0 * T0`（下限必须为 0；旧 `0.05` 下限会破坏封顶）。
- `--reasoning-alpha`：尾部指数，默认 `1.0`，必须 `>= 1`；`1.25` 额外惩罚仅作单独消融。
- `--reasoning-final-scale`：非错误恢复且 `T_i > T0` 的最终回复思考块乘子，默认 `0.4`。
- `--reasoning-poison-scale`：高置信 grader/rubric/benchmark 猜测块乘子，默认 `0.1`（保守检测：>=2 个高置信词，或 >=1 个且 doubt 密度 >2/1k 字）。命中会记入 `metadata.reasoning_loss_policy.blocks[].grader_aware`，请抽样复核。
- `--reasoning-tokenizer PATH`：`dynamic_cap_v2` 必填的本地 Qwen3.5 tokenizer 路径；当前 `token_basis` 为 `hf-content`（对含 think 标记的完整 reasoning 消息内容计数，不含 chat-template 边界 token；记录在 metadata，可与后续 Swift-template label-span 实现切换）。
- 错误恢复（上一轮 tool result 为失败）的思考块不乘 `final_scale`（仍受长度封顶与 poison 乘子）；空思考块跳过。
- 若 `w_i == 0`，写 `loss=false, loss_scale=0`（MS-Swift 会把该消息 label 置 -100，分母随之变化）；默认乘子均 >0，不会出现 0 权重。常数策略 `constant`（默认）行为与旧版逐字节一致。
- 导出时在 `metadata.reasoning_loss_policy` 记录 `policy / config / tokenizer / token_basis / blocks / summary`（supervised_tokens、weighted_tokens、capped_blocks、grader_blocks、recovery_blocks、final_blocks 等），包级 `manifest.json` 记录 `reasoning_weight_policy` 与 `reasoning_weight_config`。
- 校验：`validate_swift_row(..., reasoning_weight_policy="dynamic_cap_v2")` 要求每个受监督 reasoning 显式带 `loss_scale` 且 `0 < scale <= reasoning_loss_weight`，被 mask 的 reasoning 必须 `loss_scale=0`；`validate_data` 依据 metadata 同样检查上限。
- 注意：DRAW 只改变梯度权重；`w_i=0` 不会移除前向 attention 看到的前缀文本，仍需 Hindsight Compression；它也不修 action 策略、tool 协议或弃权数据（详见 analysis/benchmark/draw-audit.md）。

```bash
python -m src.data.process_data --raw_data_folder /path/to/tasks \
  --swift_sft_output_path /path/to/new-sft.jsonl \
  --reasoning-weight-policy dynamic_cap_v2 --reasoning-loss-weight 1.0 \
  --reasoning-t0 400 --reasoning-alpha 1.0 --reasoning-final-scale 0.4 \
  --reasoning-poison-scale 0.1 --reasoning-tokenizer /path/to/Qwen3.5-tokenizer
```

单测：`tests/test_reasoning_weights.py`（纯函数、CLI、导出器集成、validator、`validate_data`）。默认不启用；上线前须做匹配预算的 5-arm SFT 消融与 3 层 `validate_data` 验收。

### 原生 formatter 与模型资产

Native SFT 不通过模型保存的 Jinja 渲染，无需提前修改 tokenizer/processor，不加载项目插件。框架升级和 checkpoint 保存不自动修复旧 Jinja；RL/eval 或后续 Jinja 推理需独立验证。[qwen_tool_serialization.py](../src/utils/qwen_tool_serialization.py) 服务真实 RL/eval 渲染，不是训练 plugin。

### 启动、依赖与验证边界

```bash
MODEL_SIZE=4 MODEL_PATH=/path/to/Qwen3.5-4B \
TRAIN_FILE=/path/to/new-sft/train.jsonl \
DRY_RUN=1 bash scripts/ms-swift/run_sft.sh
```

- `TRAIN_FILES` 保留为 hard-primary 的单一 JSONL 路径 alias，与 `TRAIN_FILE` 同时设置时必须一致；路径含空格仍为一个 argv，不按空格拆数据集。
- `DRY_RUN=1` 只检查本地模型/数据路径、解释器可用性、GPU/SP/GBS 并打印命令；不调用 Python/torchrun，不检查安装版本、JSONL masks 或模型 Jinja。不表示 GPU 训练或 4.6.2 API gate 已通过。
- 单节点默认 8 GPU，GBS64：2B 为 SP2×micro4×acc4，4B 为 SP2×micro2×acc8，9B 为 SP4×micro1×acc32。有效 GBS=GPU/SP×micro×acc。
- BF16、FA2、padding-free、gradient checkpointing、DeepSpeed；训练完整 LM，冻结 vision/aligner。显式 fresh encoding、`--load_args false`、禁用 remote-plugin trust，不复用旧 plugin 或预分词 labels。
- 保留 `MAX_LENGTH=65536` 和 `TRUNCATION_STRATEGY=delete` 安全默认；`--lazy_tokenize false` 提前编码过滤超长样本。right/left 仅显式选择；right 可能丢失 final reply，不支持 chat 的 split 截断。
- [setup_swift.sh](ms-swift/setup_swift.sh) 是用户单独显式运行的环境准备脚本，不由 launcher 调用。目标 Python3.12/CUDA12.8、torch2.9.1、FA2/FLA/DeepSpeed ABI 与硬件仍需在专用环境确认。不要在共享环境运行安装。
- 目标 Qwen3.5 registry gate 为 Transformers `>=5.2.0,<5.27.0`；padding-free/SP1 还有 `>=5.9.0` 门槛，因此 setup 选择 `>=5.9.0,<5.27.0`。这不是本机已验证的版本/训练声明。

```bash
PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 \
python -m pytest -p no:cacheprovider -q \
  tests/test_swift_launch.py \
  tests/test_sft_call_masking.py tests/test_reasoning_loss_weight.py

# 仅已有专用 Swift4.6.2 环境与本地tokenizer metadata 时：
TOOLAGENT_TEST_TOKENIZER=/path/to/Qwen3.5-metadata \
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 \
python -m pytest -p no:cacheprovider -q tests/test_swift_native.py
```

本轮不安装、不联网、不启动训练。Optional native tests 若缺 metadata 或精确 Swift4.6.2 会 skip；CPU tokenizer/mask/save-readback 不证明 CUDA/SP/FA2/FLA/DeepSpeed 或 Qwen 多模态 processor 可运行。环境安装、数据再导出与 GPU 训练均需分别显式执行。
