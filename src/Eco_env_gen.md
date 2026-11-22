# ToolAgent 环境生成与生态评分

一次生成先回答“这些环境一起能办成什么事”，再分别实现每个成员。**成员 Judge** 运行一个成员的公开工具，检查实际返回与状态变化。**Eco Grade** 让 agent 自己操作多个成员的公开工具，逐项核对接口文档约定的业务结果。

本页描述本地工作树的 **Eco Grade v8**。HPC4 真实模型对照使用项目下的隔离运行目录；运行目录保留评分代码、成员快照、接口文档和原始报告。[HPC4 对照结果](../tmp/workflow_v8_20261122_r6Y3b9/) · [v7 同版历史对照](../tmp/citymuseum_v7_20261122_gcpJut/summary.json)

## 一、从业务要求到一组可运行的环境

每个流程块第一行是动作，第二行是 Python 文件和函数。`run_ecogen.py`、`run_gen.py` 在 `scripts/gen/`，`eco_gen/`、`env_gen/`、`scen_gen/` 和 `rubrics.py` 在 `src/gen/`，`utils/agent_tools.py` 在 `src/` 下。

```mermaid
flowchart TD
    Start["输入业务要求或生态名称<br/>run_ecogen.py · main"] --> Saved{"已有同名设计？<br/>eco_gen/__init__.py · gen"}
    Saved -->|新建| Design["读模板并设计英文工作流<br/>eco_gen/__init__.py · design"]
    Saved -->|续建| Load["加载已有设计<br/>eco_gen/registry.py · load_ecosystems"]
    Saved -->|允许扩员| Extend["Design 评估是否增加成员<br/>eco_gen/__init__.py · design"]
    Design --> Spec["保存工作流、成员职责和开局设定<br/>eco_gen/__init__.py · _save_new"]
    Spec --> Doc["导出该生态的接口文档<br/>eco_gen/__init__.py · _save_new"]
    Spec --> Build["按设计核对成员<br/>eco_gen/__init__.py · build_environments"]
    Extend --> Build
    Load --> Build
    Build -->|已有成员| Reuse["检查兼容性和开局时间<br/>eco_gen/__init__.py · _check_member / _initial_time_problem"]
    Build -->|缺失成员| New["并行构建缺失成员<br/>eco_gen/__init__.py · _build_member"]
    Reuse -->|兼容| Done["成员全部就绪，返回生态设计<br/>eco_gen/__init__.py · gen"]
    New -->|逐个通过准入| Done
    Reuse -->|不兼容| Stop["终止本次构建并返回原因<br/>eco_gen/__init__.py · build_environments"]
    New -->|重试后仍有缺失| Stop
```

**Design 的产物是整组成员共用的设计。** 它包含生态名称、成员职责映射 `environments`、开局事实 `facts`、初始时间 `initial_time` 和英文 Markdown 正文 `workflow`。新模板先写操作者要办成的主流程、各成员负责哪一步、最终去哪里查结果。仅把可能绕过业务目的的约束列进 `Mandatory guardrails`，其余可选情况单列 `Optional branch`。旧版自然语言文档仍可直接评分。程序将正文保存到生态注册表，同时导出为 `envs/interface/<生态名>.md`。成员生成和 Grade 共用注册表里的正文。显式运行 Grade 时会核对该生态的导出 Markdown；如果手改导出文件后未同步注册表，此次评分会停在 `incomplete`，避免评错版本。[CityMuseum 实际评分使用的接口文档](../tmp/regrade_citymuseum_20261122_uYed8j/interface.md)

## 二、从业务职责到单个成员入库

```mermaid
flowchart TD
    Input["分发工作流、开局设定和本成员职责<br/>eco_gen/__init__.py · _build_member"] --> Research["Research 调研本成员业务<br/>env_gen/__init__.py · research"]
    Research --> Draft["Draft 定义实体、工具和行为<br/>env_gen/__init__.py · draft"]
    Draft --> Code["Code 编写 Python 环境<br/>env_gen/__init__.py · code"]
    Code -.->|可选自测| Try["真实调用候选成员的工具<br/>utils/agent_tools.py · run_member_case"]
    Try -.->|返回观察值| Code
    Code --> Check["检查加载、开局和工具行为<br/>env_gen/__init__.py · _check_written_code"]
    Check -->|实现问题可修| Code
    Check -->|通过| Judge["成员 Judge 实调工具并判定<br/>env_gen/__init__.py · judge / _judge_one"]
    Judge -->|实现缺陷| Code
    Judge -->|可修订的草图缺陷| Draft
    Judge -->|证据不全且还有预算| Judge
    Judge -->|通过| Register["保存源码和判定，正式注册成员<br/>env_gen/__init__.py · terminate"]
    Judge -->|耗尽预算仍未通过| Reject["记录失败原因，交回 EcoGen<br/>env_gen/__init__.py · gen / terminate"]
```

成员共用同一份业务流程，各自选择工具名、参数名和返回结构。已有可用调研时可直接进入 Draft。Code 可用 `run_member_case` 看刚写的工具怎样返回，默认每个成员共用两次自测额度。工作流成员的 Judge 读取本成员的 Draft、职责和实现，默认用 low effort。修订后宿主从干净开局重放已测的调用；此前已过且复现的证据可复用，先前失败或行为改变的部分要再测。每次成员构建尝试默认最多启动四轮 Judge。成功后发布成员产物，失败时保留可用的中间材料与判定原因。

## 三、从成员齐全到 Eco Grade

```mermaid
flowchart TD
    CLI["单独复评当前生态<br/>run_ecogen.py · grade_saved"] --> Freeze
    Batch["批量生成或出题前检查本版成绩<br/>grade.py · admit_workflow"] -->|缺少本版成绩| Freeze
    Batch -->|本版已通过| Tasks
    Batch -->|本版已失败| Repair
    Freeze["固定工作流和全部成员源码<br/>grade.py · _capture"] --> Run["agent 读文档、自选工具并操作<br/>workflow_grade.py · assess_workflow"]
    Run --> Ledger["记录公开实参、返回及状态有无变化<br/>workflow_runner.py · WorkflowRunner.call"]
    Ledger --> Decide{"核对业务结论和写入后的独立读回<br/>workflow_grade.py · _assess / _result"}
    Decide -->|主流程和明定底线均验证| Pass["passed，可带未测次要分支的 warnings<br/>grade.py · grade"]
    Decide -->|缺少主流程或底线证据| Stop["incomplete，保留记录并跳过<br/>grade.py · grade"]
    Decide -->|实测与文档矛盾| Fail["failed，保留真实断点<br/>workflow_grade.py · _result"]
    Fail -->|批量或显式 --repair| Repair["只修证据指向的 1–2 个成员<br/>workflow_repair.py · repair_workflow"]
    Repair -->|隔离候选，全生态重新评分| Run
    Repair -->|无法定位或用完两轮| Skip["跳过并保留原版和报告<br/>workflow_repair.py · repair_workflow"]
    Pass -->|原版，或修后重放原失败并通过发布检查| Tasks["仅把验证过的业务范围交给 Plan 和 Seed<br/>scen_gen/__init__.py · _workflow_task_scope"]
```

独立执行 `--grade` 会重评。同一个 agent 拿到文档全文、成员职责和可以直接调用的成员工具（原名、公开参数、说明），从干净开局出发，自行选择输入、调用顺序和读回方式，最后按原文逐项给结论。若几条要求共享同一次交接，可以复用该次调用记录。

例如审核台返回 `fail`，登记台接受 `no`。agent 从公开工具理解两者的业务含义，写入后再独立读回 `no`，就能证明这笔交接。若提示保存成功却读回 `yes`，这就是主流程的真实矛盾。只有接口文档明确规定“登记台必须拦截某类操作”，评审才应把拦截作为强制底线。两边各查一次、没有接收方的实际状态变化，只能得到诊断记录。

`core` 是文档要求办成的主流程。每项都要有执行证据，且至少一条链在同一场景留下上游结果、另一个成员的真实写入及接收方独立读回。`guardrail` 是文档明确要求的业务拦截，要实际尝试。`detail` 是次要分支，未测记入 `warnings`；任何文档内的要求若被实际证伪，整组记 `failed`。主流程或底线未测完则记 `incomplete`。判词格式损坏或漏写理由时可在同一会话补一次，工具关闭，已有操作记录继续有效。

批量入口仅对已复现且可定位的问题启动定向修复。CodeAgent 拿到对应成员、原文和真实调用，在隔离库中改代码。候选要通过完整 Eco Grade，宿主还会重放原失败场景；如果出错调用和相关读回原样复现，候选就不能发布。只给旧响应多加字段时，独立评分也须验证原用例的新结果。每个原始设计和成员源码组合共享两轮正式修复预算。ScenGen 的 Plan 和 Seed 接收已证明的业务范围，实参、答案和未测分支留在评分报告中。

## 四、五个阶段分别交付什么

以下路径以 ToolAgent 仓库根目录为起点。表中是标准库布局；下方实物链接指向 HPC4 已有样本。前四个阶段追踪物业成员 `MorrowProperty` 的同一张报修草稿，第五阶段展示执行评分的读法及旧版 `CityMuseum` 报告。示例 JSON 均只摘列出的字段。

| 阶段 | 主要产物和默认路径 | 下游怎样使用 |
| --- | --- | --- |
| Research | Markdown，`envs_new/research/<成员>.md` | Draft 从中提取角色、业务对象、状态规则和依据。 |
| Draft | JSON，`envs_new/sketches/<成员>.json` | Code 读取实体与工具规格。正式发布的工具目录会与实际实现对齐；最初草图保存在成员 Judge 报告的 `draft_sketch`。 |
| Code | Python，`envs_new/tools/<成员>.py` | 程序加载 `TOOL_CLASS`，成员 Judge 通过公开工具执行用例。 |
| Judge | JSON，`envs_new/judges/<成员>.json`；本次运行另存于 `envs_new/reports/environments/<成员>/<运行ID>/judge.json` | 可查看成员是否入库、在哪轮失败以及具体调用了什么。 |
| Eco Grade | JSON，`envs_new/reports/ecosystem/<生态>/<评分ID>/grade.json` | 同目录保存本次 `interface.md`。报告逐项列出业务要求和实际工具调用；有效的通过或失败结论写入注册表的 `workflow_grade`。 |

### 1. Research：为什么要有“草稿”

报修调研里有一个小节 **Local authoring path before export**，讲的是发给维修商之前物业经理能做什么。原文写道：

> The operator works an **unsent draft** freely (create, edit, discard).

这句话的意思是，物业经理可以创建、编辑或丢弃一张尚未发送的草稿。楼栋或设备填错了，可以在物业端改好；丢弃草稿也不会让维修商收到报修单。这条规则解释了为什么要把“建草稿”和“发送”设计成两个动作。调研报告还分别列出对象、工具、状态规则、参考数据及所用证据。[查看 Research 报告](../envs_new/research/MorrowProperty.md)

### 2. Draft：这个工具接收什么、返回什么

草图顶层有 `name`、`description`、`domain`、`entities` 和 `tools`。以下节选自 `tools` 数组中的一个工具，参数只展示第一项。

```json
{
  "name": "create_service_request_draft",
  "goal": "Start a new unsent service request for a site/unit outage, assigning a new business ID and snapshotting the current building-access contact.",
  "writes": true,
  "parameters": [
    {
      "type": "string",
      "description": "Shared site key, e.g. S-0204.",
      "name": "site_id",
      "required": true
    }
  ]
}
```

这里的 `goal` 是“为某楼栋的一台故障设备新建未发送的报修单，分配单号，并记录建单当时的进楼联系人”。`writes: true` 表示调用会写入本成员的状态。`parameters` 列出参数名、类型、说明和必填性，完整工具还有 `behavior` 和 `outputs`，分别说明执行规则和返回示例。[查看 Draft 草图](../envs_new/sketches/MorrowProperty.json)

### 3. Code：把工具规格变成可执行的方法

`MorrowProperty.py` 提供成员实现及 `TOOL_CLASS`。在标有 `@tool` 的 `create_service_request_draft` 方法里，先执行以下校验。

```python
pair_error = self._pair_error(site_id, unit_id)
if pair_error is not None:
    return pair_error
reported_error = self._reported_at_error(reported_at)
if reported_error is not None:
    return reported_error
```

这几行先检查设备是否属于指定楼栋，再检查报修时间。后续通过校验后才会读取联系人、分配报修单号、写入草稿并返回结果。[查看 Python 实现](../envs_new/tools/MorrowProperty.py)

### 4. Judge：记录一次实际调用及成员最终判定

`scenarios` 保存检查项目、轨迹和 `tool_ledger`。下面是账本中的一次调用；为便于阅读，已将账本里的 `arguments` 和 `result` JSON 字符串解码，分别只展示部分字段。

```json
{
  "tool_name": "morrowproperty_create_service_request_draft",
  "arguments": {
    "site_id": "S-0187",
    "unit_id": "K-4412",
    "description": "Car 1 door will not close at street landing."
  },
  "result": {
    "request_id": "SR-2026-0018",
    "request_version": 1,
    "exported_at": null
  },
  "outcome": "success"
}
```

物业经理报告一楼入口处的 1 号电梯门无法关闭。工具成功创建 `SR-2026-0018` 的第 1 版，`exported_at: null` 表明草稿还未发送。这一行的 `outcome` 只代表一次工具调用。整个成员报告顶层的 `judge_rounds: 2`、`outcome: "admitted"` 和 `registered: true` 才表示经过两轮 Judge 后准入成功。[查看成员 Judge 记录](../envs_new/judges/MorrowProperty.json)

### 5. Eco Grade：解释多个成员为什么能接起来

读 v8 报告时从 `requirements` 开始。`cooperation` 指出核心交接对应的上游、写入、读回三次调用。`verified_core` 和 `verified_guardrails` 汇总可用于后续出题的业务事项，`warnings` 记录未测次要分支。每条要求的 `passages` 指向文档原段，`evidence` 指向 `tool_ledger` 中的一次或多次真实调用。每次调用都有场景编号、成员、工具、实参和返回值，可以顺着时间核对真实发生的业务变化。报告保留 agent 对这些操作的自然语言判词。报告中的 `context_passages` 解释哪些段落只交代背景。

**HPC4 v7 历史双成员盲测**。同一份文档只要求把未通过的申请登记为不批准，并读回确认。正例中，审核台给出 `fail`，agent 自行向登记台提交 `no`，读回 `no` 后通过。反例的写入工具同样返回 `saved: true`，但两次读回都是 `yes`，最终评分失败。报告汇总也保留了早期因工具调用轮数耗尽或判词 JSON 损坏而未完成的试验。[文档和调用记录](../tmp/ecograde_execution_20261122_33crJU/semantic/summary.json)

**历史对照**。下面摘自 v5 对 CityMuseum 五个成员的源码阅读评分。

```json
{
  "ecosystem": "CityMuseum",
  "grade_version": 5,
  "status": "passed",
  "rubrics": [
    {
      "id": "collaboration",
      "status": "passed"
    }
  ],
  "findings": []
}
```

完整的 `rubrics[0].reason` 描述了选集的交接。策展办公室的 `issue_selection` 提供选集编号、版本和展品清单；导览编辑部的 `receive_selection` 可据此发布新展签并停用旧版展签。模型判断所需事实都能从公开返回中取得，因此判 `passed`。源码能证实某一步走不通时判 `failed`；缺源码、模型证据不足或评分期间版本发生变化时，本次记为 `incomplete`。

这份报告基于源码阅读。对同一批成员的独立工具回放另存文件，便于区分证据来源。[查看 Eco Grade 完整判词](../tmp/regrade_citymuseum_20261122_uYed8j/library/reports/ecosystem/CityMuseum/f30bc2049f954f388f2852b68dad455b/grade.json) · [查看三个业务场景的实调结果](../tmp/regrade_citymuseum_20261122_uYed8j/cases.json)
