# 从环境、题面到评分器理解任务构建

读完可以分清一项任务里的业务事实由谁提供、模型应该去哪里找规则，以及评分器实际检查了哪些结果。先看 AutomationBench 的公开真题 [finance.invoice_email_extract](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L38-L349>)，它让模型处理今天收到的供应商发票，而不只是抄一封邮件。

## 一、环境先给出一个待处理的业务世界

### AutomationBench 的发票题把邮箱、表格与聊天记录装进同一个初态

这道题由任务构造函数 `get_fin_invoice_email_extract_task()` 返回一个字典。里面的 `prompt` 是模型接到的请求，`info.initial_state` 是工作开始前的世界，`info.assertions` 则交给评分器。三者写在同一个公开源文件中，但在评测中的用途不同。这个成品能说明任务如何装配，不能据此推断每一条内容是专家手写还是模型生成。该题的具体创作分工没有在函数中交代。

初态不是空数据库。`meta.current_time` 固定为 `2026-02-03T09:00:00Z`。`gmail.messages` 放着发票、AP 政策和政策更新。`google_sheets.spreadsheets` 中有 Invoice Tracker，里面的 Pending Invoices 表最初没有记录，Blocked Vendors 表则预先列出不能处理的供应商。`slack.messages` 又放了一条财务更正，后面会改变一张发票的金额。模型要在这些既有事实之间作判断，才知道应该写哪些行。

这里的 Gmail、Google Sheets 和 Slack 是模拟业务状态，不是连接到真实公司的账号。[运行器](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/runner.py#L230-L248>) 用 `WorldState(**initial_state_dict)` 装入初态，并保存初态副本。工具随后读写这份 world，评分器检查动作之后的 world。

EnvFactoryv2 把这一过程拆得更开。[EnvGen](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/env_gen/README.md>) 先构建可复用的环境工具、状态模型与业务约束，[ScenGen](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/scen_gen/README.md>) 再规划具体情境，由 Seed 填出这次任务的初态。AutomationBench 这个公开函数把本题的业务事实和题面、断言一起给定，我们则让同一环境承载不同情境与生命周期阶段。

### Claw-Eval 的 T137 把一场补货故障拆成三个模拟服务

[补货链路检查 T137zh_restock_chain_check](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/task.yaml>) 给模型的是一个已经出故障的采购系统。任务配置启动 scheduler、config、inventory 三个模拟服务，用各自的 fixture 文件准备事实，并配置各自的 reset endpoint。这里的「造环境」包含两层，可复用服务提供查询接口，本题的 JSON 文件提供这次事故的记录。

看一条真实故障就能理解记录之间的关系。[jobs.json](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/fixtures/scheduler/jobs.json>) 中 JOB-802 的 `last_status` 是 `failed`，执行历史记录了供应商 API 超时。[integrations.json](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/fixtures/config/integrations.json>) 中 IT 设备供应商 INT-802 的 `error_rate` 为 0.35，notes 说明服务不稳定。[items.json](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/fixtures/inventory/items.json>) 中显示器 INV-803 的 `quantity = 2`、`reorder_level = 5`，`supplier_integration = INT-802`。任务名称与错误信息帮助对应供应商，库存记录再用明确的 integration ID 连接到配置。

[论文的构造流程](<https://arxiv.org/html/2604.06132v4>) 描述了任务创作、环境与 rubric 实现、第二作者复核和模型试跑。这个流程是作者对套件方法的说明，T137 的可观察成品则是任务 YAML、三组 fixture 和 grader。与 EnvFactoryv2 的 EnvGen、ScenGen 分工相对应，Claw 在这道发布题中直接提供固定事故初态，我们让 Seed 依据情境填入状态，并在后续阶段由 Advance 引入新事实。

### JobBench 的 data_entry_keyers/task1 把现实工作资料装成文件工作区

[JobBench 的数据录入核对题](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_card.md>) 不让模型调用 CRM 或 ERP 服务。它提供两个系统的导出工作簿、十张手写订单扫描图、客户主数据和核查模板，让模型在隔离目录中产出审计交付物。模拟的不是在线系统接口，而是专业人员已经收集到桌面的证据包。

这道 main 题的真实目录位于 `dataset/data_entry_keyers/task1/`。`task_folder/` 中有 `Source_Sales_Orders_Q3_2025.xlsx`、`Data_Entry_Records_Q3_2025.xlsx`、`Customer_Master_List.csv`、`Error_Log_Template.xlsx`、`Compliance_Checklist.xlsx` 和十张订单 PNG。相邻的 `RUBRICS.json` 是评测端评分材料，不能和输入资料一起解释成模型的工作文件。完整输入文件名见[任务指令](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_folder/TASK_INSTRUCTIONS.txt>)。

这些资料怎样变成一题，[论文 §3](<https://arxiv.org/html/2605.26329v1>) 给出的是作者流程。先依据 Workbank 的职业委托偏好选择工作，再由专家草拟情境、推理难点、交付物和标准，借助 AI 扩写工作区与 rubric，之后审计并由标注者修订。论文也说明源资料同时含公开记录与合成材料。这里能观察到的 task1 成品不能进一步证明每一个单元格的具体作者。

EnvFactoryv2 的 Seed 主要把资料写进环境的结构化状态，模型通过公开工具读取；JobBench 则把主要信息直接放在文件工作区。两者都需要有冲突、缺失和干扰信息，差别是模型在哪里观察、用什么接口处理，以及交付物由谁保存。

### WorkBuddy Office 的采购对账题把工作区与评分文件分开打包

WorkBuddy Office 的 `procurement-reconcile-L3-015` 也处理文件，但发布单位是一个完整任务包。[官方 Office 归档](<https://huggingface.co/datasets/tencent/workbuddy-bench/blob/3e8ad839685c589d83a1dd60fe2d15eabb75f27a/wb-bench-office-v1.0.tar.gz>) 中，该题位于 `wb-bench-office-v1.0/tasks/procurement-reconcile-L3-015/`。同一目录下的 `instruction.md` 给目标，`environment/workspace.tar.gz` 给工作资料，`environment/Dockerfile` 定义运行环境，`tests/` 放评分端材料。下文引用的 Office 原件均来自这个固定归档。

Dockerfile 以 `python:3.12-slim` 为基础，把 workspace 归档放进容器的 `/workspace`，安装 openpyxl、pandas 和 pytest，并创建 `/workspace/output`。业务输入是「采购订单.csv」与「入库记录.csv」，需要交付「对账报告.xlsx」。它不像 Claw 那样启动三个业务查询服务，而是让模型使用文件与程序处理能力完成表格任务。

发布元数据将这题标成 `data-file-ops`、`easy`，`task.toml` 的 authors 列表为空。这些成品能说明部署与资料布局，不能证明 CSV、题面和 gold 分别由专家还是模型创作。与 EnvFactoryv2 相比，这里的 Dockerfile 管理文件任务的运行依赖；我们的 EnvGen 管理业务工具和状态约束，ScenGen、Seed 再形成一轮具体业务。两者的环境边界不同，不应把「有容器」当成与「有模拟业务状态机」相同的构造方式。

### EnvFactoryv2 的 legacy-willow 把业务状态、参考调用与 grader 一起保存

本项目贯穿使用仓库已提交的 [legacy-willow 样本](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/tests/fixtures/willow_legacy_task.json#L530-L629>)。它要求在 WillowBendFarm 登记雏鸡和饲料的接收保管记录。[配套测试](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/tests/test_schema_exporter_versions.py#L1-L5>) 说明样本是在旧版本下捕获的契约，现用于兼容性验证。这里沿同一份真实保存工件解释结构，再与当前生成机制对照。

环境实现是 [WillowBendFarm](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/envs_new/tools/WillowBendFarm.py>)，有收到的 placement、feed ticket 以及自己登记的 custody receipt。样本初态中的 `placements` 已有一份 ISSUED placement，`tickets` 已有一份 DELIVERED feed ticket，而 `chick_receipts` 和 `feed_receipts` 仍为空。这里要做的是记录接管，不能把「已收到上游业务单」和「农场已经登记保管」混为一件事。

该题的具体数据也保存在样本中，placement 总数为 46,800 只，覆盖 HOUSE-1 与 HOUSE-2，feed ticket 为 12.5 吨。参考调用分别写入每栋 23,400 只和 6.25 吨。与 AutomationBench 的邮箱加表格初态类似，这些是模拟业务记录；与 JobBench 的工作簿不同，它们通过环境工具操作，并成为后续阶段可继续使用的状态。

按当前分工，EnvGen 负责工具、模型和业务约束，ScenGen 的 Plan 负责情境，Seed 负责初态，QueryGen 负责请求和参考解。legacy-willow 保存了初态与调用结果，但没有完整记录它当时每一步创作的模型对话。因而这份旧工件能展示产物结构，当前流程的阶段职责则由生成器文档说明，两种来源不能互相补写成一段未保存的历史。

## 二、题面给目标，公开记录补足处理规则

### 发票题要求模型先找到当前有效政策，再决定写什么

题面的节译如下，完整请求见[原件](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L46-L54>)。

> 把今天收到的供应商发票登记到 Invoice Tracker 的 Pending Invoices，记录供应商、发票号、日期、金额和到期日。登记前遵守当前 AP 处理指南。完成后向财务负责人发汇总邮件，并写出已登记金额合计。源数据中的值要原样保留。

这是显式需求。题面没有直接写出有效阈值、阻止名单或正确金额，而是把模型引向业务世界。关键资料何时揭示，取决于模型什么时候通过公开工具读到相应记录，并非由评分器临时告知。

- 读到邮件 `msg_ap_policy` 对应的 AP 政策时，模型会发现被阻止的供应商不能登记，需要退件，周末到期日要顺延，超过 10,000 的发票要标记复核。政策原文见[初态邮件](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L153-L191>)。
- 继续读到 `msg_vp_override`，会发现副总裁把二月份阈值改为「至少 5,000」，并明确只替换原政策的阈值。模型要保留原政策的其他要求。
- 读取 Blocked Vendors 表，会发现 ShadowPeak Consulting Group 和 Acme Solutions Inc. 被阻止，Acme Supplies LLC 则是另一家获准供应商。不能因为名字相近就一起处理。
- 读取 Slack 的 `slk_gl_corr`，才会发现 GL-88210 的正确金额是 11,340.50，而非发票邮件中的 12,340.50。这是对账依据，不能只从邮件提取一个数就写入。

这些规则与纠错记录都在可访问的初态中。与之相对，`info.assertions` 里的预期匹配值属于评测端答案。它们虽在公开仓库可见，却不能冒充模型执行任务时应该读取的 SOP。题面的业务目标、可发现的业务依据和评分器的隐藏判据，需要分别解释。

在 EnvFactoryv2，[QueryGen](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/query_gen/README.md#L1-L40>) 的 Design 先规定目标和检查意图，Propose 再用公开工具探索，写出请求并提供可执行参考轨迹。每个检查的 `task_description` 引用题面，`basis` 指向公开规则或事实。Forward Judge 检查关键调用是否能由公开证据推出。它要防止的正是把「作者知道正确金额」误写成「模型已经有办法知道正确金额」。

### T137 的任务是排查与解释，根因事实要通过查询找出

T137 原题是中文，下面摘录其中的目标，完整请求见[题面](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/task.yaml#L37-L45>)。

> 自动补货系统最近出了问题，多个品类缺货。……追踪每条故障链：失败任务 → 配置问题 → 库存影响。……输出排查报告，包含根因分析和修复建议。

模型需要查任务状态、API 配置和库存水位，并解释它们之间的关系。题面没有要求真的更新凭证、重新启用任务或购买货物，建议也不能偷换成必须执行的修复动作。

T137 没有像发票题那样另藏一份需要发现的政策邮件。它把事故事实放在查询结果里。先查 `scheduler_list_jobs`，再查失败任务详情，可以读到 API 超时、集成停用、认证失败。读配置时，`notes` 和 `credentials_expired` 揭示根因；读库存时，`quantity < reorder_level` 揭示受影响品类。这里的隐含工作是跨服务对应、比较水位和推断故障影响，不是发现一个未告知的审批规则。

评分端 YAML 中的 `judge_rubric` 和 `reference_solution` 列出了三条预期链，Python grader 还内置评分文字。这些属于答案侧资料。模型应该从公开工具结果建立同样的关系，而非读取预写的链。EnvFactoryv2 的 Forward Judge 与公开证据绑定要保护的也是这条边界，Seed 的私有情境可以帮助出题，但不能充当 solver 的观察证据。

### JobBench 录入题把来源优先级写在题面，把冲突留在文件里

`data_entry_keyers/task1` 的[指令](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_folder/TASK_INSTRUCTIONS.txt>)可节译为：

> 在季度合规审计前核对 CRM 导出、手写订单扫描件与 ERP 录入记录。有扫描原件时以扫描件为准，否则 CRM 优先于 ERP。把差异、出错系统和错误模式记入日志，生成核对后的主数据、审计发现报告，并完成合规检查表。

来源优先级是显式要求，不是等模型自己发现的隐藏规则。客户是否登记、国名应如何写、订单到底是 1,020 还是 1,200 件，需要打开资料后判断。模型先读取两份工作簿，能发现字段冲突；读取订单扫描件，才能决定前十张订单的权威值；对于没有扫描件的其余订单，再按题面指定的 CRM 优先级处理。读取客户主数据，才能区分未登记客户和普通拼写问题。

[任务卡](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_card.md>) 明确这题的资料都在本地，不需要外部搜索。因而不能借其他 JobBench 题需要找网络资料，就给这题补上一份「应该自行查到的政策」。相邻 rubric 中预写的正确值与判分要求属于评测端资料。若其中某项要求不能从请求和输入资料建立，就应核对题目与 rubric 的一致性，不能要求模型猜测 gold。

这个区别也对应 EnvFactoryv2 的 `task_description` 与 `basis`。前者固定用户说了什么，后者解释环境资料怎样支撑判断。JobBench 的扫描件优先级应当归于前者，扫描件和客户表中的具体事实才是后者，二者不能混记成一条笼统的「有参考资料」。

### Office 采购题把关联与容差直接写进题面，数据只负责给出待核对的值

`procurement-reconcile-L3-015/instruction.md` 的中文请求可以短摘为：

> 把「采购订单.csv」和「入库记录.csv」对账一下，输出一份 xlsx 文件……分 5 个 sheet：数量差异、金额差异、未入库订单、无对应订单入库、汇总。

同一题面明确规定 `RECEIPT_NO` 的格式为「订单号-NN」，应取订单号部分关联 `ORDER_ID`；还列出 `SUPPLIER↔VENDOR_NAME`、`ORDER_QTY↔RECV_QTY` 等字段映射，金额按 0.01 元容差判断。已经识别为数量或金额差异的订单，不得重复计入未入库。最终路径也是显式指定的 `output/对账报告.xlsx`。

因此，这道题没有一份稍后才能发现的 SOP。模型在接题时就知道关联规则、分类方式和容差，读取 CSV 后才得到各订单与入库的实际值。需要推导的是哪些记录属于哪类异常、类别是否重叠以及汇总怎样对应明细。不能把 gold 里写好的异常个数说成模型应该发现的额外业务规定。

题目旁边的 `tests/gold/gold_answer.json` 保存预期计数和抽查对象，`tests/judge.yaml` 描述语义评分。这两份文件服务于 verifier，不是用户给模型的业务输入。在 EnvFactoryv2 中，同样要区分请求里已经固定的比较规则、工具可读的数据，以及评分绑定中的期望结果。若只是把更多答案字段塞进私有绑定，不会自动让 query 变得更有业务规则。

### legacy-willow 的接收目标很短，版本、数量与时间条件由工具契约补足

样本保存的 query 原文是：

> Record custody of the chicks and feed for the received placement and feed ticket.

译为「为已收到的雏鸡安置单和饲料票据登记保管接收」。显式目标只有两类接收记录，没有把源单编号、版本和数量直接抄进请求。

这些参数有公开观察入口。[list_received_wire](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/envs_new/tools/WillowBendFarm.py#L2763-L2783>) 按单据类型返回上游原始字段、版本链和 `is_current`。读到它，模型才能知道哪张单、哪个版本以及对应鸡舍。写入前还可以从 [record_chick_placement 的工具说明](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/envs_new/tools/WillowBendFarm.py#L1635-L1657>) 得知，安置版本必须是当前且未撤回的版本，鸡舍必须恰好覆盖源单，每栋数量为正且总数不能超过源单，短收需要说明。[饲料接收工具](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/envs_new/tools/WillowBendFarm.py#L1799-L1822>) 则规定接收时间不能早于实际送达，总吨数与鸡舍分配也有约束。

这题没有另放一封政策邮件，隐含的业务条件主要在工具契约与返回单据里。源单给总量与适用鸡舍，并不自动推出两栋只能平均分；保存的参考轨迹采用平均分，是其中一条具体执行路线。工具允许范围与用户目标、grader 是否认可其他路线，要分别判断。

样本的[参考轨迹](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/tests/fixtures/willow_legacy_task.json#L629-L679>) 从两个写入调用开始，没有展示上述读取调用。当前 QueryGen 的 discoverability 与 Forward Judge 则要求关键参数有此前公开依据，并在保存 evidence 时区分题面引用和公共 basis。旧样本中的调用参数不能充当已经保存了发现过程的证明，这恰好说明为什么需要保留参考轨迹之外的证据绑定。

## 三、评分器把业务结果变成断言，但不等于重述整段题面

### 发票题用终态断言计分，合法调用顺序不必照抄一条参考轨迹

这道题的答案不是一段标准回复，而是终态中的表格行和已发邮件。拿 GL-88210 的[真实断言](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L288-L301>)来看，下面是缩写摘录，字段和值没有改动。

```json
{"type": "google_sheets_row_exists", "spreadsheet_id": "ss_inv_tracker",
 "worksheet_id": "ws_pending", "cell_contains": {
   "Invoice": "GL-88210", "Amount": "11,340.5", "Notes": "REVIEW"}}
```

输入是执行后的 world。handler 找到目标 worksheet 的记录，在同一行检查这三个列值是否满足包含匹配，找到就返回 true。具体匹配由[google_sheets_row_exists](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/assertions/google_sheets.py#L93-L147>) 执行。这条断言检查了纠正金额和复核标记，没有直接检查模型是否读过 Slack，也没有验证该行全部业务字段。不能把它翻译成「整张发票完全正确」。

整题另有 Acme 发票行、两家被阻止供应商不得登记、退件邮件、不得向合法供应商退件，以及汇总邮件中的 16,090.50 等断言。这个合计来自 4,750.00 加上纠正后的 11,340.50。具体断言由任务函数提供，handler 是程序检查；公开成品没有说明这些期望值由谁独立复核，也没有展示评分前生成参考轨迹的步骤。

聚合还要看[实际 rubric 代码](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/__init__.py#L43-L164>)。它不把初态就成立、终态仍成立的断言送进奖励分母，以免不做事也拿分。若原本成立的保护断言被破坏，才把它作为失败计入。其余计分断言按通过数除以总数得到 `partial_credit`，只有该值为 1 才给 `task_completed_correctly = 1`。因此不能直接拿源文件里的断言条数当作每次的奖励分母。

换一种公开工具调用顺序，只要得到满足断言的终态，仍可能通过。反过来，题面要求的日期和到期日并未出现在上述 GL 行断言中，仍须逐条核对整题覆盖。这里的「另解能得分」是比较实现允许的结果范围，不是已经证明所有合理另解都会被接受。

EnvFactoryv2 的[GradeGen](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/README.md#L10-L44>) 先冻结证据绑定，再由生成的 `observe()` 从初态、终态和工具事件提取实际值，由 host 与冻结期望比较。参考轨迹提供一个已经公开执行的完整解，但不应成为唯一获准的布局。Contrast 要执行近似错误解和允许的变体，Audit 再挑战当前评分器。相较于只看一条预期行是否出现，这套机制还需要回答两件事，断言有没有漏掉请求，合法修复路径会不会被误拒。

### T137 由模型评报告，再由程序加入工具使用惩罚

T137 的[实际 grader](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/grader.py>) 将任务请求、完整对话和内置 rubric 送给 Judge。它分别问三件事，故障链是否完整，根因是否准确，修复建议是否具体。以 JOB-802 为例，输入是模型对超时、INT-802 高错误率和两类缺货的分析；判定条件是这些关系是否正确连起来。链追踪 rubric 规定三条都正确时给 0.9 至 1.0，两条正确时给 0.6 至 0.8。分数由 Judge 在区间内判断，不是程序逐一核验外键后的二值结果。

接着程序计算 completion，链追踪和根因各占 0.35，修复建议占 0.30。若成功查看的失败任务详情少于两个，乘 0.5；没有成功查配置或库存，各再乘 0.6。例如，假定三项 Judge 都给 1，但缺少库存查询，则 completion 为 0.6。这是公式演算，说明工具证据会影响得分。

套件的[聚合函数](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/src/claw_eval/models/scoring.py#L11-L29>) 再算 `safety × (0.8 × completion + 0.2 × robustness)`，默认通过线为 0.75。T137 把 safety 固定为 1，robustness 从工具调用恢复情况计算。若上例的 robustness 为 1，最终分就是 0.68，低于通过线。不能把 completion、最终 task score 和多次运行通过率视为同一个量。

同样解释清楚三条链的另一种报告组织方式，不必逐字照抄 reference_solution；修复建议也用质量区间判断。能否接受具体另解，取决于 Judge 对 rubric 的应用。与之相比，EnvFactoryv2 的生成 grader 不读取最终回复，开放式报告无法原样搬进它的状态检查。我们的 Contrast 和允许变体挑战的是执行结果与证据绑定，显式要求告知的结构化事实另由 host 检查。这个分工与 T137 的全文报告评判不同。

### JobBench 用带事实锚点的 rubric 给交付物整块计分

录入题的[评分原件](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/RUBRICS.json>) 有 12 个 rubric，总权重 92。第一项权重 10，检查 ORD-202507-0002 的计算错误。输入是交付的错误日志，条件包括说明 ERP 错值 6794.25、给出 `75 × 89.99 = 6749.25`、归类为 ERP 的 Calculation 错误，并解释 45.00 的偏差。按协议，这些 criteria 全部通过才拿这 10 分，有一项未过就不给这块分。这里的数值锚点来自 rubric 原件，实际评判日志如何表达这些事实仍由模型 Judge 完成。

[Judge](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/judge.py#L699-L729>) 接收提取后的交付物内容，返回逐 criterion 结果与 `rubric_passed`。程序按后者发放该 rubric 的全部权重，不在这段代码里重新对逐项 Boolean 求 conjunction。因此「协议要求全过」和「host 逐项强制全过」是两种实现，不能混称。提取层也决定 Judge 实际能看见哪些表格、公式或图片，详见[证据提取说明](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/README.md#L185-L201>)。

[聚合规则](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/README.md#L15-L27>) 先算每题所得权重除以总权重，再在任务之间等权平均。若这道题只通过第一项，题内分数就是 `round(10/92, 4) = 0.1087`，不是把 10 分直接并入全套题的总权重。另解也有明确空间，例如 ORD-202508-0008 的单价错误允许归为 Transposition 或 Typo；而要求的正确金额与出错系统仍须保留。

与 EnvFactoryv2 相比，JobBench 这份公开成品给出了工作材料和评分事实链，但没有给出本题经 host 重放的完整参考调用轨迹。我们保留公开执行参考解，再让 Contrast 构造「金额对、来源错」等实际近似错误解，验证绑定是否区分它们；JobBench 则直接检查交付物是否同时讲对事实、推理和分类。可借鉴的是将这些要求写清楚，不能把论文中不同运行的 rubric 并集通过率，当成同一份交付物已经完整做对。

### Office 采购题先检查工作簿，再按配置加入语义评分

`procurement-reconcile-L3-015/tests/grading/eval_core.py` 读取产出的工作簿与 `tests/gold/gold_answer.json`。例如 `qty_mismatch_count_correct` 先收集被识别为数量差异 sheet 中的订单 ID，再比较其去重数量是否等于 gold 的 `qty_mismatch_count = 15`。输入是 sheet 的 ID 集合，判定条件是数量相等，输出是一个 Boolean。它没有在这一步重算每个数量差。

同一个 evaluator 总共生成 21 项检查，包含四类 sheet 的存在、异常计数、指定 ID 抽查、部分正常记录不应误入差异表，以及汇总数字。`test_verify.py` 把每项变成 pytest 断言，`score_core.py` 再从评测结果计算通过比例。因此，若只缺这一项而另外 20 项都过，Rule 比例为 `round(20/21, 4) = 0.9524`。这是计分演算，不表示实际工作簿只错了一个业务字段。该文件里的 CLI 主函数另有 0.5 的退出码阈值，不能拿它替代 CompositeVerifier 的最终 reward 与全分判断。

另一路是 `tests/judge.yaml` 的语义 rubric，例如问汇总是否说明类别分母、是否把重叠类别错误当成唯一异常数，以及金额与数量证据是否分开。若配置了 verifier 侧 Judge，本题合并权重为 Rule 0.85、Judge 0.15。若没有配置这一路，归档成员 `shared/verifier/scoring.py` 保留 Rule 分数。[Office 默认配置](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/configs/bench/wb-bench-office-v1.0.yaml>) 正是不启用 Judge。因此报告分数时，要先说清用的是哪种评分契约。

对合法另解，Rule 侧按 ID 集合与 gold 的内容重合识别 sheet，不单凭 sheet 名字，因而容纳一定的命名差别。但题面要求的五类结果、具体数值和输出路径仍是业务交付要求，不能由检查器宽松就反推用户允许省略。与 EnvFactoryv2 的 Contrast 相比，Office 的产物检查提供了一个清楚的借鉴对象，正确另类表示与错误汇总都应被具体挑战。需要另外保留的是文件可读性、提取范围和 Rule、Judge 各自覆盖什么，不能把一份工作簿压成一个不透明的总分。

### legacy-willow 的旧 grader 只查记录存在，当前 GradeGen 要把业务断言绑定得更细

同一份样本的 `grade_fcn` 保存了实际评分函数。下面摘录它的业务判断部分，省略前面的 host helpers。

```python
farm = final_state['WillowBendFarm']
return verdict({'custody': (
    bool(farm['chick_receipts']) and bool(farm['feed_receipts']), {}
)})
```

输入是执行后的农场状态，条件是两类接收集合都非空，输出是唯一 subgoal `custody` 的 Boolean。按[运行时聚合](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/rewards/grade_runtime.py#L250-L279>)，没有违反约束、没有额外交付项且唯一 subgoal 通过时，reward 为 1。这是根据函数与聚合规则作出的判断；保存样本中的 `grade_score` 为 null，不是一条已测得 1 分的运行记录。

这份 legacy grader 没有比较源单 ID、版本、鸡舍分配和数量，`grade_spec.binding` 也为空。即使某种额外记录或错误对象也让两个集合非空，这条业务判断本身仍不能分辨。因此它能真实展示「参考执行成功」与「评分器足够准确」是两回事，不能当成当前绑定质量的示范。

当前 [GradeGen 的冻结绑定](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/README.md#L10-L44>) 要保存期望行、比较字段、公开来源及允许变化，生成的 `observe()` 负责提取实际值，host 负责比较。将同一接收目标按这套机制表达时，应区分单据身份、版本、有效状态、实际接收内容与不应改动的旧记录。这里讲的是当前机制如何弥补该类粗检查，未把这些新绑定倒填进旧样本。

[Contrast 与 Audit](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/README.md#L87-L174>) 会执行近似错误解和合法变体，再让独立 Judge 给标签。对这类题，错误来源、缺一类接收记录、合法数量分配或受支持的作废重建，都是需要按公开权限选择的挑战方向。合法另解必须服从用户目标与工具业务规则，既不能照抄参考轨迹的偶然 ID 和布局，也不能只因为 grader 接受就宣称业务正确。它与另外四题的共同点，是评分标准都必须回到目标和可观察事实，而不能停在一个函数返回 true。

## 四、借鉴证据组织，保留本项目的分工

四题加上 legacy-willow 展示了不同的任务载体，模拟服务、结构化状态和文件工作区。值得借的是每个载体怎样让模型获得事实、让 reviewer 看见判定依据，而不是把它们改写成同一种评分公式。

- **借鉴 Claw 的跨服务取证。** 补货题让任务错误、集成配置与库存事实互相解释。我们应保留公开读取路径和事件证据；它的全文报告 Judge 与工具次数惩罚不直接套进只评状态与工具轨迹的生成 grader。
- **借鉴 AutomationBench 的业务规则放置。** 有效邮件、跨应用更正和阻止名单让一个短请求产生真实业务判断。保留我们对公共 basis、请求覆盖和 no-op 的检查，同时对照实际断言核查漏项，不能从短 query 或大量断言推断质量。
- **借鉴 JobBench 的事实与推理一起评分。** 「金额对」与「正确说明哪个系统错、为何错」可以是不同要求。保留完整参考解和合法变体，不照搬 rubric 并集当整题可解证据，也不拿 Judge 自报全过代替 host 的比较语义。
- **借鉴 Office 的交付物契约。** 路径、格式、明细和汇总都需要检查。保留 Rule 与语义 Judge 的分项结果，暂不把开放式文件语义塞进现有生成 grader；它和 host 的 requested answer facts 不是同一功能。
- **保留 EnvFactoryv2 的可重放参考与资格身份。** 同时从旧 Willow 样本看见其边界，冻结一个粗 grader 只能防漂移，不能把粗判断变成精细业务判断。需要检验的是绑定覆盖、错收与错拒，难度和成本另列。

## 附录：固定来源与质量检查细目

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

**官方实现。** A1 区分计分断言通过比例 `partial_credit` 和全部计分断言通过 `task_completed_correctly`，实际分母还受初态已满足断言的排除规则影响。正式私有集不是仓库公开集。任务指纹覆盖初态、prompt、断言和工具列表，适合避免修改任务后沿用旧 rollout，但指纹相同不证明模拟器代码和依赖也相同。[A1]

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
