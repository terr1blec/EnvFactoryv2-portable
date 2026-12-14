## 1. Direction

CommandWorkspace — the analyst's offline, JSON-backed virtual file and command console for Bellwether Data Workshop. It fills the preflight gap in the admitted DataWorkshop workflow: before a QueryBench result is placed into Workbench, the analyst can write the returned rows as files, search/diff/repair them, run a documented finite text pipeline over the *current* bytes, read stdout/exit/digest evidence, and export an exact text snapshot with the arguments the operator then passes to `Workbench.place_file`.

## 2. Overview

**Operator:** the analyst at Bellwether Data Workshop (Duluth, Minnesota). Two connected workflows live here: (a) *workspace maintenance* — create a case directory, write imported QueryBench row text, list/find/grep/read, `diff` the outdated `work/checks.json` against `config/checks.json`, repair it with one unique literal edit, read back content and SHA-256; (b) *preflight execution* — run one documented pipeline (`cut | sort | uniq | wc` family) over current file contents, read the recorded run's stdout/stderr/exit status/input digests, then `export_file` the result as an immutable snapshot whose handoff block is exactly the argument set for the existing `Workbench.place_file(case_reference, relative_path, content, content_kind, media_type, source_reference)`.

**Source status.** There is no vendor API for this member: it is not a wrapper of a hosted shell, a CI runner, or a cloud developer-console product, and nothing here is claimed to be one. The only verifiable primary sources are the *utility and shell semantics* the finite interpreter imitates — POSIX.1-2017 XCU (Shell Command Language, and the `cat`, `cut`, `grep`, `head`, `sort`, `tail`, `uniq`, `wc`, `diff` utility pages), the GNU Coreutils, GNU Grep and GNU Diffutils manuals, FIPS 180-4 (SHA-256) and RFC 8259 (JSON state serialization). Those ground option meanings, exit-status conventions and stdout formats; **every tool name, parameter, record, refusal code and envelope in this environment is simulator-local and unverified against any vendor API.** The interpreter deliberately implements a documented subset and is **not** claimed to be a POSIX shell, Bash, or Python.

**Scope and exclusions (stated once):** one operator, one process, no network, no subprocess, no host filesystem read/write, no environment variables, no imports, no `eval`/`exec`, no real media files, no package installation, no webhooks or credentials, no `>`/`<`/`>>` redirection, no `;`/`&&`/`||`/subshells/command substitution/glob expansion in argv, no symlinks, no arithmetic-expression stage (CalcDesk already owns arithmetic; duplicating it here would create a second calculator). CommandWorkspace never mutates BriefDesk, QueryBench, Workbench or ReportDesk; upstream values arrive only because the operator types them in, and the Workbench placement is performed by the operator, not by an export.

## 3. Entities

Five records; all persist in `self.config` and must survive JSON round-trip. Local status catalogs, ID formats and state layout are left to Draft.

**VirtualFile** — one text file in the virtual hierarchy.
- `path` (absolute, normalized, `/workspace` or below), `name`, `parent_path`.
- `content` (string, LF-separated, UTF-8, no NUL; stored verbatim, no newline translation — consequential because digests, line ranges, `diff` and `edit_file` uniqueness all compare these exact bytes).
- `size_bytes` (UTF-8 byte length), `line_count` (line terminator count when content ends with LF; otherwise terminators + 1 for non-empty content; `0` when content is empty — simulator-local definition, fixed so `wc -l` and `read_file` agree).
- `sha256` (lowercase hex over the UTF-8 bytes, FIPS 180-4) — the digest `edit_file`'s `expected_sha256`, run input manifests and `export_file` cite.
- `media_type` (`text/plain`, `text/csv`, `application/json`; default `text/plain`), `revision` (monotonic per path), `origin` (`seed` | `write` | `edit` | `copy` | `move`), `created_at`, `updated_at`.

**VirtualDirectory** — one directory node. `path`, `name`, `parent_path`, `child_file_count`, `child_directory_count`, `origin` (`seed` | `make_directory` | `move`), `created_at`, `updated_at`. A directory's identity is its path; `move_file` on a directory rewrites the paths of all descendants and preserves each file's `content`, `sha256` and `revision`.

**ConsoleState** — the single console record: `root_path` (fixed `/workspace`), `cwd` (absolute, must always name an existing directory), `file_count`, `directory_count`, `run_count`, `export_count`, `next_run_number`, `next_export_number`, `command_count`, `last_run_reference`, `last_export_reference`, `seeded_at`, `updated_at`. Counters and `cwd` are runtime-owned: no tool accepts them as input.

**CommandRun** — one recorded execution of the finite interpreter.
- `run_reference`, `run_number`, `case_reference` (optional, operator-supplied from BriefDesk's public read; never validated here), `working_directory`.
- `command_line` (verbatim input string), `stages[]` (per stage: index, utility, options as parsed, operands as parsed), `stage_count`.
- `status` (`succeeded` | `failed`), `exit_sha`… i.e. `exit_status` (integer; pipeline status = **last stage's** status, per POSIX pipeline semantics), `pipeline_failure_visible`-style per-stage codes retained in `stages[]`.
- `stdout` (captured text), `stdout_byte_count`, `stdout_line_count`, `stdout_sha256` (over the *full* stdout), `stdout_truncated`; the same four fields for `stderr`.
- `input_files[]` — one line per file the pipeline actually read: `path`, `sha256`, `size_bytes`, `line_count`, sorted by path. This is the run's evidence manifest; `get_run` compares each digest with the file's *current* digest so a run built on since-changed content is visibly stale.
- `error_summary` (short machine-readable reason for a failed run, e.g. `unknown_command`, `missing_file`, `bad_option`, `column_out_of_range`), `recorded_at`.

**ExportRecord** — an immutable text snapshot handed to Workbench by the operator.
- `export_reference`, `export_number`, `path`, `content` (frozen copy of the file's text at export time), `sha256`, `size_bytes`, `line_count`, `revision` exported.
- `case_reference`, `suggested_relative_path`, `content_kind`, `media_type` (echoed verbatim — the `place_file` vocabulary belongs to Workbench and is not redefined here), `peer_source_reference` (= this export reference, to be passed as `place_file`'s `source_reference`).
- `status` (`active` | `superseded`), `superseded_by_export_reference`, `created_at`. A later export of the same path does not edit the earlier record: it creates a new one and marks the old `superseded`, so a known-wrong snapshot is retired rather than silently rewritten.

## 4. Tools

18 tools. Names/signatures are simulator-local; only Workbench's `place_file` argument names are supplied contract and are referenced, not redefined.

**Filesystem / navigation**
- `list_directory(path?)` — with no `path` it lists `cwd` and echoes the absolute `cwd` (this is the console's `pwd`; no separate `pwd` utility is claimed). Entries sorted by name, code-point order, no locale collation; each entry shows `kind`, and for files `size_bytes`, `line_count`, `sha256`, `updated_at`. Refuses `path_not_found`, `not_a_directory`.
- `change_directory(path)` — normalizes and verifies the target directory, sets `cwd`, returns previous and new `cwd`. Refuses `path_outside_workspace`, `path_not_found`, `not_a_directory`; refusal leaves `cwd` unchanged.
- `make_directory(path, parents=true)` — creates the directory and any missing ancestors (a deliberate `mkdir -p`-like choice, documented); refuses `path_outside_workspace`, `path_exists` (existing *file* segment), `invalid_path`. Atomic: on refusal no ancestor is created.
- `write_file(path, content, media_type?, overwrite=false)` — creates the file (and missing parents) or, with `overwrite=true`, replaces it as the next revision. Refuses `path_exists` when `overwrite` is false, `not_a_file` when the path names a directory, `path_outside_workspace`, `content_too_large`, `invalid_content`. Returns the stored digest and line count for readback.
- `edit_file(path, old_text, new_text, expected_sha256?, replace_all=false)` — one exact literal substitution. `old_text` must occur exactly once unless `replace_all=true`; `expected_sha256` (the digest from a prior `read_file`/`get_run`) must equal the current digest. Refuses `old_text_not_found`, `old_text_not_unique`, `digest_mismatch`, `path_not_found`, `not_a_file`; **nothing is written on refusal** (atomic). `new_text=""` is a valid deletion. Recovery: re-`read_file` for the current digest, widen the old text for uniqueness, or use `write_file(overwrite=true)`.
- `copy_file(source_path, destination_path, overwrite=false)` — files only; the copy keeps identical `content`/`sha256` and gets a fresh `created_at`/`revision`. Refuses `unsupported_operation` for a directory source (create the directory, then copy files), plus the usual path refusals.
- `move_file(source_path, destination_path)` — `destination_path` is the full new path (no implicit "move into directory" form). A directory move rewrites every descendant path and preserves contents/digests; if `cwd` is the moved directory or inside it, `cwd` is rewritten to the new prefix (documented safe rule). Refuses `path_outside_workspace`, `path_exists`, `invalid_move` (directory into its own descendant), `path_not_found`.
- `remove_path(path, recursive=false)` — files and directories. Always refuses `/workspace` itself. Refuses `directory_not_empty` without `recursive=true`; always refuses when the path is `cwd` or an ancestor of `cwd` (`cwd_protected`) so the console can never point at a deleted directory. Recursive deletion removes the whole subtree atomically.
- `find_files(pattern, path?, kind?, max_results?)` — glob over paths relative to the search root: `*` and `?` do not cross `/`, `**` does, `[...]` classes supported, no other metacharacters. Results sorted by absolute path; each hit carries `kind`, and for files `size_bytes`/`sha256`.
- `grep_files(pattern, path?, fixed=true, ignore_case=false, invert=false, include?, max_results?)` — structured content search returning `[{path, line_number, line_text}]` plus `match_count`, `files_searched` and the digest of each matched file. Domain-negative (no match) is a successful call with `match_count: 0` — distinct from the `grep` *stage* inside a pipeline, whose exit status 1 is recorded on a run.
- `diff_files(left_path, right_path, context_lines=3)` — unified-style diff of two current files, headers without timestamps (determinism), `status: "identical" | "different"`, added/removed counts, and both digests. GNU `diff` conventions: exit-equivalent `differences` = 0 for identical.

**Execution and evidence**
- `execute_command(command_line, case_reference?)` — parses and runs *one* pipeline in `cwd` over current file contents; records a `CommandRun` and returns it. Refuses atomically (no run recorded) only for tool-level violations: an operand path that resolves outside `/workspace` (`path_outside_workspace`), a syntactically empty `command_line`, or a `command_line`/stdout size over the documented limits. **Domain negatives are recorded runs**, not refusals: unknown command → `exit_status 127`, empty stdout, stderr naming the unsupported command and pointing at `get_command_reference`; bad option or missing operand → exit 2; missing input file → exit 2; `grep` with no selected lines → exit 1; out-of-range column (below) → exit 2. `python`, `sh`, `bash`, `pip`, `curl`, `cd`, `rm`-style names are all simply unknown commands here.
- `list_runs(case_reference?, working_directory?, status?, run_reference?, limit, offset)` — newest-first discovery; each row shows run reference/number, working directory, command line, status, exit status, stage count and input-file count. When `run_reference` is supplied the record is returned in full (this is the `get_run` read; a separate `get_run` tool may be split out by Draft if a slot exists).
- `read_run_output(run_reference, stream, start_line?, max_lines?)` — returns the recorded `stdout` or `stderr` text with byte/line counts and the truncation flag; independent of the current file contents, so a failed run's exact error text stays quotable after the input is repaired.

**Export**
- `export_file(path, case_reference, content_kind, media_type, suggested_relative_path?, export_reference?)` — freezes the file's current text into a new `ExportRecord` and returns the snapshot (digest, size, line count, full content) plus a `handoff` block holding exactly the `Workbench.place_file` arguments (`case_reference`, `relative_path` = suggested path or the workspace-relative path, `content`, `content_kind`, `media_type`, `source_reference` = export reference). Supplying `export_reference` re-reads a recorded snapshot without creating another. **Documented consequence: exporting changes nothing outside CommandWorkspace — Workbench's workspace is untouched until the operator calls `place_file` itself.** Refuses `path_not_found`, `not_a_file`, `content_too_large`, `export_not_found`; a new export of the same path marks the prior record `superseded` (the old content stays readable).
- `get_command_reference()` — the discoverability tool: the pipeline grammar, the closed utility/option catalog, the exit-status table, the refusal codes, and the hard limits (sizes, stage count, capture caps). Refusal messages name the relevant code so an operator can look it up here.

## 5. State & Rules

**Path rules.** Root is `/workspace`; `cwd` starts at `/workspace`. Relative paths resolve against `cwd`; `.` and `..` collapse; a leading `/` is accepted only when it names `/workspace` or a descendant; an empty path means `cwd`. Result must be `/workspace` or below — otherwise `path_outside_workspace` with nothing changed. Paths are case-sensitive, no symlinks, no `\`, no NUL, no empty name segments, bounded depth and length (marking simulator limits). The same guard applies to `execute_command` operands; a would-be escape inside a command line is a tool refusal (no run), never a recorded exit status.

**Text and digest rules.** Files are UTF-8 without NUL; content is stored byte-identically (a trailing newline is data, not formatting). `sha256` is computed over exactly those bytes, so `edit_file`'s stale-hash check, a run's input manifest and an export's digest all speak about the same bytes. No trailing-newline normalization, no line-wrapping.

**Interpreter grammar (simulator-local, explicitly bounded).**
```
pipeline := stage ( "|" stage ){0,3}          # 1..4 stages, single pipeline only
stage    := command ( SP+ token )*
token    := bare | '"' quoted '"'
command  := cat | grep | wc | head | tail | sort | uniq | cut
```
Whitespace separates tokens; double quotes group spaces; only `\"` and `\\` are escapes inside quotes. Not supported and rejected as syntax errors with exit 2 and explanatory stderr: redirection, `;`, `&&`, `||`, `$VAR`, backticks, `$(...)`, `*`/`?` argv expansion, subshells, `cd`, `case_reference`-named scripts, a `python`/`sh` escape hatch, and multi-pipeline lines. No arithmetic-expression stage is offered (CalcDesk owns arithmetic; see Overview).

**Utility subset (option meanings and exit conventions follow the cited utility manuals; formatting is a simulator choice).**
- `cat [FILE...]` — concatenates; no options; missing file → exit 2.
- `grep [-i] [-v] [-c] [-n] [-E|-F] PATTERN [FILE...]` — exit 0 selected lines found, 1 none, 2 error (GNU Grep: "the exit status is 0 if a line is selected, 1 if no lines were selected, and 2 if an error occurred"). Default output `<line>` when one input, `<file>:<line>` when several; `-c` prints a count; `-n` prefixes line numbers.
- `wc [-l] [-w] [-c] [FILE...]` — default prints lines, words, bytes in that order; a file operand adds a name column; multiple files add a `total` line (GNU Coreutils).
- `head [-n N] [FILE...]` / `tail [-n N] [FILE...]` — default 10; `tail -n +N` starts output at line N (GNU extension, supported and documented).
- `sort [-n] [-r] [-u] [-k N[,M]] [-t SEP] [FILE...]` — 1-based fields, `-t` single-character separator, default whitespace fields; `-n` numeric; `-r` reverse; `-u` unique. Ties keep input order and comparison is code-point order (no locale collation) — **simulator adaptation, chosen for determinism**; GNU `sort` is neither stable-by-default nor locale-independent.
- `uniq [-c] [-d] [-u] [FILE]` — compares **adjacent** lines only and never sorts (so `sort | uniq -c` is the meaningful form); `-c` prefixes counts, `-d`/`-u` select duplicated/unique runs.
- `cut -d SEP -f LIST | -c LIST [-s]` — `LIST` supports `N`, `N-`, `-N`, `N-M`, comma lists; exactly one of `-f`/`-c`; default delimiter TAB. Lines lacking the delimiter pass through unchanged unless `-s` (GNU/POSIX default behavior).
- **Column guard (labeled simulator adaptation, stricter than GNU `cut`):** when an input file's `media_type` is `text/csv`, `cut -f` validates the requested field indexes against the first line's field count and fails that stage with exit 2 and stderr naming the file, the requested field and the actual column count. GNU `cut` would instead emit empty fields with exit 0; the narrower behavior exists so a genuinely wrong column selection is an honest nonzero preflight outcome rather than a silently wrong projection. Plain `text/plain` inputs keep the permissive pass-through behavior.

**Pipeline status.** The run's `exit_status` is the **last** stage's status (POSIX pipeline semantics); earlier stage failures are retained in `stages[]` so a failure swallowed by a succeeding final stage is still visible, and no `pipefail` option is offered. `status: "succeeded"` is defined as `exit_status == 0`; `1` from `grep`/`diff` is a legitimate domain-negative, not a console error.

**Corrected-input and staleness rules.** A file edited or overwritten after a run does not alter that run's record; `get_run`/`list_runs` surface `input_files[].sha256` against the current digest so stale evidence is visible, and recovery is a new `execute_command` plus a new `export_file`. Exports are immutable snapshots: the frozen content is what the operator places, a second export marks the first `superseded`, and a known-wrong export is therefore retired rather than edited. There is no tool that mutates a peer's state, and no tool that lets a caller assert an exit status, digest, or timestamp.

**Time.** All `created_at`/`updated_at`/`recorded_at` values come from runtime `current_time` (opening instant 2026-07-20T14:00:00+00:00); no caller-supplied timestamps. `elapsed_ms`/duration is **not** reported as a performance claim (deterministic simulator; Draft may omit it or emit a fixed value).

**Determinism and ordering.** Filesystem listing sorted by name; `find_files` by path; `grep_files` by path then line number; `diff` hunks in file order; runs and exports newest-first with `run_number`/`export_number` as the tiebreaker. No locale, hash-seed or clock dependence in any output.

**Unresolved / left to Draft:** exact refusal code spelling, run/export reference formats, paging defaults for `list_runs` and `read_run_output`, capture caps, and whether `get_run` is split from `list_runs` (a slot is needed for `get_command_reference`, so the 18-tool budget is the binding constraint).

## 6. Reference Data

Static catalogs (code constants, not seeded rows) plus the seeded workspace. Seeded content is fixed at the opening instant; hashes are computed from the exact seeded text.

**Exit-status catalog** (needed by every workflow that reads preflight evidence): `0` success / selected lines found / files identical; `1` domain-negative (`grep` no match, `diff` differences); `2` usage, syntax, missing/unreadable operand, or the CSV column guard; `127` unknown command. Nothing else is emitted.

**Utility/option catalog** — the seven utilities and the flags listed in §5 are the closed set; `get_command_reference` returns them so no caller guesses an option. Nothing outside this catalog is silently accepted or ignored: every unknown flag is an exit-2 failure.

**Limits** (simulator-local): max file content 256 KiB and 20,000 lines; max export snapshot 256 KiB; stdout/stderr capture cap (line and byte cap with `truncated: true` and a digest over the full text); max 4 pipeline stages; max 200 `find_files`/`grep_files` hits before `truncated: true`.

**Seeded workspace** (all at 2026-07-20T14:00:00+00:00, `cwd = /workspace`, zero runs, zero exports):
| path | purpose / representative content |
|---|---|
| `/workspace/README.txt` | console orientation: offline only, no host shell or Python, grammar pointer, and the reminder that export does not write into Workbench. |
| `/workspace/inputs/sample.csv` | generic example rows, **not** the Halverson export (DataShelf owns that): header `terminal,reason,dwell_minutes,weight_lb,distance_mi` and rows such as `DUL,WX,42,18000,120`, `DUL,,35,16500,118`, `SUP,DRV,58,24000,150`, `SUP,DOCK,61,22000,142`, `CLQ,MECH,27,9000,60`. Includes a blank `reason` and all three terminal codes so `grep`, `cut` and `sort` are consequential. |
| `/workspace/config/checks.json` | intended current rule: `expected_terminals` DUL/SUP/CLQ, `expected_reason_codes` WX/DRV/DOCK/MECH/CUST, `allow_blank_reason: true`, `dwell_reporting_unit: "hours"`, the five-column header. |
| `/workspace/work/checks.json` | deliberately outdated rule: terminals DUL/SUP only, `allow_blank_reason: false`, `dwell_reporting_unit: "minutes"`. |

The two `checks.json` files are the deliberate content pair: `diff_files` shows three consequential differences, `grep_files "CLQ"` matches only `config/`, `grep_files "minutes"` matches only `work/`, and the repair (`edit_file` / `write_file`) changes both `diff` output and any downstream pipeline.

**Prerequisite data for the extension workflow:** the BriefDesk `case_reference` (obtained via BriefDesk's public read, cited verbatim, never reissued or validated here) and the QueryBench result rows (obtained via `read_query_rows`, supplied as text by the operator). Representative case-specific path: `/workspace/cases/<case_reference>/inputs/grouped_dwell.csv`. A second case/directory can be authored with any other reference and its own files — no tool is bound to a seeded case, and no diagnostic, query or expected answer is keyed to the Halverson engagement, so a different input file or a different option set necessarily produces a different stdout, exit status and digest.

## 7. Response Examples

**Limitation stated plainly:** there is no vendor API and no verified response envelope for this member. The tool request/response JSON, refusal objects, list/paging shapes and handoff blocks are **simulator-local and unverified**; Draft defines them. Nothing below is presented as a vendor contract.

Two things are nevertheless grounded and should be preserved as *text* consequences rather than envelopes:

1. **Documented stdout formats** (from the cited GNU manuals; column padding is cosmetic and may be simplified):
   - `grep -n "CLQ" config/checks.json` → `<line-number>:<matched line text>` (single input: no file prefix; several inputs: `file:line:text`).
   - `cut -d , -f 1,3 inputs/sample.csv` → the first and third fields per line, comma-joined: `terminal,dwell_minutes` then `DUL,42`, …
   - `sort -t , -k 3 -n inputs/sample.csv` → rows ordered by the numeric third field.
   - `uniq -c` → `<count><space><line>`, counts only over adjacent equal lines.
   - `wc -l inputs/sample.csv` → `<count><space><file>`.
   - `diff -u`-style output → `---`/`+++` headers without timestamps, `@@` hunks, `-`/`+`/` ` lines.
2. **The one supplied wire contract is Workbench's, not ours:** the handoff block must carry exactly `case_reference`, `relative_path`, `content`, `content_kind`, `media_type`, `source_reference` so the operator can pass them unchanged to the existing `Workbench.place_file`; CommandWorkspace's own export record and the peer's placement are separate facts, and the placement happens only when the operator calls the peer tool.