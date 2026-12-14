## 1. Direction
Build **ScadaBox** (`resource` domain), the telemetry and resource automation engineer's console for CAMPUS-ATX-01: a genuine in-memory virtual filesystem seeded with AMI/BESS/load telemetry, a real deterministic text-pipeline runner over that tree, content-hashed telemetry evidence capture, and permit-and-calculation-cited dispatch schedule staging for `DR-2026-0720-PEAK`.

## 2. Overview
No vendor product is being reproduced here, and this report does not pretend otherwise. ScadaBox is a **simulator-local** virtual filesystem plus a POSIX-subset command runner. What *is* source-verified is the semantics it must honour: the utility behaviour of `grep`, `wc`, `head`, `tail`, `sort` and `uniq` (IEEE Std 1003.1-2017 / POSIX.1, "Shell and Utilities"; GNU Coreutils manual for the GNU extensions actually relied on), CSV quoting (RFC 4180), JSON (RFC 8259) and JSON Lines one-object-per-line, unified diff hunk format (GNU diffutils `diff -u`), and SHA-256 as the content digest (FIPS 180-4). Everything else — directory names, fixture rows, record IDs, JSON envelopes, staging versioning and validation checklist — is a simulator adaptation and is labelled as such.

The one signed-in operator is the **telemetry and resource automation engineer**. Two connected workflows: (a) *evidence capture* — walk/grep/pipe the seeded workspace under `/telemetry/2026-07-20/CAMPUS-ATX-01/` to confirm opening campus load, `BESS-ATX-01` SoC 78.0% (6.24 MWh), the `GPU-POOL-B` and `DEPOT-EV-01` curtailable capacities and the absence of an inverter thermal derate, then record immutable readings bound to file hashes for PowerCalc; (b) *staging* — author/edit/diff a dispatch schedule file and stage it as a numbered, immutable version citing a live SwitchyardGate permit and a saved PowerCalc calculation version.

Scope excludes: settlement math (PowerCalc), permit grant/verification (SwitchyardGate), quota allocation and communications (FlexBroker), DR event lifecycle/digest (GridOpsHub). ScadaBox has no credential, login, session or impersonation surface, and `stage_dispatch_schedule` is explicitly **not** an authorization.

## 3. Entities

### 3.1 WorkspaceNode
A file or directory in the single in-memory tree. Operator-visible fields: `path` (absolute POSIX, normalized, case-sensitive, always under the workspace root), `node_type` (`file`|`directory`), `content` (UTF-8 text only; binary refused), `size_bytes`, `line_count`, `sha256` (lowercase hex, FIPS 180-4), `modified_at` (stored UTC, rendered `America/Chicago` on request), `format_class` (`csv`|`json`|`jsonl`|`markdown`|`text`|`directory`), `read_only`. Directories and files are the only node types; there are no symlinks, devices or executables. ID allocation, ordering metadata and the internal representation are Draft's choices.

### 3.2 Seeded telemetry fixture families
Four families exist as real files (schemas are simulator fixtures, modelled on real utility/AMI and DER conventions; ANSI C12.19 interval-data practice programmes interval length at 1/5/15/30/60 min, so 15-minute AMI intervals and 1-minute BESS snapshots are both legitimate):

- **AMI interval CSV** (`format_class=csv`, RFC 4180 quoting): columns `interval_start_local` (ISO 8601 with `-05:00`), `interval_start_utc` (trailing `Z`), `meter_id`, `interval_minutes`, `load_kw`, `energy_kwh`, `quality_flag`. 15-minute rows; decimals to 3 places; `quality_flag` closed set `V` (validated) / `E` (estimated) / `S` (substituted).
- **BESS state JSONL** (`format_class=jsonl`): one JSON object per 1-minute interval — `ts_utc`, `ts_local`, `site`, `asset_id`, `state_of_charge_pct` (1 dp), `energy_mwh` (3 dp), `available_discharge_mw`, `discharge_mw`, `inverter_temp_c`, `ambient_temp_c`, `availability` (`available`|`derated`|`offline`).
- **Inverter thermal CSV**: `ts_local`, `ts_utc`, `asset_id`, `inverter_id`, `winding_temp_c`, `derate_threshold_c`, `derate_mw`, `status`.
- **Curtailable load manifest JSON** (`format_class=json`): `resource_id`, `resource_class` (`gpu_batch_pool`|`ev_charger_bank`), `feeder_id`, `nameplate_kw`, `curtailable_kw`, `min_notice_minutes`, `max_curtail_duration_minutes`, `sla_class`, plus resource-specific counts (job count / charger & session counts).

Units are **as recorded in the file**; ScadaBox never converts them (that is PowerCalc's `convert_energy_units`).

### 3.3 DispatchScheduleDocument
The authored/staged schedule file content (JSON). Fields: `event_ref`, `campus_id`, `feeder_id`, `timezone`, `window_start_local`, `window_end_local`, `duration_hours`, `target_mwh`, `blocks[]` (`resource_id`, `resource_class`, `control_mode` ∈ `discharge`|`curtail`|`setpoint`, `setpoint_pct` (required only for `setpoint`), `block_start_local`, `block_end_local`, `dispatch_mw`, `energy_mwh`), `permit_ref`, `calculation_ref`, `cited_reading_ids[]`, `notes`. `total_mwh` and `total_avg_mw` are **derived** from blocks, never authored (3-decimal, 1-kWh tolerance).

### 3.4 TelemetryReading (evidence record)
`reading_id`, `event_ref`, `file_path`, `file_sha256_at_read`, `selector` (line number, JSONL line, or CSV row + column name), `field`, `value` (decimal or string, exactly as stored), `unit` (closed set), `observed_at` (taken from the row, not invented), `recorded_at`, `status` (`current`|`stale`|`retired`), `note`. Readings are ScadaBox-owned and are the handoff artifact to PowerCalc ("the engineer's recorded telemetry read … is handed to the analyst by event reference and file reference").

### 3.5 StagedScheduleVersion
`event_ref`, `version` (monotonic integer per event, from 1), `file_path`, `file_sha256`, `staged_at`, `status` (`current`|`superseded`), `permit_id`, `calculation_ref` (`calculation_id` + `version`), `cited_reading_ids[]`, `declared_total_mwh`, `declared_bess_mwh`, `checks[]` (named checks with pass/fail). Immutable once created; a later staging supersedes and retains it.

### 3.6 PermitCitation (peer-owned record, cited copy only)
`permit_id`, `issued_to` (e.g. `OPR-GRID-311`), `feeder_id`, `valid_from`, `valid_to`, `status` (`granted`|`extended`|`revoked`|`expired`), and `limits[]` (`resource_id`, `max_mw`, `max_mwh`). ScadaBox stores the citation copy inside each staged version and records `permit_verification: "asserted_by_caller"`. It is **not** the authority and cannot confirm SwitchyardGate clearance; it can only reject a citation that contradicts workspace limits or the fixed event facts.

### 3.7 PipelineRun (audit record)
`command_text`, parsed stages (command + options + operands), `target_paths[]`, `exit_status`, `stdout_bytes`, `output_line_count`, `truncated`, `executed_at`. Read-only by construction.

## 4. Tools (documented source semantics; local names/inputs are Draft's to finalise)

Read/inspect — POSIX-documented behaviour, no vendor endpoint:
- `list_directory(path, recursive=false)` — immediate children sorted by name in `LC_ALL=C` byte order; returns `name`, `node_type`, `size_bytes`, `modified_at`, `format_class`, `read_only`.
- `get_file_metadata(path)` — metadata of §3.1 plus, for CSV, the header column list and data-row count; for JSONL, the object count; for directories, `entry_count`. This is the discovery step that yields the `sha256` precondition used by the write tools.
- `find_files(pattern, path=root, format_class?, max_results=100)` — glob matching (`*`, `?`, `**`) only (POSIX pathname expansion, IEEE Std 1003.1-2017 "Pattern Matching Notation"); results sorted by path; no content search.
- `grep_files(pattern, path, ignore_case=false, fixed_string=false, max_results=50)` — recursive; POSIX `grep` selection rules (`-i`, `-v` analog `invert`, `-F`/BRE/ERE choice); returns `path:line_number:text` matches plus per-file counts; invalid pattern or missing path is an error, not an empty result.
- `read_file(path, offset_line=1, limit_lines=200)` — returns the exact byte content of the requested range, `total_lines`, `sha256`, `truncated`. Reading never alters the file.

Write/correct:
- `write_file(path, content, overwrite=false, expected_sha256?, create_dirs=false)` — refuses existing path without `overwrite=true` or a matching `expected_sha256`; refuses non-text content, content over 1 MiB, paths outside the workspace root, and overwriting seeded raw telemetry (§5 R3). New files inside raw directories are allowed so that fresh evidence can be added.
- `edit_file(path, old_text, new_text, occurrence="unique", expected_sha256?)` — exact-match replacement; refuses `not_found` (0 matches), `ambiguous_match` (>1 matches and no occurrence index) and `stale_content` (sha mismatch); returns changed line numbers and the new `sha256`.
- `copy_file(source_path, destination_path, overwrite=false)` — byte-for-byte, so the destination `sha256` equals the source's; refuses overwrite by default. Used to derive an event schedule from the candidate template.
- `diff_files(path_a, path_b, context_lines=3)` — unified diff (GNU diffutils unified format, `@@ -l,s +l,s @@` hunk headers, default 3 context lines) plus `identical`, `lines_added`, `lines_removed`.

Deterministic execution:
- `run_telemetry_command(command, max_output_lines=200)` — parses and executes one pipeline over **actual current file contents**, read-only. Supported: `grep` (`-i -v -c -n -F -E`), `wc` (`-l -w -c`, default all three), `head` (`-n`, default 10), `tail` (`-n`, default 10; `-f` unsupported — a static tree has no follow semantics), `sort` (`-n -r -u -f -k FIELD -t SEP`), `uniq` (`-c -d -u`, adjacent-line comparison per POSIX), `jsonl_summary` (`--field NAME` repeatable: count/null/missing/sum/min/max/mean per numeric field). `|` chains of these stages are allowed; redirections (`>`, `>>`), command substitution, shell globs, `;`, `&&` and paths outside the root are rejected with a parse error. Returns stdout text, `exit_status` (`0` selected/matched, `1` no match for `grep`, `2` error — POSIX convention), `truncated`, and the parsed stages echoed back.

Evidence and staging:
- `record_telemetry_reading(event_ref, file_path, selector, field, note?)` — resolves the selector against current file content, reads the value and the file's own unit, records `observed_at` from the row, snapshots `sha256`. Refuses unknown field, unresolved selector, missing file, and unit not in the closed set. Refuses if `selector` and `field` disagree (a wrong-column or wrong-line mistake is an error, never a coerced guess).
- `list_telemetry_readings(event_ref?, status="current")` — returns readings with ids, values, units, `observed_at`, bound hash and status, so the operator can verify and hand ids to PowerCalc and to staging.
- `stage_dispatch_schedule(event_ref, schedule_path, permit, calculation_ref, cited_reading_ids[])` — validates and creates a new `StagedScheduleVersion` (§5 R5–R8); returns `version`, `file_sha256`, the named check results and the derived totals. Refusals are named (`stale_reading`, `permit_window_insufficient`, `permit_limit_exceeded`, `bess_reserve_exceeded`, `arithmetic_mismatch`, `window_mismatch`, `missing_evidence`, `resource_cap_exceeded`, `permit_expired`).
- `list_staged_schedules(event_ref?, status="current"|"all")` — versions with status, hash, permit id, calculation ref and declared totals; this is how the operator verifies the effect and how FlexBroker/GridOpsHub cite the staged version.

Not implemented by design: any tool that converts units, computes MWh/MW averages or settlement, grants/extends/revokes permits, allocates quotas, sends notices or posts messages.

## 5. State & Rules

**R1 — Opening state (fixed by shared facts; nothing already done).** `current_time` is `2026-07-20T14:00:00Z` = 09:00 CDT (`America/Chicago`, UTC-5). The tree is:

```
/telemetry/2026-07-20/CAMPUS-ATX-01/
├── README.md
├── manifest.json
├── ami/campus_ami_15min.csv            (15-min rows, previous night 00:00 → 09:00 local only)
├── bess/BESS-ATX-01_state_1min.jsonl   (1-min rows 08:00 → 09:00 local)
├── bess/BESS-ATX-01_inverter_thermal.csv
├── loads/GPU-POOL-B_manifest.json
├── loads/DEPOT-EV-01_manifest.json
├── inverters/INV-BESS-01_alarms.csv
├── schedules/candidate_dispatch_v0.json  (blank template: event_ref null, blocks [])
└── notes/                                (empty)
```

Zero telemetry readings and zero staged schedules exist at 09:00. No interval row later than 09:00 local exists — future telemetry is not present and must not be synthesised. Representative seeded values: AMI 09:00 row `2026-07-20T09:00:00-05:00`, `2026-07-20T14:00:00Z`, `CAMPUS-ATX-01`, `15`, `18200.000`, `4550.000`, `V`; BESS last row `state_of_charge_pct=78.0`, `energy_mwh=6.240`, `available_discharge_mw=2.000`, `availability="available"`, `inverter_temp_c=41.2`; thermal rows `winding_temp_c` ≈ 38–41 °C with `derate_threshold_c=55.0`, `derate_mw=0.000` (main path: no derate); `GPU-POOL-B` `curtailable_kw=1800`, `feeder_id="FDR-ATX-12KV-02"`, `sla_class="batch"`; `DEPOT-EV-01` `curtailable_kw=1100`, `feeder_id="FDR-ATX-12KV-02"`, `sla_class="fleet"`. Exact row counts, IDs and file bodies are Draft's fixtures, constrained only by these anchors.

**R2 — Path and content model.** All paths are normalised to absolute POSIX form, must stay under the workspace root, and must not traverse `..`, `.` or symlinks; violations are refused with a path-escape error rather than silently rewritten. Content is UTF-8 text only. Everything is case-sensitive; ordering/glob/collation is pinned to `LC_ALL=C` byte order so pipelines are reproducible (simulator choice — POSIX leaves collation to `LC_COLLATE`, so the pin, not the locale, makes results deterministic).

**R3 — Raw evidence is immutable; corrections arrive as new files.** `ami/`, `bess/`, `loads/` and `inverters/` are `read_only=true`. `write_file`/`edit_file` may **create new files** there (e.g. `inverters/INV-BESS-01_thermal_rev2.csv` for a late-arriving derate extract) but may not overwrite or edit existing seeded evidence. A reading that must be retired is marked `retired`/`stale` and replaced by a reading against the new file; the original is never mutated to "fix" reality. Authored work belongs in `schedules/` and `notes/`.

**R4 — Readings are hash-bound and go stale.** A reading records the file's `sha256` at capture. If the file content later changes (legal only for authored files under `schedules/`, `notes/`, or a new-file addition), every reading bound to the old hash becomes `stale` and is listed as such by `list_telemetry_readings`. Stale readings cannot be cited by a new staging; the operator re-records against the current content. `observed_at` must come from the referenced row; a caller-supplied time that disagrees with the row is a `time_mismatch` refusal, not a correction (mistaken time input is caught, not absorbed).

**R5 — Schedule arithmetic and window.** `energy_mwh = dispatch_mw × block hours` per block (hours from the block's own local start/end, exactly); `total_mwh = Σ block energy_mwh`; `total_avg_mw = total_mwh / duration_hours`. Tolerance 0.001 MWh per block and for the total. Every block must lie inside `[window_start_local, window_end_local]`; for this event the window is `2026-07-20T15:00:00-05:00` → `2026-07-20T19:00:00-05:00`, `duration_hours=4.0`, `target_mwh=18.00`, `feeder_id=FDR-ATX-12KV-02`, `campus_id=CAMPUS-ATX-01`. `event_ref` must match `DR-YYYYMMDD-SLUG` and be used identically in readings, schedule, permit and calculation references.

**R6 — Permit citation is validated for internal consistency only.** `permit_ref.status` must be `granted` or `extended`; `valid_from ≤ window_start` and `valid_to ≥ window_end`; the citation's `feeder_id` must equal the schedule's `feeder_id`; each block's `dispatch_mw`/`energy_mwh` must be ≤ the citation's `max_mw`/`max_mwh` for that `resource_id`; `limits[]` must cover every resource in `blocks[]`. A citation whose limits exceed values the workspace itself attests is refused as `resource_cap_exceeded` — e.g. BESS above `2.000 MW` (max continuous discharge, `available_discharge_mw`/shared fact), `GPU-POOL-B` above `1.800 MW`, `DEPOT-EV-01` above `1.100 MW` from their manifests. `issued_to` is recorded verbatim (`OPR-GRID-311` in the shared case); NERC clearance itself is SwitchyardGate's authority and is recorded as `asserted_by_caller`. A permit already expired at `current_time` is `permit_expired`; staging a **future** window is legitimate and requires no clock tolerance — no rule may treat the future 15:00–19:00 window as "not yet valid".

**R7 — BESS reserve guard from workspace evidence.** The staged BESS energy may not exceed `(6.240 − 1.600) × 0.95 = 4.408 MWh` (given `8.00 MWh` nameplate, `78.0%` opening SoC, `20.0%` reserve floor, `95.0%` usable-delivery efficiency — shared facts; ScadaBox applies the ceiling, PowerCalc owns the trajectory). If a thermal file in the workspace records `derate_mw > 0` or `availability="derated"` for any interval overlapping the schedule window, the staged BESS `dispatch_mw` may not exceed `2.000 − derate_mw` (`bess_reserve_exceeded`). If the cited calculation declares a lower `bess_delivered_mwh` than the schedule's BESS blocks, staging is refused as `calculation_mismatch` — ScadaBox cannot exceed the analyst's saved figure, and it never recomputes it.

**R8 — Evidence sufficiency, versioning, supersession.** Staging requires at least one **current** reading from `bess/BESS-ATX-01_state_1min.jsonl` (reserve/SoC evidence) and, for every block whose resource has a manifest in `loads/`, at least one current reading from that manifest (`missing_evidence`). Versions increment per `event_ref` from 1; each is immutable; a successful re-stage sets the prior version `superseded` and the new one `current`. Prior versions, their file hashes, permit ids and calculation refs remain readable via `list_staged_schedules(status="all")`. There is no delete/void; correction is supersession.

**R9 — Determinism and side-effect freedom of the runner.** `run_telemetry_command` never writes, never spawns anything, and resolves operands only inside the workspace. Defaults are pinned (`head`/`tail` 10 lines, `sort` field-less whole-line key, `uniq` adjacent comparison). `grep -i` folds ASCII case only (locale-independent, simulator choice). Output beyond `max_output_lines` is truncated with `truncated=true` and the true line count still reported. Exit statuses follow POSIX (`0`/`1`/`2`) so an operator can distinguish "no match" from "bad command".

**R10 — Boundaries and unsent drafts.** A file written to `schedules/` is a **draft**, not a staged schedule; only `stage_dispatch_schedule` creates a `StagedScheduleVersion`, and only staging is visible as an authorization-adjacent artifact to FlexBroker/GridOpsHub. Staging never mutates the permit citation's source, the calculation, or the event state; ScadaBox issues no authority of its own. Readings persist even if staging is refused.

**Simulator choices vs. sources.** Sources: utility option/output/exit-status semantics (POSIX.1), unified-diff format, CSV/JSON/JSONL encoding rules, SHA-256. Simulator choices: the tree layout and fixture schemas, `jsonl_summary` as a command, the read-only raw directories, hash-bound staleness, the reserve ceiling and derate cross-check, staged-version numbering, and the validation check names. Unknown/unverifiable: the exact ERCOT baseline methodology behind 18.20 MW (supplied fact, not re-derived), and any claim about SwitchyardGate's permit contents beyond what the citation carries.

## 6. Reference Data

Closed vocabularies the tools enforce (representative entries, not a fixture dump):

| Vocabulary | Entries | Used by |
|---|---|---|
| Reading `unit` | `kW`, `MW`, `kWh`, `MWh`, `percent`, `celsius` | `record_telemetry_reading`; conversions deliberately absent |
| `format_class` | `csv`, `json`, `jsonl`, `markdown`, `text`, `directory` | `get_file_metadata`, `find_files` |
| AMI `quality_flag` | `V`, `E`, `S` | grep/filter evidence quality |
| BESS `availability` | `available`, `derated`, `offline` | derate cross-check (R7) |
| `control_mode` | `discharge`, `curtail`, `setpoint` | schedule blocks |
| Reading `status` | `current`, `stale`, `retired` | staging evidence check (R4, R8) |
| Staged `status` | `current`, `superseded` | `list_staged_schedules` |
| Permit citation `status` accepted | `granted`, `extended` (rejected: `revoked`, `expired`) | staging (R6) |

Static prerequisite identifiers needed to reach the workflows: workspace root `/telemetry/2026-07-20/CAMPUS-ATX-01/`; event `DR-2026-0720-PEAK`; campus `CAMPUS-ATX-01`; feeder `FDR-ATX-12KV-02`; assets `BESS-ATX-01`, `GPU-POOL-B`, `DEPOT-EV-01`; engineer `OPR-GRID-311`. Mutable peer-owned values (`permit_id`, `calculation_id`/`version`, quota ids) are **not** seeded here — they arrive only as citations supplied by the operator from SwitchyardGate/PowerCalc, and the space of valid permits/calculations is not a closed seeded catalogue.

## 7. Response Examples

**Limitation:** there is no vendor API to quote. Source-verified shapes available are the utilities' text/status contracts; JSON envelopes for ScadaBox records, lists and errors are simulator-local and left to Draft.

Documented source behaviour worth pinning (POSIX.1-2017 utilities; GNU Coreutils/diffutils for extensions):

- `grep -c PATTERN FILE` writes only the count of *selected* lines; `grep -n` prefixes `LINENO:`; exit `0` if any line selected, `1` if none, `2` on error (missing file, invalid pattern) (IEEE Std 1003.1-2017, `grep`).
- `wc -l FILE` prints `count` then the operand path; with no options `wc` prints lines, words, bytes (POSIX `wc`).
- `head -n 5 FILE` / `tail -n 5 FILE`, default 10 lines; `tail -f` has no meaning for a static tree and is refused (POSIX `head`/`tail`; `-f` is not modelled).
- `sort -t, -k5,5 -n FILE` sorts numerically on field 5 with `,` separator; `sort -u` removes duplicate keys; collation pinned to `LC_ALL=C` byte order for determinism (POSIX `sort`; GNU Coreutils for `-k` field syntax).
- `uniq -c` prefixes each line with its **adjacent-duplicate** count, which is why evidence pipelines use `sort | uniq -c` (POSIX `uniq`).
- Unified diff: file headers plus `@@ -oldstart,oldcount +newstart,newcount @@` hunks, 3 context lines by default (GNU diffutils unified format).

Simulator-local command example (shape only, not a vendor payload) — running `grep -c state_of_charge_pct /telemetry/2026-07-20/CAMPUS-ATX-01/bess/BESS-ATX-01_state_1min.jsonl` is expected to yield stdout `61` with `exit_status: 0`, and `jsonl_summary --field state_of_charge_pct --field energy_mwh` over the same file is expected to yield per-field count/sum/min/max/mean with `null_count` reported separately. A staging refusal returns a named check failure (e.g. `bess_reserve_exceeded`) with the offending block, the ceiling applied and the evidence hash — the exact error JSON is Draft's.