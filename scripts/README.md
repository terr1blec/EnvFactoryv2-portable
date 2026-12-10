# ToolAgent scripts 使用指南

所有命令默认从仓库根目录运行。各目录按职责分工，不需要依次执行全部脚本。

| 目录 | 作用 | 主要入口 |
|---|---|---|
| `gen/` | 生成任务、环境与生态；重放已保存的参考轨迹 | [run_gen.py](gen/run_gen.py)、[run_rollout.py](gen/run_rollout.py) |
| `data/` | 按评测证据分流并导出训练数据；打包冻结环境 | [split_training_data.py](data/split_training_data.py)、[process_data.sh](data/process_data.sh) |
| `ms-swift/` | 准备 MS-Swift 环境、启动 SFT、检查或持久化模板修复；框架适配实现在 `src/train/` | [setup_swift.sh](ms-swift/setup_swift.sh)、[run_sft.sh](ms-swift/run_sft.sh)、[patch_chat_template.py](ms-swift/patch_chat_template.py) |
| `slime/` | 启动 GRPO/PPO；将 HF 权重转换为训练所需的 Megatron 格式 | [run_grpo.sh](slime/run_grpo.sh)、[run_ppo.sh](slime/run_ppo.sh)、[convert_ckpt.sh](slime/convert_ckpt.sh) |
| `eval/` | 准备 AutomationBench 环境和启动前检查；配置 Ray 运行环境 | [setup_automationbench.sh](eval/setup_automationbench.sh)、[automationbench_launch.sh](eval/automationbench_launch.sh) |
| `analysis/` | 查看生态质量与环境分布，不作为训练入口 | [ecosystem_quality_report.py](analysis/ecosystem_quality_report.py)、[visualize_envs.py](analysis/visualize_envs.py) |
| `utils/` | checkpoint 转换任务准备与运行收尾辅助，不替代训练入口 | 按所用工具的参数说明执行 |

常见顺序是：生成任务并准备有效评测证据 → `data/` 分流/导出 → `ms-swift/` 或 `slime/` 训练 → 按需要转换 checkpoint、评测与分析。
训练前先固定 train/holdout 边界；SFT 和 RL 分别使用对应导出的 JSONL，不直接使用原始任务目录。
下面集中说明数据分流、SFT 逐调用监督和统一兼容插件的共同约定。

`scripts/` 只放命令入口，代码职责如下：

| 代码位置 | 职责 |
|---|---|
| `src/data/` | 数据处理、分流与导出，不承载训练框架适配 |
| `src/train/ms-swift/` | [tool_serialization.py](../src/train/ms-swift/tool_serialization.py)、[tool_call_loss.py](../src/train/ms-swift/tool_call_loss.py) 两个适配器与 [toolagent_plugin.py](../src/train/ms-swift/toolagent_plugin.py) 统一插件入口 |
| `src/utils/` | 通用工具；[qwen_tool_serialization.py](../src/utils/qwen_tool_serialization.py) 提供数据导出、历史/推理和训练共享的纯函数 |

Python 公共入口为 `from src.train import ms_swift`：[src/train/__init__.py](../src/train/__init__.py) 通过 `import_module('.ms-swift', __name__)` 桥接带连字符的物理包。该包导出两个适配器和 `install()`；仅导入不加载 Torch/Swift，调用 `install()` 时先安装序列化，再安装 loss 适配。

## data：训练数据分流

默认策略为 `success-count-v1`。student 与 teacher 都必须有完整的 8 次有效评测。

| Student 成功次数 | Teacher 成功次数 | 去向 |
|---|---|---|
| 0/8 | 至少 1/8 | SFT |
| 6/8、7/8、8/8 | 任意 | SFT |
| 其余，包括双方 0/8 | 任意 | RL |

成功次数来自评测结果的完整成功 verdict，不从连续奖励均值推算。任务必须先通过现有质量和指纹门槛；分到 SFT 不代表一定能导出可训练轨迹。没有合格示范的任务会保留零行记录，不静默改分到 RL。

在仓库根目录准备新版本，必须选择不存在的输出目录：

```bash
python -m scripts.data.split_training_data \
  --task-root /path/to/training-task-roots \
  --output-dir /path/to/new-export \
  --split-policy success-count-v1 \
  --sft-policy all-distinct-teacher \
  --sft-schema reasoning-action
```

先固定 train/holdout 边界；不要把留出任务直接传入训练导出。旧 reward-band manifest 默认被拒绝，只有显式 `--split-policy legacy-reward --split-manifest ...` 才回放旧分流。旧分流兼容不代表新版 SFT mask 与旧数据逐字相同。

修改脚本不会回写现有 JSONL。后续先导出新目录，再通过 `TRAIN_FILE` 指定新版本；自定义训练入口也必须加载下面的兼容插件。
仅目录重构不需修改旧 JSONL 的 messages/tools/loss：metadata 中的旧插件路径是导出时的审计记录，不是当前加载入口。使用新的 [run_sft.sh](ms-swift/run_sft.sh) 或下方统一 `--external_plugins` 启动即可，仍需重新编码，不复用旧 token labels。

## ms-swift：逐调用监督

- 工具执行明确失败时，只将该调用设为 `loss=False`。识别执行层 error/error_code、明确 success=false、调用拒绝和标准错误包装；不扫描任意业务正文中的 failed/error 字样，也不把任意 `ok:false` 当作错误动作。
- 同一当前轨迹中，紧邻的两次调用同名、同参数、同响应时，mask 后一个。JSON 对象键序不影响相等判断；数组顺序和值保持不变。
- 不跨新用户请求、历史轨迹或 phase 比较重复。
- 不删除调用或工具响应；错误反馈、后续正确恢复和正常同批调用保留。
- 消息配对或顺序损坏时仍按结构错误处理；不能用单条 mask 掩盖损坏轨迹。
- 已有 `loss=False` 不会被重新开启。重复/失败原因及调用位置写入审计 metadata。

这只是撤去直接模仿损失，不是负奖励，也不会缩短输入。新规则不对所有长 reasoning 自动截断或关闭监督。

### MS-Swift 必须加载兼容插件

MS-Swift 4.3.1 默认把相邻 `tool_call` 合成一个 assistant 片段，并只继承第一个调用的 loss。混合 True/False 的并行批次不能仅靠 JSONL 中的布尔值保证正确训练。

训练入口已接入统一外部插件，内部先安装 JSON 字面量序列化适配，再安装逐调用 loss 适配。自定义训练命令也必须加上同一入口：

```bash
swift sft ... \
  --template_backend swift \
  --agent_template qwen3_5 \
  --add_non_thinking_prefix false \
  --external_plugins src/train/ms-swift/toolagent_plugin.py \
  --load_from_cache_file false
```

序列化适配将非字符串参数渲染为 JSON 字面量（`null/true/false`），保留显式 null 字段及字符串（包括字符串 `None`），并同步 tokenizer/processor 的保存模板，避免训练和后续推理使用不同拼写。

需要持久化修复外部服务模型的模板时，只指定已有 `.jinja` 文件：

```bash
python -m scripts.ms-swift.patch_chat_template /path/to/chat_template.jinja --write
```

去掉 `--write` 只检查，不修改文件；发现旧表达式时返回非零状态。带连字符的模块名由 `-m` 的 importlib/runpy 路径解析支持，不使用普通 `import` 语法。

如自定义数据使用小数 `loss_scale`，还需显式设置 `--is_binary_loss_scale false`；Swift 默认二值模式不会保留小数权重。本项目导出的布尔 `loss` 不需要更改该选项。

loss 适配只为监督标记不同的 batch 使用 Swift 原生分段 assistant 内容与分段 loss。它逐调用调用原生格式器，并校验合并后的文本与原 batch 完全一致；不会把并行调用改写为串行回合。

Qwen3.5/Qwen3-Coder 与 Hermes 的可拼接调用格式受支持。无法无损分段的模板、混合 mask 的 Jinja 后端，或会改变分段行为的自动 non-thinking prefix 模式会明确报错，不静默扩大 mask。

混合 mask 的批次还会检查 scalar/list 两条路径的工具响应布局是否一致。若参数正文触发 Swift 的 ReAct 分支（例如同时包含 `Action:` 与 `Action Input:`），或包含会触发只处理 scalar 文本的 `</think>` / 旧 `<img>` 标记，则明确报错，而不是让 mask 改变输入 token。这里选择保守拒绝，不自动删除正文、扩大 mask 或改写成串行调用；真实多模态输入不在本适配器的验证范围内。

首次启用或变更 mask 后应重新编码数据，不复用旧 token labels。不要直接修改第三方 site-packages；插件通过训练参数显式加载。

### 验证

普通回归测试不需要模型权重：

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q \
  tests/test_split_training_multi.py tests/test_split_success_counts.py \
  tests/test_sft_call_masking.py tests/test_swift_tool_call_loss.py
```

在安装了 MS-Swift 的环境中，用本地 Qwen3.5 tokenizer/config 元数据运行 CPU 标签检查：

```bash
PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 \
TOOLAGENT_TEST_TOKENIZER=/path/to/local/Qwen3.5-metadata \
python -m pytest -p no:cacheprovider -q tests/test_swift_tool_call_loss_native.py
```

原生测试检查：正常调用仍被监督，所选调用的完整 token 区间为 -100，输入 token 与未 mask 版本一致，工具响应与历史仍不监督，正确 reasoning、恢复和最终 EOS 保留。该测试只做 CPU 编码，不加载模型权重、不进行推理或训练。
