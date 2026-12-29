# EcoGen

See the [shared artifact layout](../README.md#environment-library-artifacts) for
storage paths and legacy compatibility.

EcoGen owns ecosystem design, member construction, binding, and selection. It uses
EnvGen to implement missing environments. ScenGen calls `EcoGen.select()` to select
an available ecosystem before Plan → Seed → QueryGen.

## Workflow for new ecosystems

Design writes the main business workflow using the [English template](templates/interface.md). It names who supplies a fact, who acts on it and where the outcome can be observed. Document essential anti-shortcut rules under `Mandatory guardrails` and separate optional branches. The registry stores the Markdown in `workflow` and exports it to `envs_verified/interface/<ecosystem>.md`. Each member's author receives the shared guide and its own role. [Room booking example](templates/examples/room-booking.md)

Run `python scripts/gen/run_ecogen.py --ecosystem NAME --grade` to grade the published version independently. The judge uses public tools to assess the main workflow and stated guardrails. The host requires cross-member participation and a demonstrated state change; business meaning and requirement coverage remain the agent's judgment, not universal correctness proof. A current failed or incomplete grade stops task generation. New workflows require explicit maintenance and regrading; older structured-handoff definitions retain their existing automatic repair path.

## 生成与评分流程图

这三张图描述注册表中带有 `workflow` 的生态。以图书馆和博物馆合办展览为例，Design 先约定“图书馆核实署名，策展人采用核实结果，编辑发布展签”。每个成员负责实现自己的公开工具。成员 Judge 运行一个成员的代码；Eco Grade 让 agent 实际操作这些成员，并逐项判断业务要求是否达成。

每个块第一行写该步的动作，第二行标出实现它的 Python 文件和函数。两个启动脚本在 `scripts/gen/`，`eco_gen/`、`env_gen/`、`scen_gen/` 和 `rubrics.py` 在 `src/gen/`，自测工具在 `src/utils/agent_tools.py`。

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

- **Design 生成什么。** 模板是 `src/gen/eco_gen/templates/interface.md`。Design 在一次设计回答里先写英文业务流程，再写成员之间要传的事实、谁负责处理，以及哪里能看到结果。程序把正文存进 `configs/ecosystem_config.json` 的 `workflow` 字段，按默认配置导出 `envs_verified/interface/<生态名>.md`。各阶段实际使用注册表中的正文；单独编辑导出文件不会传给后续 agent。[模板](templates/interface.md) · [设计与保存](./__init__.py#L158)
- **怎么复用和并行。** EcoGen 给每个新成员相同的工作流与开局设定，再指出该成员的名字和职责。当前默认同时构建两个缺失成员，每个成员首次尝试失败后最多再试一次。指定已有生态时可用 `--no-enable-envs-extension` 直接续建。扩员成功后发布更新的设计和文档，新组合需重新取得 Grade。[成员构建](./__init__.py#L1033) · [配置](../../../configs/gen/gen.yaml)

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
    Batch["出题前检查本版成绩<br/>run_gen.py · require_workflow_grade"] -->|缺少或过期| Freeze
    Batch -->|本版已通过| Tasks
    Batch -->|本版已失败| Stop
    Freeze["固定工作流和全部成员源码<br/>grade.py · _capture"] --> Clock["核对已发布的开局时间<br/>grade.py · grade"]
    Clock -->|一致| Run["agent 读文档并操作公开工具<br/>workflow_grade.py · assess_workflow"]
    Clock -->|不一致| Stop
    Run --> Ledger["记录实参、返回和状态变化<br/>workflow_runner.py · WorkflowRunner.call"]
    Ledger --> Decide["核对判词、参与成员和实际写入<br/>workflow_grade.py · _finish"]
    Decide -->|passed| Tasks["进入 Plan 和 Seed<br/>run_gen.py · _generate"]
    Decide -->|failed 或 incomplete| Stop["停止本批，保留原环境和报告<br/>run_gen.py · require_workflow_grade"]
```

Grade 的总项为 `collaboration`。举例来说，审核返回 `fail`，登记端接受 `no`。agent 应自主传递相同业务事实，在接收方写入并独立读回。宿主核对同一场景的实际状态变化和调用顺序，两套参数及取值可以不同。两端各读一次无法获得训练准入。

`grade.json` 的 `requirements` 保留业务判词和公开调用 E ID，`tool_ledger` 保留真实实参、结果与状态变化。`optional` 必须是布尔值；未验证的必要结果使评分 incomplete，实测矛盾使评分 failed。宿主检查跨成员参与和实际写入，业务含义与需求覆盖仍由 agent 判断。v8 将开局时间核对纳入评分，并使旧版成绩过期。[评分与证据校验](./workflow_grade.py) · [公开工具执行器](./workflow_runner.py)

### 运行命令与结果位置

以下命令在 ToolAgent 仓库根目录运行。

```bash
# 新建指定名称的生态；已有同名设计时只续建缺失成员。
python scripts/gen/run_ecogen.py --ecosystem CampusRooms --no-enable-envs-extension

# 对已经建好的生态单独评分。
python scripts/gen/run_ecogen.py --ecosystem CampusRooms --grade
```

| 想查看的内容 | 默认位置 |
| --- | --- |
| Design 用的模板 / 该生态导出的接口文档 | `src/gen/eco_gen/templates/interface.md` / `envs_verified/interface/<生态名>.md` |
| 实际生效的工作流、成员职责和当前评分记录 | `configs/ecosystem_config.json` 中的 `workflow`、`environments`、`workflow_grade` |
| 单个成员的实际实现和能力草图 | `envs_verified/tools/<成员>.py`、`envs_verified/sketches/<成员>.json`；注册信息见 `configs/environment_config.json` |
| 成员 Judge 的运行记录 | `envs_verified/reports/environments/<成员>/<运行ID>/judge.json` |
| 这次生态构建的成员、尝试和结果 | `envs_verified/reports/ecosystem/<生态名>/<构建ID>/build.json`；同目录有 `spec.json` 和本次 `interface.md` |
| 独立 Eco Grade 的结论与理由 | `envs_verified/reports/ecosystem/<生态名>/<评分ID>/grade.json`，看 `requirements`、`tool_ledger`、`status` 和 `findings` |

独立构建命令完成后还可以单独运行 Grade。新工作流目前由维护者按失败报告修订成员后再评分。仍使用结构化 `handoffs` 的旧生态沿用原来的联测、两级评分和自动 repair；它们的归档报告按当时的标准解读。

## Commands

Run from the repository root:

```bash
# Design one ecosystem and build its environments.
python scripts/gen/run_ecogen.py \
  --ecosystem-guidance "A university and its regular partner institutions" \
  --environment-guidance "Keep each department's records and permissions separate"

# Resume missing member builds, or create this exact ecosystem name.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --no-enable-envs-extension --max-env-retries 1

# Let Design optionally add systems that close gaps in a saved ecosystem's workflow.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --enable-envs-extension

# Design several ecosystems sequentially; a failed one does not stop the rest.
python scripts/gen/run_ecogen.py --count 20

# Reassess an existing ecosystem without extending or building it.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --grade

# Bind all currently unbound environments; create settings for those that do not fit.
python scripts/gen/bind_eco_env.py

# Limit binding to selected environments.
python scripts/gen/bind_eco_env.py --environments PayrollDesk \
  --ecosystem-guidance "An employer and its regular service partners"
```

`run_ecogen` creates one ecosystem by default; `--count N` designs and builds N
sequentially and reports a failed batch if any ecosystem fails. Each design sees the
briefs already saved by earlier iterations. Member builds retain their configured
concurrency and share the generator's request gate; there is no second ecosystem
worker pool or consecutive-failure breaker. Completed results remain recorded if a
later iteration is interrupted. Saved unfinished briefs reserve new member names;
only admitted capabilities may be reused by another design. Library scans run off
the event loop. The EnvGen config is read once per run. `--ecosystem NAME` loads its
saved brief and optionally extends it according to
`enable_envs_extension`. Registered members must be loadable, lifecycle-compatible and
have readable capability sketches, using the same checks as binding. Broken members
are reported rather than rebuilt. Missing members are built in parallel with
`concurrency` from configuration. The canonical configuration uses member concurrency 2,
a shared request cap of 4 and one additional full EnvGen retry, without guidance.

`--enable-envs-extension` (configuration: `enable_envs_extension`) lets
the same Design agent assess the saved `--ecosystem NAME` before construction. It may
add useful compatible members, or return the ecosystem unchanged; no addition is required.
The Python/API fallback is true when the option is omitted, but the shipped canonical
`configs/gen/gen.yaml` sets it to false; generation therefore requires the explicit flag
to enable extension unless another YAML overrides it.

### Existing ecosystems with structured handoffs

For these saved designs, each handoff has a `rules` field describing ownership,
receiver prerequisites and observable effects. The shared `acceptance_cases` contain
public tool calls and assertions for a normal outcome and an alternate branch.
Each build with handoffs or acceptance cases saves the full public `interface.md` beside `spec.json`.
Each member receives the same opening facts and dependency graph, its adjacent contracts,
and the public arguments and return paths it must support. Draft checks these names and paths.
For a new receiving contract, a public read example must show the original wire fields together
in one record. Code can then implement both the stored request and its business effect. The concrete test inputs and
expected values stay in the specification. From a fresh world, each case forwards
the producer's actual result to the receiver and checks a public readback where
the case exercises that transfer. Normal admission runs the declared cases and
published repair regressions before granting the native joint receipt. A failing
design case on an ordinary build ends that candidate's audit. A passing case whose
ledger covers all native handoffs can also supply a strict replay without a model.
Changing a declared case invalidates the existing receipt.

The saved name, existing responsibilities, opening instant and handoffs stay fixed.
Facts stay verbatim, with additional facts appended after a blank line. Added members
must connect to the existing workflow through declared handoffs. Admitted members are
reused, so new handoffs must fit their actual public APIs and wire formats.
Extension Design receives the admitted members' public schemas, exact default opening
worlds and source-bound audit examples, including legacy members whose saved brief has
no facts. Proposed wires from reused producers must match their passing audit's actual
output keys and payload_path before the expanded brief is saved or construction begins.
Extension is staged in a private library. The saved definition and its current native
receipt remain unchanged until the expanded scope passes full joint execution and
guarded group publication. Failure retains the candidate spec/build artifacts rather
than replacing a verified original. Exact-name generation reports the expansion failure;
it does not silently claim the original satisfied that request. Without a saved named ecosystem, generation
still designs a new ecosystem. `run_gen.py` also invokes this design/build flow for
a sampled reused ecosystem when extension is enabled; standalone ScenGen selection
and binding do not initiate extensions. Reuse weights usable ecosystems by their
current environment counts and chooses the target role uniformly, without attempt counts.
Concurrent changes to the saved brief cause the stale extension to be rejected.
If no member is missing and the saved handoff receipt still matches the unchanged
contract and every current source hash, resume keeps that receipt and does not
start another audit. A changed contract, missing member, or stale/failed receipt
still requires joint validation.
Readiness requires captured/on-disk source hashes to match each member's registered
`code_sha256`, not merely a previously passing receipt. ScenGen applies the same declared
source check before admitting a member to selection.
The quality report accepts `--interface-folder`; its workflow snapshot includes the same
exported interface file (or absent-file marker) as Grade, so current reports can be reused.
New members' sources and admission metadata also stay private until publication;
reused members are neither rewritten nor labeled as repairs. A confirmed contradiction
on an unchanged original handoff may invalidate its old native receipt; missing evidence
or a failure limited to added handoffs cannot do so.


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
New multi-member designs must be connected by declared handoffs, ignoring direction.
Shared theme or reference data alone is insufficient. Design feedback asks to remove
peripheral members before inventing extra transfers. This check does not apply to
historical registry entries or binding, and adds no member-count limit.

Design may also return an optional `research_guidance` map. Keys are exact member
names; values are non-empty source targets and research questions. For example:

```json
{"research_guidance": {"SalesWorkspace": "Inspect AutomationBench's Salesforce state models, tool implementations and tests for lead conversion, opportunity updates and readback; identify simulator-local adaptations."}}
```

The map is validated and saved with the brief, so resume and member retries retain
the same targets. Each missing member receives only its own entry, appended to any
`research_guidance` in the EnvGen YAML. Existing member implementations are not rebuilt.
Extensions preserve saved targets and may add targets for added members. Binding keeps
existing targets. This is research metadata, excluded from business handoff fingerprints
and runtime ecosystem rendering; changing a source suggestion alone does not invalidate
a handoff receipt. It is not a verified API specification or permission to alter fixed
shared contracts. Research distinguishes simulator behavior from vendor guarantees and
passes its findings to Draft in the ordinary report; raw source-search instructions
are not added to Draft/Code/Judge prompts.

Pass a name and direction through the existing command; no direction-specific YAML is needed:

```bash
python scripts/gen/run_ecogen.py \
  --ecosystem CedarSales \
  --ecosystem-guidance "Explore a concrete B2B sales and customer-operations setting. AutomationBench (https://github.com/zapier/AutomationBench) is one optional reference. Choose the institutions, members, workflows and sources that best fit; Research may independently search and compare other primary sources."
```

Suggested complementary directions are sales/customer operations, customer support and
engineering, digital marketing, recruiting/employee lifecycle, company finance, and
internal project/vendor operations. Start from their business needs and existing-library
gaps. Design chooses the concrete setting, members and useful workflows; any per-member
research guidance suggests sources and questions while preserving Research's freedom
to search and choose better evidence. Design also has search/extract when web tools
are configured, alongside read_sketch for existing capabilities. AutomationBench is a reference, with copying or
reproducing a specific application required only by an explicit user instruction.

New multi-member designs also provide `handoffs`: producer, recipient, producing and
receiving tool names, one complete literal `payload`, and `payload_path` (an object-key
array; `[]` means the producer's whole response). This defines the wire separately
from native response envelopes and local routing/audit metadata. A lookup with an explicit empty-result branch
can declare `no_transfer`, such as `{"status":"no_options","options":[],"offer_batch":null}`. The entire
response must match and the producer state must stay unchanged. Only an emitted wire can support a receipt. Corrections retain
source version and replacement identity in the same wire shape. Facts state what both
members must read identically: units, enums and null meaning; that version identity alone
orders records (unrelated measurement corrections retain the source-event time).
For each versioned wire, facts settle what the ID identifies, which wire identity fields
stay fixed under it, which corrections change it,
what the version counter orders and which prior ID/version a predecessor names.
Members follow the same native correction policy; preserving received IDs does not
imply one universal stable-ID revision model. Facts explain any supported composition
of reissue and later revision, without prescribing artificial correction fixtures.
Facts also name relevant stable shared parties, sites and lookup codes with their IDs
and names. The receiving
tool accepts every later producer record, including corrections, and obeys the declared duplicate policy without writing again; acknowledging a preloaded record is insufficient. Every new member
receives these requirements (`HANDOFF_BUILD_RULES`). Facts specify which example records
exist at `initial_time` and whether they have been sent. Existing records retain their
shared values, while unsent records are absent from recipients. Later wire examples do
not create completed opening events; source prerequisites and unfinished drafts may
exist, as may future schedules, deadlines and expiry dates. Research, Draft and Code
must not invent clock skew or future-event tolerances to process an example early.
For already shared opening records, facts define the complete wire values once per
business ID/version and identify their holders. Private state may differ. Fresh designs
prefer a coherent minimal opening while preserving required workflows and fixed facts;
only relevant stable references are seeded, and future business IDs do not become
closed lookup catalogs merely because they appear in a wire example.
Members count unique mandatory endpoint names and reserve six modest local tool slots
beyond them when that exceeds their configured Draft ceiling. Producer lifecycle versions
may exceed 1 at the first exported baseline; receivers preserve that source version and
distinguish local predecessors from earlier exported wires. Conserved releases cover the
remaining unreleased amount, and rejected emissions retain normal correction/re-emission.
Only status-conditional fields declared nullable may carry null; required-value branches
retain their business validation. These build rules do not certify every business branch.
Wrong identity or time entries need correction
or retirement/reissue; an unsent correction never requires dispatching known-wrong data.
Facts distinguish each response's own version from the upstream record/version it
authorizes, the receiver's own current prerequisites and the exact handoff or physical
event that changes ownership/custody. Peer-owned prerequisites use actually received
records; ongoing peer-currentness requires a declared update handoff. A promised post-send correction needs a native
peer path; otherwise its scope is an unsent draft or a Research-grounded terminal
outcome. A reservation does not establish physical completion.

After member admission, EcoGen retains the static check of actual producer wire shapes
from the latest passing, source-matched producer audits. Both member source hashes and
loadability remain required; producer inspection does not require a recipient's standalone
Judge ledger. Missing evidence proceeds to native execution, while wrong hashes and
observed incompatible wire types block. The joint smoke uses the configured ecosystem
model and shared request gate, bounded to `min(max_interaction_steps, max(40, 6 * handoffs))`
tool rounds. Members have separate worlds; the auditor prepares
legitimate local prerequisites through public APIs, including the receiver's own prior
request/order. An explicit shared-clock control permits real external time passage.
Its committed or rolled-back transitions also enter each member's execution ledger,
so later receipts retain state-hash continuity without treating clock controls as
business-tool evidence. Observed producer wire values are checked against the loaded
receiver's primitive JSON types/nullability; enum, format and business refusals stay
outside this check. Validation protocol 4 invalidates older handoff receipts.
There are no hidden world edits, fabricated peer payloads, field aliases or argument maps.

The source check scans all successful producing events rather than stopping at the
first mismatch. Each `conflicts` entry retains the producer ledger index, field,
actual value, receiver schema and business status. `observed_outputs` counts all
well-formed emitted wires, including incompatible ones; malformed wires remain
blockers. This lets a focused repair address all observed fields in one pass without
weakening type/nullability checks or adding a repair worker pool.

Each declared edge needs at least one fresh successful transfer. The controller links
an actual earlier producer output through the declared `payload_path` verbatim to a
fresh receiver state change, a nonmutating public read retaining every typed wire
value, and an exact repeat without writes in the original accepting state. New handoffs
declare `duplicate.mode` as `reject` or `return_existing`. The latter must return the same
nonempty stable identifier at `duplicate.receipt_path` as the first receipt; a public read
must expose that identifier with the retained wire record. Existing handoffs without a mode use `reject`.
The controller makes that exact repeat immediately after a fresh receipt, records the
native result, and never recursively probes it again. Public readback may follow other
writes through a continuous hash chain; an expiry refusal later cannot prove duplicate
safety. Only schema-declared date-time readbacks may normalize the same instant's offset
spelling. Source forwarding and exact-repeat arguments stay exact. Ordinary public
getter/list arguments are valid; they need not repeat wire field names. An already-held
opening duplicate is not fresh proof. Every additional observed mutating receipt also
needs a complete witness. Counts report both fresh and completed receipts.

Duplicate classification uses the shared state-continuous evidence scanner, not an
unbounded history of matching arguments. A legitimate native state change can permit
the same wire to be received again; its new receipt still needs readback and duplicate
proof. No-op acknowledgments, crashes, partial writes and incompatible observed wire
types cannot be hidden by earlier successful witnesses. Controller-blocked fabricated
calls never establish native duplicate safety.

Where correction or withdrawal is promised, the auditor exercises that real path and
checks that the old contribution is no longer actionable. Unresolved business blockers
prevent success even when mechanical receipt evidence is complete. The auditor must
read the last tool results and give a later tool-free final assessment. Complete evidence
on the last tool round gets one bounded assessment outside that tool budget. This is a
bounded joint smoke, not certification of every business rule
or arrival order. Per-member Judge supplies its own producing and receiving evidence.

Failure remains in the operation's `build.json` and prevents `Ecosystem ready`; admitted members stay
saved. A controller-owned `handoff_validation` receipt binds protocol version 4, shared
scope/facts/wire and the actually loaded member source hashes. It remains necessary for
model-free selection across runs; no receipt counts or duplicate derived closure state
are persisted in the registry. Existing fully evidenced two-transfer audits remain valid.
Pending, failed, stale or older-protocol receipts are unavailable to ScenGen selection
and binding. Models cannot issue passing receipts. Briefs without `handoffs` remain
valid descriptive memberships and retain their existing admission policy.
New designs also specify a timezone-aware `initial_time`:
each member's default `current_time` must represent that instant, with opening fixtures
and deadlines aligned to it. Equivalent offsets are accepted. A mismatch is repaired
before Judge; incompatible reused members are rejected before saving the proposal.
Legacy briefs without this field remain valid. EnvGen's stage output retries and
code/Judge iterations remain separate budgets.
Design labels explicit user requirements and admitted-member contracts as fixed.
Model-proposed examples remain subject to Research feasibility checks; prefer an
unfinished opening handoff over prescribing an unsupported future approval.
Uninstantiated future business IDs, quantities and times are illustrative unless fixed
by user requirements, admitted contracts or opening facts. Use feasible fresh cases with
the same wire structure, types, protocol tags, units/enums, fixed references and business
meaning; preserve declared identity/correction rules and actual transferred values.
Material fixed-contract changes still require a shared brief update. Never weaken
grounded rules to reproduce an impossible future example. Member Research remains
independent; the pipeline does not yet exchange peer reports or settle their joint
unknowns automatically.
ScenGen also passes the setting's facts and member responsibilities directly to Seed,
so re-authored worlds preserve relevant shared formats and source values. Seed uses
the scenario phase time and includes the literal example only when relevant; the
ecosystem's default opening instant does not override the lifecycle clock.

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
Descriptive ecosystems without handoffs require source-bound member loadability,
authoring and opening-clock preflight, not an empty joint-agent workflow. Recovery
case reports cannot issue a full native certificate, even when their last case happens
to cover every edge; published cases must pass on the exact audited source hashes.

For a wire that carries an explicitly irreversible state on the same record, declare
`terminal_replay` on its handoff. For example, a shop feed may use
`{"field":"status","value":"closed","read_tool":"get_menu","read_args":{"shop_id":"shop_id"},"read_path":["shop","status"]}`.
The audit requires a genuine earlier and terminal receipt for the same identity. On a private copy of the
recipient it reads current state, replays the earlier payload, and reads again. Both reads must show the
terminal value. The recipient can retain historical messages. Adding this clause expires the old receipt
for that ecosystem. Existing contracts without the clause keep their original receipt requirements.

## Independent grading

New designs use the [workflow collaboration review](#workflow-for-new-ecosystems). The two-level rubrics below apply to existing definitions without a workflow guide.

`--grade` processes every existing ecosystem by default; `--ecosystem NAME` limits it
to one. `--concurrency` bounds whole ecosystem operations. It ignores
`enable_envs_extension`: no Design, member build, or member code changes occur.
`await gen.grade(name="HarborCloud")` returns the same structured report as the CLI.
An explicit grade always reassesses the current snapshot, even with a passing receipt.
Normal generation retains its existing receipt cache.

Grading freezes the shared brief, member registry entries, source bytes, sketches and
admission metadata. Each member receives an LLM source judgment against four fixed
rubrics: contract, workflow, integrity and usability. One high-level LLM judgment
assesses ecosystem handoffs, workflow and consistency. Judges have no tools and never
claim execution. Exact-source, exact-contract member grades from standalone maintenance
can be reused; changed members are regraded. Member assessments see the same shared
rules as the ecosystem assessment. Changing a shared rule invalidates member grades that used it.

Reports are written as `<library>/reports/ecosystem/<name>/<operation_id>/grade.json`. They
include hashes, per-rubric verdicts, member grades and source-grounded findings.
Results are `passed`, `failed` for definite source defects, or `incomplete` for unavailable
evidence, provider failures, unassessed rubrics or concurrent edits. Single-ecosystem
CLI exit codes are 0, 1 and 2 respectively. Batch commands return 0 when every result
passes and 1 otherwise; each report retains its own status. Grading is bounded source assessment, not exhaustive
execution coverage. Native generation admission remains separate.

Grading rechecks the captured brief, registry and metadata under library/ecosystem
locks, but writes diagnostics only. A passing static assessment cannot grant selection;
a failed or incomplete assessment cannot erase an unchanged valid native certificate.
Environment source, sketches and admission metadata are never rewritten. Recover
interrupted library publications through the existing library entry points before grading.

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

Settings live in [configs/gen/gen.yaml](../../../configs/gen/gen.yaml) under `eco_gen`, sharing model and
transport defaults from `shared` and library paths from `library`. `agent_settings.ecosystem` controls the design,
matching, binding and repair agents; `agent_settings.grade` independently controls fresh
member and joint rubric judgments. Frozen member files do not replace EcoGen's grade
model, effort or token settings. No model or retry budget is increased by this separation.
Environment settings and default library paths also come from
[configs/gen/gen.yaml](../../../configs/gen/gen.yaml); `--env-config` selects another file.
Explicit EcoGen registry/sketch paths override the corresponding EnvGen paths.

`run_gen.py --env-config` selects the same library across generation and evolution;
`--eco-config` selects EcoGen settings for creation and post-evolution binding.
The binding command also accepts `--env-config`.

| Setting | Meaning |
|---|---|
| `ecosystem_guidance` | Short description of the desired shared setting |
| `environment_guidance` | Short description applied to member construction; omitted values inherit EnvGen config |
| `enable_envs_extension` | Let Design optionally add members to a saved named ecosystem; Python/API fallback true, canonical `configs/gen/gen.yaml` default false |
| `max_env_retries` | Additional attempts per missing environment; shipped YAML: 1 |
| `concurrency` | Parallel member builds; shipped YAML: 2 |
| `max_concurrent_agent_runs` | Shared agent-run limit for EcoGen and its builders; shared YAML: 4 |
| `max_ecosystem_envs` | Maximum members per ecosystem; default 16 |
| `environment_config_path` | Canonical environment registry |
| `ecosystem_config_path` | Ecosystem briefs and membership |
| `env_gen_config_path` | EnvGen configuration used for member builds |

```python
from src.gen import Gen
from src.gen.eco_gen import EcoGen, EcoGenConfig

config = Gen.load_config(EcoGenConfig, "configs/gen/gen.yaml",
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

## Repair an existing ecosystem

For Markdown workflows, an independently reproduced failure localized to one or two members goes to their CodeAgent with the relevant real calls. Each candidate must pass the ecosystem grade and the original-case replay before publication. The same original design and sources share a two-round repair budget across retries. Unlocalized findings and incomplete grades stay available for review. Structured-handoff repairs use the established planner and case-based validation; the case and contract-update options below apply to those definitions.

```bash
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair --dry-run
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair --repair-cases cases.json
# Only when shared facts/wires themselves need a scoped correction:
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair --allow-contract-update

# Grade or repair every ecosystem in envs_verified, with three parallel workers.
python scripts/gen/run_ecogen.py --grade --concurrency 3
python scripts/gen/run_ecogen.py --repair --concurrency 3
```

API: `await gen.repair(name="UniversityCommunity", dry_run=True, allow_contract_update=False)`.
Grade and repair are mutually exclusive and never run Design/extension. Without
`--ecosystem`, they process every registered ecosystem; a name limits maintenance to
that ecosystem. `--dry-run` and `--allow-contract-update` are repair-only flags.
Use the existing configuration; no additional launch YAML is needed.

`--repair-cases` accepts a JSON array of public-call cases for one ecosystem. Mark a
known-good assertion in each case with `"preserve": true` and forward actual producer
outputs to receivers with `$result`. Repair replays the cases on the registered source.
A new reproducer must fail while its controls pass. After independent review and publication,
the same cases join the permanent regression suite. The Python API accepts them as `cases=[...]`.
An explicit error assertion can exercise a malformed wire in the real receiving member.
It must return a native refusal without writing state. Positive transfers still require an actual producer.

With `--allow-contract-update`, a witnessed group repair can also correct a member's
Draft description of a shared operation. Each edit replaces an exact clause in that tool's
`behavior` or a named entity field's description, quotes the existing shared rule, and requires a public regression for the tool.
When only a peer's text changes, that member keeps its source, and its next grade uses the amended Draft.

Repair captures a private source/metadata/research snapshot and obtains fresh source-bound
native evidence first (strict replay where reusable, otherwise joint execution). An exact
native business blocker or observed source/wire conflict is directly actionable without
the N-member plus ecosystem static rubric calls. A matching saved two-level grade supplies the baseline diagnosis; concrete failed findings on the same
snapshot still require correction even when a later grade passes. With no reusable diagnosis or actionable
native evidence, repair runs the two-level grade; `--grade` remains an
independent explicit diagnostic. Missing members first use ordinary private EnvGen
construction; their admitted source becomes an authoritative private revision baseline,
never a revision of nonexistent live source.
Every failed local and ecosystem finding remains an original repair obligation, with its
rubric ID, finding ID, scope and evidence carried into planning, affected EnvGen revision
feedback, executable witnesses and independent final review. Related findings may share
one root-cause revision and witness, but every failed finding must be covered. A passing
native smoke cannot make a rubric-failing ecosystem ready unchanged.
Native-first repair carries its concrete finding, source checks and native checks into the
same witnessed planning/revision/review path. In the static fallback, source-bound native
blockers supplement the rubric diagnosis. Historical business blockers still require
explicit public recovery regressions.
Missing native evidence triggers strict replay or fresh joint execution, not speculative
Code. Evidence-only repairs preserve source bytes. Unassessed rubrics and incomplete rubric
findings are recorded in the diagnosis but are never obligations: repair proceeds on the
concrete failed findings. A grade that is neither passed nor failed, or that has no failed
finding and no complete ecosystem rubric verdict, authorizes neither source edits nor
publication. This run's own baseline audit never counts as a historical blocker. Captured
source, research and contract changes invalidate the diagnosis right after grading and at
final guarded publication.

For implementation defects, a planner proposes exact AST bindings and baseline-bound
JSON schema exceptions. Plan validation and baseline public-witness feedback share the
existing bounded output-correction loop before Code runs. Planner context contains exact
defect bindings rather than an arbitrary source prefix, alongside signatures, schema,
opening and relevant research. Every failed finding needs a witnessed correction; an
evidence-only/no-change plan cannot discharge failed source-rubric obligations.
Intended correction assertions must fail on baseline; normal preservation assertions
must already pass. Separate preservation-only control cases are allowed and must pass
native execution completely; controls alone cannot authorize a source change. Planner
context includes the actual audit clock schema: `advance_ecosystem_time` takes an
absolute timezone-aware `new_time`, not a duration in seconds. Requiredness/defaults
stay fixed for nullable repairs.
Existing opening facts stay fixed except explicitly reviewed authoritative reference
ID alignment; an approved contract addition may introduce empty state, never fabricated
operational events. Code candidates receive EnvGen's exact-scope, deterministic, authoring,
schema and admission checks (pre-existing baseline check findings do not block a scoped
revision), host authoring/opening checks, required correction/preservation regressions
before complete native joint verification, and one independently blocking final diff/dependency review.
For an unchanged contract, the candidate first reexecutes the previous published joint trajectory
from a clean world. It checks every return, state transition and handoff on the new source.
A native violation blocks publication. Missing coverage or trajectory drift triggers fresh exploration.
If the review finds a regression, a subsequent repair on the same source and specifications receives its
feedback. When that repair retains the previous cases and edit scope, Code can continue its private draft.
All checks still compare the complete candidate with the registered version.
The review
must return an evidence-bound passed resolution for every original failed finding ID;
an omitted, failed or uncertain resolution blocks publication even when native execution
passes. Partial regression success cannot certify the full promised scope. The final
review assesses the actual diff against the original obligations, not a redundant blind
whole-file candidate grade. Review context includes current resolved native calls and
assertion observations, not just earlier plan commentary. Static `needs_evidence` source
checks do not override complete current-source producer/receipt/readback/duplicate proof;
neither they nor a source grade replace the full native and recovery gates.
Public readbacks may carry nested local view metadata. Certification still requires
every original wire field and value, exact array length and order, a nonmutating read
and the declared repeat result in the original accepting state.
The plan and witnesses are not rewritten in response to a failing candidate.
Changed members also replay every persisted member-local witness from their captured
`evolution/<Member>.json` history through the standard environment preservation validator,
using the baseline's canonical opening. A fresh handoff audit cannot replace those obligations.

Missing members use normal EnvGen admission entirely in the private library, reusing
saved research when available. Prior `contract_conflict` attempts receive focused
triage; local handoff endpoints are not a local-tool allowlist. A genuine shared
contract change produces `contract_update_required` with `plan.json` unless
`--allow-contract-update` was supplied. Such changes are limited to facts/handoffs and
retain members, responsibilities, clocks, existing edges and wire fields. Missing-member
triage may only return such a contract delta. Preservation review and whole-group verification remain
mandatory. Missing members and changed existing members are published together, never
one at a time to the live library.

Exact JSON deltas may append one list entry at its current length with
`before_present: false`; skipped indices, deletion and overlapping paths remain refused.
Public-contract normalization strips schema metadata, not business property names or
literal default/const/enum values; fields named `title`, `description` or `examples`
remain part of the protected interface.
An explicit contract repair may include a member's `authoring_delta` to replace only
an existing `collections/<path>/counter_prefix`. Seed/Advance/protected paths, collection
identity, counter ownership and every other allocation rule remain unchanged. The exact
prefix delta is validated before Code and again against the loaded candidate policy.

Publication checks all captured bytes/registry entries under library→ecosystem locks.
Source, sketches, current admissions, standard evolver `repair` revision history, ecosystem contract/receipt,
regression suite and publication report share the crash-recoverable library commit.
Other currently verified structured ecosystems sharing changed members are captured and
validated in private worlds before publication. Strict replay reuses source-bound native
evidence where possible; divergence requires fresh execution. Missing/broken consumer
proof withholds publication rather than silently invalidating a working consumer.
Sources and successful consumer receipts publish together; concurrent peer or dependency
changes reject the stale edit. Unbound members add no consumer audit cost. The ecosystem
registry must be inside the library or share the environment registry directory for rollback.
An interrupted group publication is restored with both locks in the same order.
Every shared promise map is frozen and rechecked, including descriptive scopes and an
initially empty dependency map. Descriptive scopes add no native audit cost, but their
facts/responsibilities cannot change or appear behind the reviewed candidate.

The operation report is `reports/ecosystem/<name>/<operation_id>/repair.json`.
`status` is `passed`, `failed` or `incomplete`; `outcome` distinguishes `published`,
`dry_run`, `contract_update_required`, `candidate_rejected`, `incomplete`, `evidence_incomplete`,
`stale_snapshot`, `refused`, `error` and `cancelled`. It links native baseline/candidate
audits, regressions, consumer validation, reviews, retained diffs and raw agent logs.
Unknown aggregate model usage is null rather than an understated count.
Incomplete evidence/review remains `incomplete`, not a demonstrated candidate defect.
A dry run adds diagnostics/candidates but changes no
current library source, metadata or receipt. Successful recovery cases are
published once as `regression_suite.json` and rerun by subsequent repair operations,
even after a source revision; green edges alone cannot supersede them.
Native receipts retain an optional publication `artifact` reference. Published recovery
suites are discovered from that authority even when later standalone maintenance uses
a different diagnostic report folder; each receipt refresh republishes all retained cases
beside its native evidence. Legacy unreferenced suites are recovered within the library.
An explicit planner `blocked` outcome preserves its reason without requesting Code or
requiring execution/publication witnesses.

This is bounded repair, not a guarantee that every historical ecosystem will become
usable in one run. Unreproduced defects, invalid witnesses, rejected review and failed
native candidate audits remain unpublished. Internal Code corrections use existing EnvGen
limits; a missing member uses `max_env_retries`. Live-library rollout and model costs
are separate from offline implementation verification.
