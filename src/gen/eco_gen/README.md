# EcoGen

See the [shared artifact layout](../README.md#environment-library-artifacts) for
storage paths and legacy compatibility.

EcoGen owns ecosystem design, member construction, binding, and selection. It uses
EnvGen to implement missing environments. ScenGen calls `EcoGen.select()` to select
an available ecosystem before Plan → Seed → QueryGen.

## Workflow for new ecosystems

Design writes the main business workflow using the [English template](../../../envs/interface/interface.md). It names who supplies a fact, who acts on it and where the outcome can be observed. Document essential anti-shortcut rules under `Mandatory guardrails` and separate optional branches. The registry stores the Markdown in `workflow` and exports it to `envs/interface/<ecosystem>.md`. Each member's author receives the shared guide and its own role. [Room booking example](../../../envs/interface/examples/room-booking.md)

Run `python scripts/gen/run_ecogen.py --ecosystem NAME --grade` to grade the published version independently. The judge uses public tools to assess the main workflow and stated guardrails. The host requires cross-member participation and a demonstrated state change; business meaning and requirement coverage remain the agent's judgment, not universal correctness proof. A current failed or incomplete grade stops task generation. Revise failed workflows explicitly and regrade them. Legacy structured-handoff ecosystems remain read-only and are not extended, graded or repaired by EcoGen.

## 生成与评分流程图

这三张图描述注册表中带有 `workflow` 的生态。以图书馆和博物馆合办展览为例，Design 先约定“图书馆核实署名，策展人采用核实结果，编辑发布展签”。每个成员负责实现自己的公开工具。成员 Judge 运行一个成员的代码；Eco Grade 让 agent 实际操作这些成员，并逐项判断业务要求是否达成。

每个块第一行写该步的动作，第二行标出实现它的 Python 文件和函数。两个启动脚本在 `scripts/gen/`，`eco_gen/`、`env_gen/` 和 `scen_gen/` 在 `src/gen/`，自测工具在 `src/utils/agent_tools.py`。

### 1. 从业务要求到一组环境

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

- **Design 生成什么。** 模板是 `envs/interface/interface.md`。Design 在一次设计回答里先写英文业务流程，再写成员之间要传的事实、谁负责处理，以及哪里能看到结果。程序把正文存进 `configs/ecosystem_config.json` 的 `workflow` 字段，按默认配置导出 `envs/interface/<生态名>.md`。各阶段实际使用注册表中的正文；单独编辑导出文件不会传给后续 agent。[模板](../../../envs/interface/interface.md) · [设计与保存](./__init__.py#L158)
- **怎么复用和并行。** EcoGen 给每个新成员相同的工作流与开局设定，再指出该成员的名字和职责。当前默认同时构建两个缺失成员，每个成员首次尝试失败后最多再试一次。指定已有生态时默认直接续建；只有 `eco_gen.enable_envs_extension: true` 时才评估扩员。扩员成功后发布更新的设计和文档，新组合需重新取得 Grade。[成员构建](./__init__.py#L1033) · [配置](../../../configs/gen/run.yaml)

### 2. 一个成员怎样写出来并入库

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

有可复用调研报告时，成员可以直接从 Draft 继续。Code 的 `run_member_case` 能让作者看到刚写的工具的真实返回，默认每个成员共用两次试跑额度。成员 Judge 有独立的执行记录，每次成员构建尝试默认最多启动四轮。它检查的是这个成员自己的工具；例如，策展办公室能否接受一条有效核实记录，以及接收后能否从办公室的公开工具查到结果。[Code 自测](../../utils/agent_tools.py#L588) · [机械检查](../env_gen/__init__.py#L1309) · [成员 Judge 和返修](../env_gen/__init__.py#L1506)

### 3. 多个成员怎样取得 Eco Grade

```mermaid
flowchart TD
    CLI["单独复评当前生态<br/>run_ecogen.py · main"] --> Freeze
    Batch["出题前检查本版成绩<br/>eco_gen/__init__.py · prepare_ecosystem"] -->|缺少或过期| Freeze
    Batch -->|本版已通过| Tasks
    Batch -->|本版已失败| Stop
    Freeze["固定工作流和全部成员源码<br/>grade.py · _capture"] --> Clock["核对已发布的开局时间<br/>grade.py · grade"]
    Clock -->|一致| Run["agent 读文档并操作公开工具<br/>workflow_grade.py · assess_workflow"]
    Clock -->|不一致| Stop
    Run --> Ledger["记录实参、返回和状态变化<br/>workflow_runner.py · WorkflowRunner.call"]
    Ledger --> Decide["核对判词、参与成员和实际写入<br/>workflow_grade.py · _finish"]
    Decide -->|passed| Tasks["进入 Plan 和 Seed<br/>run_gen.py · _generate"]
    Decide -->|failed 或 incomplete| Stop["停止本批，保留原环境和报告<br/>eco_gen/__init__.py · prepare_ecosystem"]
```

Grade 的总项为 `collaboration`。举例来说，审核返回 `fail`，登记端接受 `no`。agent 应自主传递相同业务事实，在接收方写入并独立读回。宿主核对同一场景的实际状态变化和调用顺序，两套参数及取值可以不同。两端各读一次无法获得训练准入。

`grade.json` 的 `requirements` 保留业务判词和公开调用 E ID，`tool_ledger` 保留真实实参、结果与状态变化。`optional` 必须是布尔值；未验证的必要结果使评分 incomplete，实测矛盾使评分 failed。宿主检查跨成员参与和实际写入，业务含义与需求覆盖仍由 agent 判断。开局时间核对属于评分；任务生成按当前工作流和成员源码哈希检查成绩，不另设评分版本门禁。[评分与证据校验](./workflow_grade.py) · [公开工具执行器](./workflow_runner.py)

The operator checks required handoff prerequisites with existing public reads: source IDs/versions,
receiving linkage, compatible clock/account identity and units, and legitimate payment or statement
evidence. Required missing inputs remain `unassessed` / `incomplete`; they do not become reproduced
business failures or optional coverage. Such a blocked requirement does not add a misleading
cross-member execution error merely because no complete collaboration was possible. Actual public
readback contradictions remain failures. Empty final output retains the native ledger and agent log,
without inferring a provider finish reason or granting another business execution attempt.

The frozen assessment does not provide unrestricted world authoring. A new member's legitimate
simulator fixtures must be established at their owner before publication and assessment. Seed can
initialize a complete new lifecycle world; Advance can only edit its declared paths. Neither permission
establishes external authority, allows borrowing payment methods or inventing a bank statement, nor
permits rewriting immutable receiver history. Use a permitted producer correction and public receiver
import, or a legitimately supplied external wire; otherwise report the unsupported phase. No environment
admission or preserved-schema protection is relaxed.

### 运行命令与结果位置

以下命令在 ToolAgent 仓库根目录运行。

```bash
# 新建指定名称的生态；已有同名设计时只续建缺失成员。
python scripts/gen/run_ecogen.py --ecosystem CampusRooms

# 对已经建好的生态单独评分。
python scripts/gen/run_ecogen.py --ecosystem CampusRooms --grade
```

| 想查看的内容 | 默认位置 |
| --- | --- |
| Design 用的模板 / 该生态导出的接口文档 | `envs/interface/interface.md` / `envs/interface/<生态名>.md` |
| 实际生效的工作流、成员职责和当前评分记录 | `configs/ecosystem_config.json` 中的 `workflow`、`environments`、`workflow_grade` |
| 单个成员的实际实现和能力草图 | `envs_new/tools/<成员>.py`、`envs_new/sketches/<成员>.json`；注册信息见 `configs/environment_config.json` |
| 成员 Judge 的运行记录 | `envs_new/reports/environments/<成员>/<运行ID>/judge.json` |
| 这次生态构建的成员、尝试和结果 | `envs_new/reports/ecosystem/<生态名>/<构建ID>/build.json`；同目录有 `spec.json` 和本次 `interface.md` |
| 独立 Eco Grade 的结论与理由 | `envs_new/reports/ecosystem/<生态名>/<评分ID>/grade.json`，看 `requirements`、`tool_ledger`、`status` 和 `findings` |

独立构建命令完成后还可以单独运行 Grade。新工作流由维护者按失败报告修订成员后再评分。仍使用结构化 `handoffs` 的旧生态只按已发布的凭据复用，不再自动联测、扩员或 repair；它们的归档报告按当时的标准解读。

## Commands

Run from the repository root:

```bash
# Design an ecosystem and build its environments (configured in eco_gen / library / shared of run.yaml).
python scripts/gen/run_ecogen.py --config path/to/experiment.yaml

# Resume missing member builds, or create this exact ecosystem name.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity

# Reassess an existing ecosystem without extending or building it.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --grade
```

`run_ecogen` uses `eco_gen.count` (default `1`) from `run.yaml`; when `count > 1`, it
designs and builds sequentially and reports a failed batch if any ecosystem fails. Each
design sees the briefs already saved by earlier iterations. Member builds retain their
configured `eco_gen.concurrency` and share the generator's `max_concurrent_agent_runs`
gate; there is no second ecosystem worker pool or consecutive-failure breaker. Completed
results remain recorded if a later iteration is interrupted. Parallel workflow grade
workers are cancelled and drained before interrupted provenance is finalized. Saved
unfinished briefs reserve new member names; only admitted capabilities may be reused by another design.
Library scans run off the event loop. `--ecosystem NAME` loads its saved brief and
resumes missing builds by default; set `eco_gen.enable_envs_extension: true` in YAML
to opt into extension. Registered members must be loadable, lifecycle-compatible and
have readable capability sketches, using the same checks as binding. Broken members
are reported rather than rebuilt. The canonical configuration uses member concurrency 2,
a shared agent-run cap of 4 and one additional full EnvGen retry, without guidance.

`eco_gen.enable_envs_extension` (default `false`) lets the same Design agent assess
the saved `--ecosystem NAME` before construction. It returns only new `environments`
and their appended `workflow`, optionally appended `facts` and new-member
`research_guidance`; `{"environments": {}}` means no extension. Full-design packets
and existing-member rewrites are rejected. The host preserves the saved core and
retains its grade on no-op; an actual addition invalidates the previous workflow grade.

### Member builds and legacy definitions

New and extended ecosystems use the Markdown workflow guide. Existing workflow cores,
member responsibilities, opening facts and opening time stay fixed; extensions append
the added members' contributions. Missing members use ordinary EnvGen construction;
registered members are reused rather than silently repaired. Task generation grades the
final workflow before Plan and Seed when its current source-bound grade is unavailable.

Legacy ecosystems with structured `handoffs` remain readable and selectable under their
published source-bound receipts. They are not extended or re-audited by this workflow-only
generation path. Their historical artifacts are not evidence that the current workflow
grader or an automatic repair command supports those definitions.


`max_env_retries` counts additional full EnvGen attempts: 1 means at most two attempts
per missing member; 0 disables retries. Exceptions, no admitted result, and unexpected
names are failures, and the build report records EnvGen's reason. Every attempt uses a
fresh EnvGen with the same expected name, ecosystem brief and guidance. Within a
member build, a retry drafts from the previous Research when it yielded a valid
sketch or when the provider interrupted Draft after Research completed all required
sections. The retry retains the report's offline provenance. Other failures before
a valid sketch restart Research. An explicit unresolved contract conflict
stops that member's attempts and is retained in the build report; an unchanged brief
is not retried as if the conflict were a transient generation error. Cancellation propagates.
A member that still fails makes the ecosystem build fail. The complete proposed brief
and admitted members are retained: rerunning with `--ecosystem NAME` retries only the
missing members, without redesigning the ecosystem or discarding completed work.

Without guidance, design picks a setting in a domain no existing ecosystem covers. Design
sees a catalog capped at 12,000 characters from the current ecosystem registry:
keywords, place, members and workflow shapes, with aggregate cues when details exceed
the cap. Full-catalog name collision validation still applies. A
design that adopts more than `max(2, members // 3)` members of one existing ecosystem is
rejected and redesigned. The brief's `facts` (place, IANA time zone, dates, currency)
reach every member build.

Design may also return an optional `research_guidance` map. Keys are exact member
names; values are non-empty source targets and research questions. For example:

```json
{"research_guidance": {"SalesWorkspace": "Inspect AutomationBench's Salesforce state models, tool implementations and tests for lead conversion, opportunity updates and readback; identify simulator-local adaptations."}}
```

The map is validated and saved with the brief, so resume and member retries retain
the same targets. Each missing member receives only its own entry, appended to any
`research_guidance` in the EnvGen YAML. Existing member implementations are not rebuilt.
Extensions preserve saved targets and may add targets for added members. Binding keeps
existing targets. This is research metadata, not a verified API specification or permission
to alter fixed shared contracts. Research distinguishes simulator behavior from vendor guarantees and
passes its findings to Draft in the ordinary report; raw source-search instructions
are not added to Draft/Code/Judge prompts.

Put the direction in `eco_gen.ecosystem_guidance` in a copy of `configs/gen/run.yaml`,
then select that file with `--config`:

```yaml
eco_gen:
  ecosystem_guidance: >-
    Explore a concrete B2B sales and customer-operations setting. AutomationBench
    (https://github.com/zapier/AutomationBench) is one optional reference. Choose the
    institutions, members, workflows and sources that best fit; Research may
    independently search and compare other primary sources.
```

```bash
python scripts/gen/run_ecogen.py --config path/to/experiment.yaml --ecosystem CedarSales
```

Suggested complementary directions are sales/customer operations, customer support and
engineering, digital marketing, recruiting/employee lifecycle, company finance, and
internal project/vendor operations. Start from their business needs and existing-library
gaps. Design chooses the concrete setting, members and useful workflows; any per-member
research guidance suggests sources and questions while preserving Research's freedom
to search and choose better evidence. Design also has search/extract when web tools
are configured, alongside read_sketch for existing capabilities. AutomationBench is a reference, with copying or
reproducing a specific application required only by an explicit user instruction.

New designs specify a timezone-aware `initial_time`: each member's default `current_time`
must represent that instant, with opening fixtures and deadlines aligned to it. Equivalent
offsets are accepted. A mismatch is repaired during member construction before Judge;
incompatible reused members are rejected. Legacy briefs without this field remain valid.
EnvGen's stage-output retries and Code/Judge iterations remain separate budgets.

The workflow guide, member responsibilities and shared opening facts reach each member
author. Explicit user requirements and admitted-member contracts stay fixed. Research
distinguishes grounded behavior from proposed examples; an unresolved material conflict
stops the build rather than authorizing an unreviewed shared-contract change.

ScenGen passes the setting's facts, member responsibilities and workflow guide directly to Seed, so
re-authored worlds receive the actual handoff/authority contract instead of only role summaries. Seed
uses the scenario phase time; the ecosystem's default opening instant does not override the lifecycle
clock. The context is not a new semantic verifier or evidence that a historical case has been repaired.

Binding existing members validates any proposed shared opening instant against their
actual defaults. If a saved setting or opening instant changes during matching, the
stale proposal is discarded instead of merged into the changed setting.

A new ecosystem's brief is saved before construction. Late ecosystem/member-name
reservations are fed back through the existing bounded Design corrections, without
holding registry locks across model calls or replacing the concurrent owner's brief.
If builds fail, rerun with the name printed in the logs or listed in the registry.
Already registered members are reused.
Build reports record each member's attempts under
`<library>/reports/ecosystem/<name>/<operation_id>/build.json`.
If publication succeeded before a logging error, EcoGen verifies and reuses the
registered member. Cancellation stops sibling builds and waits for started registry
transactions to settle before returning.
The shared registry and authored workflow document publish in the same recoverable
library transaction; a document-write failure cannot leave a new brief paired with an old guide.

## Independent grading

`--grade` processes every saved workflow ecosystem by default; `--ecosystem NAME` limits
it to one. `eco_gen.concurrency` in YAML bounds whole-ecosystem grade workers. Grading
ignores `enable_envs_extension`: no Design, member build or member code changes occur.
`await gen.grade(name="HarborCloud")` returns the same structured report as the CLI.
An explicit grade always reassesses the current snapshot, even with a passing receipt.
There is no static member-rubric stage or legacy handoff audit in this operation.

Grading freezes the shared brief, member registry entries, source bytes and exported
workflow document. It verifies the registered member hashes and shared opening time,
then runs the workflow through native public tools in isolated member worlds. The agent
assesses each stated requirement; the host checks cited execution evidence, cross-member
participation and actual state changes. Missing members or source/document drift leave
the assessment incomplete rather than constructing or repairing an environment.
At least one main requirement must be demonstrated. An optional branch with missing evidence
is retained as a warning; a reproduced contradiction fails the assessment even if optional.

Reports are written as `<library>/reports/ecosystem/<name>/<operation_id>/grade.json`.
They retain requirement verdicts, source/contract hashes, findings and the public-call
`tool_ledger`. Results are `passed`, `failed` for demonstrated defects, or `incomplete`
for unavailable evidence, provider failures or concurrent edits. CLI exit codes are
0, 1 and 2 respectively; batch grading returns 2 if any result is incomplete, otherwise
1 if any result failed. This is bounded workflow assessment, not exhaustive correctness proof.

A passed or failed assessment publishes its current-source `workflow_grade` receipt
only after rechecking the captured snapshot under library/ecosystem locks. An incomplete
assessment retains diagnostics without issuing a current-source receipt. Environment
source, sketches and admission metadata are never rewritten. Task generation reuses a
passing receipt only when its workflow fingerprint and member hashes still match. Preparation also
requires the selected/extended spec to match the saved contract: an old smaller ecosystem cannot
certify a newly added member, including when another publication changed the registry before admission.


## Binding

Binding derives unbound environments from the current environment and ecosystem
registries. It skips environments already covered by a usable ecosystem.

For each unbound environment, match against existing settings with capacity and no
structured handoffs; a match may add that environment to several ecosystems. Preserve
existing responsibilities. Already-bound members of validated handoff ecosystems stay
bound. Automatic binding preserves those ecosystems' membership and execution receipts.
When no setting fits, plan descriptive ecosystems for all unmatched environments together,
reusing admitted environments when useful. Binding cannot introduce new handoffs or
execution receipts: unvalidated wire proposals are rejected before the registry write.
Use ecosystem design/build for new contracts. A one-member setting is permitted when
there is no natural companion.

There is no ecosystem maintenance queue, threshold, or flush operation. Registry commits
make completed bindings resumable. A failed model operation raises and writes a binding report; rerunning
discovers the still-unbound environments. Atomic writes and the ecosystem registry lock
protect registry updates. Reports live in `log_v5/EcoGen/bindings_*.json`.

The shared environment library retains its automatic transaction rollback receipt.
EcoGen recovers interrupted publications before admitting or reusing members; this
receipt does not track binding work.

Only loadable, lifecycle-compatible environments with readable sketches participate.
The binding CLI processes admitted environments, reports excluded ones, and exits with
an error if exclusions remain. It never creates environment implementations.

## Configuration and API

Settings live in the `eco_gen`, `library`, and `shared` sections of
[run.yaml](../../../configs/gen/run.yaml). `agent_settings.ecosystem` controls the
design, matching and binding agents; `agent_settings.grade` independently controls
native public-tool workflow assessment. No member-rubric or repair agent runs through
this API. Environment settings and shared library paths come from the same YAML
file (or `eco_gen.env_gen_config_path` when pointing to a separate file). Explicit
`eco_gen` paths override `library` paths when both are set.

`run_gen.py --config PATH` selects one unified YAML file across generation, extension,
evolution, and post-evolution binding.
An explicit `eco_gen.env_gen_config_path` still selects the member-builder settings;
the runner's resolved library bindings take precedence over paths in that member file.

All model, sampling, cap, timeout, retry, `max_concurrent_agent_runs`, `disable_web_tools`,
and `run_id` settings are configured under `shared` (or `eco_gen` / `env_gen`) in
`run.yaml` and propagate to nested EnvGen member builders. `eco_gen.concurrency`
bounds parallel member builds or standalone workflow grade workers,
independent of `shared.max_concurrent_agent_runs`. Provider keys, concrete model
identifiers and base URLs remain in `.env`. Member identity and opening time are derived
build bindings supplied by builders, not user YAML fields. Build guidance/retries are
only consumed when construction runs; selection/binding do not implement missing members.

| Setting | Meaning |
|---|---|
| `ecosystem_guidance` | Short description of the desired shared setting |
| `environment_guidance` | Short description applied to member construction; omitted values inherit `env_gen` |
| `enable_envs_extension` | Let Design optionally add members to a saved named ecosystem; default false |
| `max_env_retries` | Additional attempts per missing environment; default 1 |
| `concurrency` | Parallel member builds; default 2 |
| `count` | Sequential ecosystems to build in `run_ecogen.py`; default 1 |
| `max_concurrent_agent_runs` | Shared agent-run gate in `shared`; default 4, independent of member parallelism |
| `max_ecosystem_envs` | Maximum members per ecosystem; default 16 |
| `environment_config_path` | Canonical environment registry in `library` |
| `ecosystem_config_path` | Ecosystem briefs and membership in `library` |
| `env_gen_config_path` | EnvGen configuration used for member builds (defaults to the loaded `run.yaml`) |

The only `run_ecogen.py` flags are `--config PATH`, `--ecosystem NAME` and `--grade`.
Guidance, count, concurrency, retries and extension settings stay in YAML.
`--ecosystem` and `--grade` require `eco_gen.count: 1`; no repair mode is available.

```python
from src.gen import Gen
from src.gen.eco_gen import EcoGen, EcoGenConfig

config = Gen.load_config(EcoGenConfig, "configs/gen/run.yaml",
                         ecosystem_guidance="A university community")
gen = EcoGen(config)
ecosystem = await gen.gen()                    # Design and build
config.enable_envs_extension = False
ecosystem = await gen.gen(name=ecosystem["name"])  # Resume missing builds
config.enable_envs_extension = True
ecosystem = await gen.gen(name=ecosystem["name"])  # Optionally extend, then build/validate
report = await gen.bind()                      # Bind unbound admitted environments
report = await gen.grade(name=ecosystem["name"]) # Fresh assessment, no design/build
```

The registry contract is `description`, `keywords`, optional `facts` and `initial_time`, and an
`environments` mapping of names to responsibilities. Membership may overlap and does not imply
shared state, automatic API integration, or authorization to use every member.
ScenGen selection makes no model requests and never implicitly builds environments.

