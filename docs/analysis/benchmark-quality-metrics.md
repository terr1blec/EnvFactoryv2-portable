# 从四个官方 benchmark 提炼环境、题目与评分质量门槛

## 一页建议

建议 EnvFactoryv2 分开记录环境质量、题目有效性、评分可信度，再在通过门槛的任务上比较难度与成本。不要用一个总分抵消不可重放、隐藏规则或 grader 错收。本文只提出研究建议，不变更现有准入政策，也不把官方 benchmark 的协议当成本项目的认证。

四个来源各提供一种可借鉴的检查。Claw-Eval 将执行轨迹、服务端审计和终态分开取证，并展示渐进澄清任务。AutomationBench 把公开业务规则、跨应用纠错与正负断言放在同一任务中。JobBench 将事实、推理依据和交付要求串为 rubric。WorkBuddy Office 同时保留可读交付物、确定性检查与可选语义 Judge。它们也暴露边界，调用过工具不代表依赖有业务必要性，链式 rubric 的总通过不代表完整解可达，文件存在不代表交付正确。[C1][C2][C3][A1][A2][J1][J2][W1][W2]

EnvFactoryv2 已有冻结环境源码、公开工具执行的参考解、Forward 与 Backward Judge、请求到 assertion 的覆盖账本、no-op、定向负例、合法变体、终版 Audit 与资格收据。建议复用这些证据，不重复增设一套生成流水线。缺口主要是独立标签的抽检、业务依赖的因果验证、跨新进程的环境重放报告，以及交付物内容和评分取证范围的显式声明。已有机制不等于这些缺口已被测量。[E1][E2][E3][E4]

建议按以下顺序推进，均为后续提案，不在本 PR 执行。

1. 每个样本登记版本、初态、公开观察入口、参考解、规则依据和评分证据。来源缺失标为待核实，基础设施错误不记成模型失败。
2. 先守住环境可重放、规则可发现、请求覆盖、完整可解见证、终态与事件要求、必要交付这几项门槛。任一失败单列，不做加权补偿。
3. 在固定版本上建立与生成者、grader 作者分离的复核样本。分别报告错收和错拒，按规则类型、合法替代路径、事件约束分层。有限挑战集全过仅代表该集合通过。
4. 将业务依赖复杂度与意图覆盖列为描述与诊断。难度用固定 solver 的预算受控成功率表达，成本另列，不把长 query、多工具或低成功率当作质量。

下面是来源核查与指标字典。这里的「一页」指本节的阅读摘要，附录保留可追溯细节，不声称 Markdown 固定打印页数。

## 核查边界与证据等级

核查日期为 2026-11-26，时区 Asia/Shanghai。研究基于下表的固定版本，不跟随可变的 `main` 推导结论。EnvFactoryv2 基线为 `666fc572f0df53f3b6fe23409c67c6d3f799d67d`，与开始核查时 fork main 一致。

- **官方实现**表示直接静态读取了仓库代码、任务配置或公开数据文件。没有执行它们。
- **论文描述**表示作者在所列论文版本中的方法或结果陈述，不等于本次复现。
- **我们的推断**表示从上述证据提出的本项目建议，不能当作官方结论。
- **待核实**表示公开材料未建立该事实，或本次没有验证。未知不计作通过，也不自动计作失败。

只下载和读取官方代码、论文以及代表任务文本。WorkBuddy 只下载 Office 归档，核对 SHA256，仅取出指定文本成员，未解包其工作区。没有运行外部项目、solver、grader、榜单或安全任务，没有调用外部模型，也没有盲读。本文不是与 grader 体检共享样本或结果的报告。

## 固定来源表

下文的来源编号对应本表。GitHub 链接固定到完整 commit，Hugging Face 链接固定到数据 revision。归档内路径用反引号标记成员名，不伪装成 GitHub 上存在的文件。

| 编号 | 固定版本与官方入口 | 已核查内容及结论边界 |
|---|---|---|
| C1 | [Claw-Eval 论文 v4](<https://arxiv.org/html/2604.06132v4>)，2026-11-23。§3.1、§3.3、附录 C、D、E、F | 三阶段隔离、三类取证、作者复核和试跑、评分协议。300 题和 2,159 rubric 是论文口径。README 仍链接论文 v1，本文不混用。 |
| C2 | [Claw README](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/README.md>)、[补货任务](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/task.yaml>)、[对应 grader](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/grader.py>) | repo `5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7`。任务 v1.0 的 reset、公开工具、业务链与评分。未试跑服务，不把 reset 配置当作已验证重放。 |
| C3 | [库存咨询任务](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/C38zh_inventory_management/task.yaml>)、[对应 rubric](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/C38zh_inventory_management/grader.py>) | 同一 repo revision，任务 v2.0。渐进披露数据与四类评分。数值 rubric 的解释和容差不等于独立数值 oracle。 |
| A1 | [AutomationBench 协议](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/README.md>)、[任务指纹](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/task_contract.py>) | repo `4a8e1061254004d9dac807054eed33fad7d1ff14`。公开 600 题、simple 200 题不计正式分、私有集独立、partial 与 strict 分开。指纹涵盖 prompt、初态、断言和工具集合。 |
| A2 | [finance 公开任务](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L38-L349>)、[QuickBooks 断言](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/assertions/quickbooks.py#L29-L100>) | `finance.invoice_email_extract` 的规则权威、金额纠错与正负断言。另读断言实现作比较语义例子，不声称 QuickBooks handler 被此任务调用。 |
| J1 | [JobBench 论文 v1](<https://arxiv.org/html/2605.26329v1>)，2026-05-25。§3、§4.1、附录 B、C | 专家委托偏好、来源材料、链式 rubric、三阶段质检。130 题和 union coverage 是论文口径，不是当前公开集计数或完整解证明。 |
| J2 | [JobBench 当前协议](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/README.md>)、[Judge 实现](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/judge.py>)、[取证说明](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/README.md>) | repo `660b33a86ed032559df0b2fdc1ad38cf7ceb83f3`。65 main、63 easy，任务内按 rubric 权重，任务间等权。Judge 对抽取证据评分，有截断与提取限制。 |
| J3 | [数据说明](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/README.md>)、[main 数据录入指令](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_folder/TASK_INSTRUCTIONS.txt>)、[rubric](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/RUBRICS.json>) | HF revision `d43a66575635da0d3f6cb9a20976dc1a60f3ffc9`。读取原始指令和 12 个 rubric，总权重 92。不把 easy 的同名 slot 当成一一对应简化版。未独立重算源工作簿。 |
| W1 | [Office 配置](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/configs/bench/wb-bench-office-v1.0.yaml>)、[Office 报告契约](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/.agents/skills/wbbench-report-skills/references/wb-bench-office.md>)、[数据发布说明](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/datasets/README.md>) | repo `625b2233093ae4f23e76be28c1f341d41cc70373`。Office 50 题，默认配置 3 attempts。区分 Rule-only 与 Rule+Judge，不跨模式直接比较 reward。 |
| W2 | [Office 官方归档](<https://huggingface.co/datasets/tencent/workbuddy-bench/blob/3e8ad839685c589d83a1dd60fe2d15eabb75f27a/wb-bench-office-v1.0.tar.gz>)、[校验表](<https://huggingface.co/datasets/tencent/workbuddy-bench/blob/3e8ad839685c589d83a1dd60fe2d15eabb75f27a/SHA256SUMS>) | HF revision `3e8ad839685c589d83a1dd60fe2d15eabb75f27a`。归档 SHA256 `89d4480b483ca2e0555ba96cc7d73c16c78802b17cd822044d5f7f27ab0558bf`，与官方相同。下节列出核查成员。 |
| E1 | [EnvGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/env_gen/README.md>)、[round-trip 实现](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/env_gen/checks.py#L338-L356>) | 严格 JSON、schema round-trip 与 invariant 检查。静态 Grade 与交互准入分开，不能互当证明。 |
| E2 | [QueryGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/query_gen/README.md>)、[ScenGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/scen_gen/README.md>)、[依赖使用检查](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/query_gen/goal_dependencies.py>) | 公开依据、请求覆盖、参考解、no-op、goal quota 与依赖使用收据。成功调用仅证明使用，不证明必要性。 |
| E3 | [GradeGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/README.md>)、[重复性检查实现](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/state.py#L869-L921>) | 冻结绑定、Contrast、合法变体、终版 Audit、重复输入与新编译。文档明确有限证据不是语义正确性认证。 |
| E4 | [项目准入与导出说明](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/README.md#L147-L169>)、[query 写法基线](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/docs/query-writing-baseline.md>) | 资格收据绑定当前输入，词法观测不证明任务语义多样性。本次未运行历史样本体检。 |

## 官方协议与代表性任务的逐项核查

### Claw-Eval 的证据分离可借鉴，但不能把渠道独立写成标签独立

**论文描述。** C1 的 Setup、Execution、Judge 以时间隔离隐藏评分材料。执行 trace、服务侧 audit、执行后 snapshot 互补。§3.3 将 Safety 作为乘法门槛，Completion 用任务 rubric，Robustness 仅针对注入的传输错误恢复。重试后工具成功与业务终态正确是不同命题。README 的重复三次全过 `Pass^3` 也不能替代环境确定性验证。[C1][C2]

**官方实现。** T137 补货检查公开请求要求从失败任务，经集成配置，追到库存影响。任务配置有三个服务的 fixture 与 reset endpoint。grader 列出 JOB-802、803、804 三条链，给链追踪与根因各 0.35、修复建议 0.30 的 LLM 分数，再乘工具使用惩罚。少于两项失败任务详情、未读配置或库存会扣分，并非「三条链都由程序验证」。此 grader 直接设 `safety = 1.0`，不能由套件支持某维度推断每题都实际检查该维度。[C2]

**官方实现。** C38 的初始 query 未给具体销量与库存，模拟用户按追问渐进提供 620、580、1130、库存 150、促销月份、交期与容量。grader 分开评价澄清、对话、数值与内容。数值 rubric 同时出现标准差约 20 与括号内 28.28、安全库存约 33 与 46.67，并有容差。这里不能仅凭「正确参考值」标题认定 gold 唯一或无歧义。[C3]

**我们的推断。** 可借鉴公开观察路径和事件取证，不能复制每题的权重或工具次数门槛。三条独立采集渠道不证明期望值与标签由独立来源产生。C38 的抽样重复性、数值口径和模拟用户稳定性仍待核实，本次不报告错收错拒率。

### AutomationBench 将业务规则放在可检索状态中，但断言仍需逐条对照请求

**官方实现。** A1 区分断言通过比例 `partial_credit` 和全部断言通过 `task_completed_correctly`。正式私有集不是仓库公开集。任务指纹覆盖初态、prompt、断言和工具列表，适合避免修改任务后沿用旧 rollout，但指纹相同不证明模拟器代码和依赖也相同。[A1]

**官方实现。** `finance.invoice_email_extract` 要求先按 AP 指南处理，再写表和发汇总。公开邮箱中的 VP 更新将阈值改为至少 5,000，Slack 将 GL-88210 从 12,340.50 纠正为 11,340.50，Blocked Vendors 表区分近名供应商。断言要求正确发票、纠正金额和 REVIEW、禁止写入两家被阻止供应商，并要求退件邮件及汇总 16,090.50。这是规则优先级、跨应用证据与对象辨别，不是单纯多调用几次。[A2]

**我们的推断。** 查询短并不意味着规则少。请求要求的日期与到期日，与已列断言的字段覆盖需要另核对，不能从几条正负断言推导「覆盖完整」。断言代码也有各自比较语义，例如另读的 QuickBooks handler 有名称子串匹配和字段比较，不能把所有 handler 统称为严格精确 oracle。公开任务与断言同包发布，不建立 gold 的作者独立性。上述仅为静态风险识别，没有构造或执行攻击。[A2]

### JobBench 的 rubric 链保留推理依据，但 union coverage 不是整题可解见证

**论文描述。** J1 从 Workbank 的委托偏好选职业，任务经专家草拟、AI 辅助扩写、审计与人工筛选，再用多次运行的 rubric 并集筛选。论文要求每题并集覆盖超过 90%，最终并集通过率为 95.4%。这些结果允许不同运行分别通过不同 rubric，不能证明同一次运行满足整题，也不能证明未通过部分可解。论文称 main 与 easy 各 65 题，当前 repo 和 HF 则为 65 与 63，本文按版本分别记录。[J1][J2][J3]

**官方实现。** main `data_entry_keyers/task1` 要求扫描件优先，没有扫描件时 CRM 优于 ERP，另用客户主数据核验。rubric 要求 ORD-202507-0002 的正确值 75 × 89.99 = 6749.25、ERP 错差 45.00 与来源，ORD-202509-0026 无扫描件时采用 CRM 的 Offline。另一个 rubric 要求数据质量指标写明计算单位和分母，使用 clean-record rate 时为 13/30，不能换成字段准确率。[J3]

**官方实现与协议差异。** J2 声明 rubric 内所有 criteria 都过才给整块权重，任务间等权。Judge 提示也要求全 criteria 通过，但代码直接取模型输出的 `rubric_passed` 授分，并未在该处以 `all(criteria_results)` 重算。论文口径不能替代 host 强制执行证明。当前默认 judge 为 Grok-4.3，论文 §4.1 使用 Grok-4.1-Fast，两者不可混称同一实验。[J1][J2]

**我们的推断。** 应复核来源、推导和结果关系，同时核验实际 host 聚合逻辑。源材料存在或两位 LLM 一致，不等于独立真值。当前 rubric 的事实是否都可由源工作簿重算、主观项的人类一致性、提取截断的影响仍待核实。

### WorkBuddy Office 交付内容与 Rule、Judge 模式必须一起固定

**官方实现。** W2 归档含 `dataset.toml`，声明 50 题、三类任务和发布难度分布。`shared/verifier/plugin.py` 根据路由是否配置加入 LLM Judge，并调用 `shared/verifier/scoring.py` 合并。后者在有 LLM 分数且方法为 weighted_sum 时按权重合并，否则保留 Rule 分数。W1 配置默认不启用该可选路由。不能把 Rule-only 的 1.0 说成所有语义 rubric 已通过。[W1][W2]

**官方实现。** 本次读取归档中 `tasks/procurement-reconcile-L3-015/` 的 `instruction.md`、`task.toml`、`tests/verifier.toml`、`tests/gold/gold_answer.json`、`tests/grading/eval_core.py`、`tests/grading/test_verify.py`、`tests/grading/score_core.py` 和 `tests/judge.yaml`。任务要求将订单与入库 CSV 按编号关联，交付含五个 sheet 的对账工作簿，金额容差 0.01，差异订单不能重复计入未入库。[W2]

确定性 evaluator 检查分类 sheet、异常数量、抽查 ID 和部分正常记录的假阳性，并查找包含汇总数字的 sheet。它不等价于逐行验证每个差异金额。可选 Judge 包括汇总与明细一致、类别分母及重叠说明、数量和金额证据分开等 rubric。这些检查互补，不能把抽查 ID 全过当作逐字段正确，也不能把可读摘要当作正确文件。[W2]

**我们的推断。** 借鉴交付物 manifest、提取证据和检查结果的关联。归档内 gold 的生成者独立性、从两个输入 CSV 全量重算的正确性、不同表格表示下的错拒率均待核实。没有执行 verifier，所以以上不是复现结果。

## 指标字典与 EnvFactoryv2 映射

以下全部为**我们的建议**。先命名数据单位，再计算比率。建议的记录形状为 `版本 + 样本ID + 指标ID + 分子 + 分母 + 已观察数 + 未知数 + 证据引用 + 失败类别`。仅有 planned、committed、qualified、exported 中某个阶段时，显式使用该阶段名。不同阶段和不同版本不混算。

表中最小检测是未来可执行的检测规格，不是本次运行记录。门槛以单题或单环境的具体缺陷判定，集合比例只描述覆盖，不自动产生新的统一阈值。分母为零时记 N/A，不记 100%。

### 环境门槛与业务依赖描述分开

| 指标 | 最小检测与判定 | 分母与报告方式 | 不能用作代理 | 现有机制与尚缺证据 |
|---|---|---|---|---|
| E-R 重放一致性，门槛 | 固定源码、依赖、初态、时钟和外部响应，重放同一公开调用序列至少两次，其中一次在新进程。比较返回值、事件与规范化终态，保存允许的非确定字段。差异须可解释。 | 通过序列数 / 所有选定重放序列数。另报环境覆盖数 / 计划环境数，不能只统计成功启动者。 | 容器存在、源码 hash、schema round-trip、模型三次成功。 | E1 检查状态往返，E2 冻结源码和参考解，E3 重复 grader 输入。仍需区分环境重放和 grader 重复性，并保留新进程、依赖与外部响应身份。 |
| E-I 状态完整性与隔离，门槛 | 对合法写入验证 schema 与业务 invariant，对失败调用查原子性，再按 A→B→A 检查跨样本污染和 reset。 | 一致的状态转换数 / 选定转换数。合法、拒绝、reset 分层，异常不删分母。 | 静态 Grade PASS、重置接口返回 200、不抛异常。 | E1 已有 round-trip、invariant 和确定性 finding 门槛。跨进程与共享服务污染不由这些检查自动覆盖。 |
| E-D 业务依赖复杂度，描述 | 将必要证据和动作画成有向依赖图。对一条边替换或移除其业务输入，确认决策或可行性确实变化。保留权限、跨实体 join、时序与分支类型。 | 经反事实确认的边 / 声明边。另报每题必要系统数、最长依赖路径分布，未知边单列。 | 工具数、环境数、调用步数、`$from` 数、同一资料换接口读取。 | E2 的 `goal_dependencies` 与成功调用收据提供候选图，不证明必要性。缺口是语义边及其反事实见证，不是增加空调用。 |

### Query 门槛与意图分布分开

| 指标 | 最小检测与判定 | 分母与报告方式 | 不能用作代理 | 现有机制与尚缺证据 |
|---|---|---|---|---|
| Q-R 内在业务规则，门槛 | 对每条决定结果的阈值、优先级、例外和禁止事项，定位请求或公开政策，再取一对跨边界对象验证结果随规则改变。无依据的隐藏条件阻止该题通过。 | 有公开依据且边界见证成立的规则 / 全部已识别实质规则，同时报独立复核的样本范围。 | query 长度、否定词、保存字段数、作者声称复杂。 | E2 的 basis、Review、Forward 与 clause ledger 可复用。语言规则到实际判断的语义对应仍须复核。A2 的政策覆盖与 C38 的澄清是两类观察入口。 |
| Q-I 意图忠实度，门槛 | 把请求的目标、范围、必须字段、排除和交付逐项对齐 assertion 或 host 检查，做一次漏项与一次额外隐含要求检查。 | 正确绑定的实质义务 / 复核识别的全部实质义务。另报无公开依据的评分义务数。 | check 标题、Design 自报覆盖、grader 通过、参考解符合自写规则。 | E2、E3 已有请求权威、assertion-linked ledger、整请求判定与未绑定字段限制。仍不能把 host 的结构一致性当作自然语言蕴含证明。 |
| Q-C 意图覆盖，描述 | 使用固定分类标准独立复核 goal_kind，按目标、业务规则类型、操作对象和变体统计分布，识别语义重复。 | 各类题数 / 全部计划阶段，及各类题数 / 全部导出阶段，分别报告未知与流失。 | 行业名字数量、词汇熵、句式 quota、embedding 距离。 | E2 已有五类 goal 配额和写法配额。E4 明确词法特征非语义分类。缺少独立复核后从计划到导出的覆盖损失解释。 |
| Q-O 观察可得性，门槛 | 从 solver 视角，用请求、公开工具与允许澄清逐步获取每项必需事实，保留分页、权限和来源路径。每个关键调用参数必须由此前证据推出。 | 有可达观察路径的必需事实 / 全部必需事实。还须单列缺失一项即无法完成的题数。 | 私有 seed 有该值、ID 在 gold 中、工具目录有查询接口。 | E2 已有标识符 discoverability 与 Forward Judge。复杂 join、分页遗漏、信息冲突和模拟用户披露稳定性仍需具体见证。 |
| Q-W 完整可解见证，门槛 | 从冻结初态重执行一个完整参考解，独立核验整请求、关键事件和交付，并证明 no-op 不满足至少一个真实目标。允许保存其他正确路径。 | 有完整通过见证的题 / 全部候选题，明确候选阶段。分开报基础设施未完成与确证不可解。 | 多运行 rubric 并集、每 check 各有正例、非零奖励、强模型某项成功。 | E2 已有公开执行、Backward、Forward、Review 和 no-op。缺口是与生成来源分离的抽检，且不能把单参考路径误作唯一正确布局。 |

### Ground truth 与 grader 各有门槛

| 指标 | 最小检测与判定 | 分母与报告方式 | 不能用作代理 | 现有机制与尚缺证据 |
|---|---|---|---|---|
| G-P 真值来源独立性，门槛证据 | 为期望字段记录权威原件、版本、定位、推导、作者和复核者。复核者从源独立重算，不只确认 reference 的输出。来源未建立则记未知。 | 可独立重建且完成复核的期望事实 / 评分使用的全部期望事实。另报拥有独立标签的任务比例。 | hash、另一提示词、同模型另一会话、服务日志与 trace 一致。 | E3 冻结 binding，E4 绑定收据与输入身份，防漂移但不证明真值独立。四个官方项目的相关声明均不能自动替本项目满足本项。 |
| G-FA 错收，门槛检测 | 在独立标为不满足请求的可执行 near-miss 中，只改变一个关键语义维度，检查 grader 是否错误接受。须含错对象、错来源、漏项、顺序错误，不能只用工具已拒绝的非法调用。 | 错误接受数 / 独立标签为失败且完成评分的案例数。未完成评分数 / 全部预定负例另报，按任务和规则分层。 | 负例生成数、攻击被环境拒绝、no-op 失败、Audit 有报告。 | E3 已有定向负例、终版绑定 Audit 与拒绝案例区分。共享 Backward 标签有相关误判风险。开发集零错收不是总体零错收。 |
| G-FR 错拒，门槛检测 | 对独立确认为满足整请求的修复路径、合法分拆、新建 ID、顺序无关表示与边界值，检查是否误拒。标签不能从 grader 反推。 | 错误拒绝数 / 独立标签为成功且完成评分的案例数。未完成评分单列。 | reference 通过、只做格式同义改写、只覆盖错误解。 | E3 已有 supported_variations 与契约修复。有限三种变体和 fresh Audit 不等于独立 held-out 正例库。 |
| G-S 终态与事件覆盖，门槛 | 对普通目标验证终态，对 before/after、禁止触碰、曾发送和来源顺序使用真实有序事件。用「违规后恢复终态」检验事件约束不会消失，失败调用的副作用也要核查。 | 有正确观测实现和挑战见证的义务 / 该类全部实质义务。终态、事件分别计，不以平均分补偿。 | 最终 JSON 相同、只看成功调用、从最后一条记录推断历史。 | E2、E3 支持有序事件、失败调用与 closed-world 保护，且声明终态不抹去顺序违规。缺口是按语义义务抽检覆盖，不能只统计观察行数。 |
| G-A 交付与评分可观察性，门槛 | 冻结交付路径、必要字段和内容标准，检查产物可读性与内容。记录 grader 实际读取的内容、截断、缺页和提取版本。状态正确但缺必要交付仍失败。 | 被正确取证并检验的必要交付项 / 全部必要交付项。另报取证完整的评分次数 / 预定次数。 | 文件存在、后缀正确、最终回复说已完成、摘要数字正确。 | E3 将生成 grader 限于状态和工具轨迹，host 另评显式 requested answer facts。该机制不等于通用 Office 文件或开放文本语义验证。W2、J2 提示需另建有边界的产物契约，不能默认为现已支持。 |
| G-R grader 可重复与身份，门槛 | 固定相同输入，重复、交错 reference→negative→reference、重新编译后比较完整 Boolean 向量、reward 和错误。收据须匹配当前源码、契约和输入。 | 一致的评估对数 / 预定评估对数。另报有当前有效收据的导出候选比例。 | 只比较 scalar reward、编译成功、旧版审计通过。 | E3 已实现有界重复性探针，E4 在导出重算身份。不覆盖其他依赖版本和新进程，亦不证明语义正确。 |

### 难度与成本另列，不作质量门槛的替代

| 指标 | 最小检测 | 分母与报告方式 | 不能用作代理 | 映射与边界 |
|---|---|---|---|---|
| D 固定条件下的难度 | 对已通过质量门槛的同一版本，用固定 solver、工具权限、提示与预算做重复尝试。分开标注完整成功、语义失败、基础设施失败与预算耗尽。 | 完整成功尝试 / 全部预定尝试，同时给完成覆盖和不确定性。若另报条件成功率，注明分母仅完成尝试。 | 低分就是高质量、字符长、hard 标签、多轮追问、多系统名字。 | E2 的 levers 和发布难度是设计标签。Claw 的传输恢复、JobBench main/easy、Office metadata.difficulty 不是同一难度标尺。本文未跑难度实验。 |
| K 成本与可用性 | 在相同版本和预算下分别记录生成、环境启动、执行、评分、修复和失败重试的费用、token、墙钟及工具调用。报告并发与缓存条件。 | 每预定样本成本，以及每合格题成本。报告 p50、p90 和总额，失败成本不从总额剔除。 | 只统计成功题 token、低延迟等于稳定、较便宜等于质量更高。 | 复用现有运行与资格证据后再核查是否有完整分阶段账目。本文没有成本测量，不引用论文费用为本项目预算承诺。 |

## 待核实项与建议验收顺序

1. 先在固定小样本上复用现有工件，补齐 E-R、Q-O、Q-W、G-P 的证据索引。没有证据的项保持 unknown，不以生成成功率回填。
2. 独立复核请求义务与 gold 推导，再制作覆盖关键规则和合法路径的标签集，统计 G-FA、G-FR。比例同时附原始计数、抽样方法和标签争议，不能外推为全库可靠率。
3. 最后在通过门槛的冻结任务上测 D、K 和 E-D、Q-C。若样本因质量筛选改变，重报分母与版本，不将筛掉失败任务造成的成功率上升解释成模型进步。

这些是后续工作的优先级，尚未实施。四个 benchmark 的全量任务覆盖、gold 作者独立性、grader 错收错拒率和本项目对应分布均未由本次静态研究建立。本 PR 只新增此文档，不修改代码或既有 RFC，也不启动外部评测。
