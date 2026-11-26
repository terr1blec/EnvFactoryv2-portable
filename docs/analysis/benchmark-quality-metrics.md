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

## 三、评分器依据结果判分，实际覆盖范围由实现决定

### 发票题用终态断言计分，合法调用顺序不必照抄一条参考轨迹

这道题的答案不是一段标准回复，而是终态中的表格行和已发邮件。拿 GL-88210 的[真实断言](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L288-L301>)来看，下面是缩写摘录，字段和值没有改动。

```json
{"type": "google_sheets_row_exists", "spreadsheet_id": "ss_inv_tracker",
 "worksheet_id": "ws_pending", "cell_contains": {
   "Invoice": "GL-88210", "Amount": "11,340.5", "Notes": "REVIEW"}}
```

输入是执行后的 world。handler 找到目标 worksheet 的记录，在同一行检查这三个列值是否满足包含匹配，找到就返回 true。具体匹配由[google_sheets_row_exists](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/assertions/google_sheets.py#L93-L147>) 执行。这条断言检查了纠正金额和复核标记，没有直接检查模型是否读过 Slack，也没有验证该行全部业务字段。不能把它翻译成「整张发票完全正确」。

整题另有 Acme 发票行、两家被阻止供应商不得登记、退件邮件、不得向合法供应商退件，以及汇总邮件中的 16,090.50 等断言。这个合计来自 4,750.00 加上纠正后的 11,340.50。具体断言由任务函数提供，handler 是程序检查；公开成品没有说明这些期望值由谁独立复核，也没有展示评分前生成参考轨迹的步骤。

聚合还要看[实际 rubric 代码](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/__init__.py#L43-L164>)。它不把初态就成立、终态仍成立的断言送进奖励分母，以免不做事也拿分。若原本成立的保护断言被破坏，才把它作为失败计入。其余计分断言按通过数除以总数得到 `partial_credit`，只有该值为 1 才给 `task_completed_correctly = 1`。因此不能直接拿源文件里的断言条数当作每次的奖励分母。本题有五条正向要求和四条初态保护断言；若保护项一直成立、只漏发汇总邮件，计分就是 4/5，`partial_credit = 0.8`，strict 指标为 0。这是按原始初态与断言作的条件演算。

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

### 来源固定到论文版本、代码与数据修订

核查日期为 2026-11-26，时区 Asia/Shanghai。下表保留原研究的固定版本，EnvFactoryv2 基线为 `666fc572f0df53f3b6fe23409c67c6d3f799d67d`。任务与代码说明来自静态源核查，作者构造方法按论文描述引用，改进判断属于本文建议，未公开的创作分工保持未知。Office 归档校验与官方 SHA256SUMS 一致。

| 编号 | 固定版本与官方入口 | 已核查内容及结论边界 |
|---|---|---|
| C1 | [Claw-Eval 论文 v4](<https://arxiv.org/html/2604.06132v4>)，2026-11-23。§3.1、§3.3、附录 C、D、E、F | 三阶段隔离、三类取证、作者复核和试跑、评分协议。300 题和 2,159 rubric 是论文口径。README 仍链接论文 v1，本文不混用。 |
| C2 | [Claw README](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/README.md>)、[补货任务](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/task.yaml>)、[对应 grader](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/T137zh_restock_chain_check/grader.py>) | repo `5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7`。任务 v1.0 的 reset、公开工具、业务链与评分。reset 是配置项，实际重放一致性需另验。 |
| C3 | [库存咨询任务](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/C38zh_inventory_management/task.yaml>)、[对应 rubric](<https://github.com/claw-eval/claw-eval/blob/5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7/tasks/C38zh_inventory_management/grader.py>) | 同一 repo revision，任务 v2.0。渐进披露数据与四类评分。数值 rubric 的解释和容差不等于独立数值 oracle。 |
| A1 | [AutomationBench 协议](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/README.md>)、[任务指纹](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/task_contract.py>) | repo `4a8e1061254004d9dac807054eed33fad7d1ff14`。公开 600 题、simple 200 题不计正式分、私有集独立、partial 与 strict 分开。指纹涵盖 prompt、初态、断言和工具集合。 |
| A2 | [finance 公开任务](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/domains/finance/tasks.py#L38-L349>)、[QuickBooks 断言](<https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/automationbench/rubric/assertions/quickbooks.py#L29-L100>) | `finance.invoice_email_extract` 的规则权威、金额纠错与正负断言。另读断言实现作比较语义例子，不声称 QuickBooks handler 被此任务调用。 |
| J1 | [JobBench 论文 v1](<https://arxiv.org/html/2605.26329v1>)，2026-05-25。§3、§4.1、附录 B、C | 专家委托偏好、来源材料、链式 rubric、三阶段质检。130 题和 union coverage 是论文口径，不是当前公开集计数或完整解证明。 |
| J2 | [JobBench 当前协议](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/README.md>)、[Judge 实现](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/judge.py>)、[取证说明](<https://github.com/Job-Bench/job-bench-eval/blob/660b33a86ed032559df0b2fdc1ad38cf7ceb83f3/eval/README.md>) | repo `660b33a86ed032559df0b2fdc1ad38cf7ceb83f3`。65 main、63 easy，任务内按 rubric 权重，任务间等权。Judge 对抽取证据评分，有截断与提取限制。 |
| J3 | [数据说明](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/README.md>)、[main 数据录入指令](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/task_folder/TASK_INSTRUCTIONS.txt>)、[rubric](<https://huggingface.co/datasets/JobBench/job-bench/blob/d43a66575635da0d3f6cb9a20976dc1a60f3ffc9/dataset/data_entry_keyers/task1/RUBRICS.json>) | HF revision `d43a66575635da0d3f6cb9a20976dc1a60f3ffc9`。读取原始指令和 12 个 rubric，总权重 92。不把 easy 的同名 slot 当成一一对应简化版。未独立重算源工作簿。 |
| W1 | [Office 配置](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/configs/bench/wb-bench-office-v1.0.yaml>)、[Office 报告契约](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/.agents/skills/wbbench-report-skills/references/wb-bench-office.md>)、[数据发布说明](<https://github.com/Tencent/workbuddy-bench/blob/625b2233093ae4f23e76be28c1f341d41cc70373/datasets/README.md>) | repo `625b2233093ae4f23e76be28c1f341d41cc70373`。Office 50 题，默认配置 3 attempts。区分 Rule-only 与 Rule+Judge，不跨模式直接比较 reward。 |
| W2 | [Office 官方归档](<https://huggingface.co/datasets/tencent/workbuddy-bench/blob/3e8ad839685c589d83a1dd60fe2d15eabb75f27a/wb-bench-office-v1.0.tar.gz>)、[校验表](<https://huggingface.co/datasets/tencent/workbuddy-bench/blob/3e8ad839685c589d83a1dd60fe2d15eabb75f27a/SHA256SUMS>) | HF revision `3e8ad839685c589d83a1dd60fe2d15eabb75f27a`。归档 SHA256 `89d4480b483ca2e0555ba96cc7d73c16c78802b17cd822044d5f7f27ab0558bf`，与官方相同。评分成员路径见附录末。 |
| E1 | [EnvGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/env_gen/README.md>)、[round-trip 实现](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/env_gen/checks.py#L338-L356>) | 严格 JSON、schema round-trip 与 invariant 检查。静态 Grade 与交互准入分开，不能互当证明。 |
| E2 | [QueryGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/query_gen/README.md>)、[ScenGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/scen_gen/README.md>)、[依赖使用检查](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/query_gen/goal_dependencies.py>) | 公开依据、请求覆盖、参考解、no-op、goal quota 与依赖使用收据。成功调用仅证明使用，不证明必要性。 |
| E3 | [GradeGen 机制](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/README.md>)、[重复性检查实现](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/src/gen/grade_gen/state.py#L869-L921>) | 冻结绑定、Contrast、合法变体、终版 Audit、重复输入与新编译。文档明确有限证据不是语义正确性认证。 |
| E4 | [项目准入与导出说明](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/README.md#L147-L169>)、[query 写法基线](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/docs/query-writing-baseline.md>) | 资格收据绑定当前输入，词法观测与语义多样性分开解释。 |
| E5 | [Willow 保存样本](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/tests/fixtures/willow_legacy_task.json>)、[捕获来源说明](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/tests/test_schema_exporter_versions.py#L1-L5>)、[环境实现](<https://github.com/terr1blec/EnvFactoryv2/blob/666fc572f0df53f3b6fe23409c67c6d3f799d67d/envs_new/tools/WillowBendFarm.py>) | 已提交兼容性 fixture，保留旧 query、初态、参考与 grader；当前生成机制不倒填成其历史过程。 |

### 质量检查保留分母，不替代任务解释

下表是后续检测建议。每项记录版本、样本、分子、分母、未知数和证据位置。planned、committed、qualified、exported 分开计数，零分母记 N/A。门槛失败逐项处理，业务复杂度、覆盖分布、难度和成本各自报告。

| 指标 | 最小检测 | 分母 | 不用什么代替 | 本项目机制与缺口 |
|---|---|---|---|---|
| E-R 重放一致性，门槛 | 固定代码、依赖、时钟和响应，至少重放两次，其中一次新进程，对照返回、事件与终态。 | 全部选定重放序列，含启动失败。 | 容器、hash、模型三次成功。 | E1 状态往返、E2 源码冻结、E3 grader 重复性各有边界，仍需环境跨进程重放证据。 |
| E-I 完整性与隔离，门槛 | 查合法写入 invariant、失败调用原子性与 A→B→A/reset 污染。 | 选定状态转换，合法、拒绝、reset 分层。 | 不抛异常、reset 返回 200。 | E1 有确定性 finding 门槛，共享服务隔离另验。 |
| E-D 业务依赖，描述 | 画证据与动作依赖图，移除或替换输入，确认决策或可行性变化。 | 全部声明边，另报必要系统数、路径长度与未知边。 | 工具数、步数、空读和 `$from` 数。 | E2 使用收据证明调用，不证明语义必要性。 |
| Q-R 业务规则，门槛 | 定位公开权威，取跨阈值、例外或优先级边界的一对对象。 | 复核识别的全部实质规则。 | query 长度、否定词数量。 | E2 的 basis 与 Review 可复用，语义对应仍需复核。 |
| Q-I 请求忠实，门槛 | 逐项核对目标、范围、字段、排除和交付，查漏项与额外隐藏要求。 | 独立复核的全部实质义务。 | check 标题、参考解通过。 | E2、E3 有覆盖账本，结构一致不证明语义蕴含。 |
| Q-C 意图覆盖，描述 | 固定分类标准，复核目标、规则与对象，识别语义重复。 | 全部计划阶段与全部导出阶段，分别统计。 | 行业名、词汇熵、写法 quota。 | E2 有配额，E4 区分词法观测；需解释导出覆盖流失。 |
| Q-O 观察可得，门槛 | 从 solver 视角记录每项必需事实的权限、分页、澄清和推导路径。 | 全部必需事实，缺关键事实的题另列。 | seed 或 gold 中有值。 | E2 有 ID 发现与 Forward Judge，复杂 join 仍需见证。 |
| Q-W 完整可解，门槛 | 重执行完整参考解，独立验整请求、事件和交付；no-op 至少漏一个真实目标。 | 全部候选题，基础设施未完成单列。 | rubric 并集、各项各有正例。 | E2 有参考与 no-op，独立标签不能从自写 grader 反推。 |
| G-P 真值来源，门槛证据 | 登记原件、定位、推导和作者，由复核者从源重算。 | 评分使用的全部期望事实。 | hash、另一提示、日志与 trace 一致。 | E3、E4 防漂移，来源独立性另建证据。 |
| G-FA 错收，门槛检测 | 执行独立标签失败的错对象、错来源、漏项和顺序 near-miss。 | 完成评分的独立失败标签案例，预定但未完成数另列。 | 被工具拒绝的调用、攻击数。 | E3 有定向负例与终版 Audit，标签相关误判仍可能存在。 |
| G-FR 错拒，门槛检测 | 执行独立标签成功的合法修复、表示和边界解。 | 完成评分的独立成功标签案例，未完成另列。 | reference 通过、同义改写。 | E3 有合法变体，有限挑战不是 held-out 总体证明。 |
| G-S 终态与事件，门槛 | 终态验结果，有序事件验来源、先后与禁止动作，用违规后恢复作挑战。 | 各类全部实质义务，分别计数。 | 最终 JSON 相同、只看成功调用。 | E2、E3 支持事件与副作用，按义务核对覆盖。 |
| G-A 交付可观察，门槛 | 固定路径和内容标准，记录真实读取内容、截断与提取版本。 | 全部必要交付项；取证覆盖按预定评分次数另报。 | 文件存在、回复说已完成。 | E3 的 host answer facts 不等于 Office 文件语义检查。 |
| G-R grader 重复性，门槛 | 重复、交错 reference→negative→reference、新编译，对比向量、reward 与错误。 | 全部预定评估对，另报收据有效的候选比例。 | scalar 相同、编译成功、旧 Audit。 | E3 已有有界探针、E4 绑定身份，跨依赖与进程另验。 |
| D 难度，另列 | 质量门槛通过后，固定 solver、权限和预算重复尝试，区分业务失败、超时与基础设施失败。 | 全部预定尝试，附完成覆盖与不确定性。 | hard 标签、低分、长题面。 | E2 levers 是设计标签，不能跨 benchmark 直接等同难度。 |
| K 成本，另列 | 分生成、启动、执行、评分、修复记费用、token、墙钟，注明缓存与并发。 | 每预定样本及每合格题，失败重试计入总额。 | 成功样本 token、低延迟。 | 先核对分阶段账目完整性，再报 p50、p90 与总额。 |

### 版本差异与旁证保留原口径

- Claw C38 库存咨询作为旁证保留。[C3] 中数值 rubric 同时写出标准差约 20 与 28.28、安全库存约 33 与 46.67，并配置容差。其数值口径与模拟用户稳定性还需另验。
- JobBench 论文写 130 题，当前发布为 65 main 加 63 easy；论文 Judge 为 Grok-4.1-Fast，当前默认 Grok-4.3。论文的每题 rubric 并集筛选线超过 90%，最终并集为 95.4%，与单次整题成功不同。[J1][J2][J3]
- Office 评分成员位于 W2 归档的 `shared/verifier/` 及 `tasks/procurement-reconcile-L3-015/tests/`，包括 `plugin.py`、`scoring.py`、`verifier.toml`、`gold/gold_answer.json`、`grading/eval_core.py`、`grading/test_verify.py`、`grading/score_core.py` 和 `judge.yaml`。按前缀区分共享文件与任务文件。
