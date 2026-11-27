## 1. Direction

**Workbench** — the analysis workspace member of the DataWorkshop ecosystem: one working directory per engagement case holding the files the analyst places there, plus a command runner that returns the real exit status, stdout, stderr and the set of files the command created, changed or deleted. It fills the gap between "the numbers exist as query/calculation results" and "a program has actually produced the per-terminal CSV and chart images a deliverable cites": without it nothing in the workshop ever *ran*.

## 2. Overview

Workbench is operated by the analyst of Bellwether Data Workshop (Duluth, Minnesota, USA; America/Chicago, Monday 20 July 2026 09:00 local = 14:00Z). Two connected workflows: (a) **place and correct inputs** — the analyst writes the grouped values handed over from QueryBench and the unit-labeled figures from CalcDesk as files into the case's working directory, each placement citing the upstream reference and each path keeping its earlier revision readable; (b) **run the analysis program** — the analyst runs one command in that directory and reads back exit status, stdout, stderr and the changed-file list, then either accepts a clean run's generated per-terminal CSV and chart images as the evidence ReportDesk cites, or reads a failed run's real error text (e.g. a renamed column after dataset version 2), fixes the input file and reruns.

**Source grounding.** Workbench is a simulator; no single vendor owns this combination of operations, so evidence is drawn from three documented public contracts and used for field semantics only:

- command execution result — **Docker Engine API v1.43** (`POST /containers/{id}/exec`, `POST /exec/{id}/start`, `GET /exec/{id}/json`), documented in the Docker Engine API reference;
- created/changed/deleted file detection — **Docker Engine API** `GET /containers/{id}/changes` (Kind 0/1/2), same reference;
- working-directory listing and file read/write with `last_modified`/`size`/`mimetype` — **Jupyter Server REST API**, Contents API v2 (`/api/contents/{path}`);
- run bound to one exact input revision, run outcome vocabulary and produced-artifact listing — **GitHub REST API, Actions** (workflow run `head_sha`, `status`/`conclusion`, run/job `logs`, artifacts with `size_in_bytes`).

**Scope and exclusions.** In scope: case workspaces, workspace files and their revisions, analysis runs, captured stdout/stderr, run file-change lists, and the run's readback. Out of scope and deliberately not implemented: querying the dataset (QueryBench), unit conversion and statistics (CalcDesk), dataset version publication (DataShelf), deliverable assembly, client delivery and acceptance (ReportDesk/BriefDesk), and any real container runtime, scheduler or remote execution service.

## 3. Entities

### CaseWorkspace
One working directory per engagement case, identified by the case reference the engagement manager issued in BriefDesk. Workbench treats that reference as an **opaque key** — it does not own, mint or validate case references, and holds no client or brief facts. Consequential fields: `case_reference`, `workspace_root` (a path label such as `cases/<case_reference>/`), `created_at`, `file_count`, `last_run_reference`, `current_successful_run_reference`. Relationships: owns WorkspaceFiles and AnalysisRuns; is cited by every run. Opening state: **no workspace exists at 14:00Z** — nothing has been placed or run, so a workspace comes into being on the analyst's first file placement (Docker's `WorkingDir` and Jupyter's directory-path model both key on a directory that may be empty; Docker returns 404 for an unknown exec/container, Jupyter returns 404 `No such file or directory: <path>`).

### WorkspaceFile (file revision)
A file the analyst placed in the case directory, addressed by `relative_path` inside the workspace root (path traversal outside the root must be refused). Each placement of the same path creates a new numbered revision; earlier revisions stay readable, so a run can be shown to have used exactly one revision. Fields: `file_revision_reference`, `case_reference`, `relative_path`, `revision_number`, `content_kind` (`text` | `base64`), `media_type`, `size_bytes`, `sha256`, `content` (or stored object reference), `source_reference` (the upstream QueryBench query version / CalcDesk calculation reference the values came from, optional for program and helper files), `status` (`placed` = unsent draft not yet consumed by a run | `used` | `voided`), `placed_at`, `void_reason`. Jupyter's file entry shape (`name`, `path`, `type`, `size`, `mimetype`, `created`, `last_modified`, `writable`) is the grounded analogue for the listing projection.

### AnalysisRun
The single execution record per run: the command, the working directory, the exact input snapshot it ran against, the outcome and the generated files. Fields: `run_reference`, `case_reference`, `attempt_number`, `command_line` / `command` + `args`, `working_directory` (workspace root), `status`, `exit_code` (integer, nullable while running), `started_at`, `ended_at` (UTC; rendered in America/Chicago), `duration_ms`, `input_manifest` (ordered list of `relative_path`, `file_revision_reference`, `sha256`, `source_reference` for every input file present at start), `output_truncated` (bool), `note`, `supersedes_run_reference`, `superseded_by_run_reference`, `void_reason`. Docker's exec inspect returns `ExitCode` as an integer with `Running` boolean, plus `ProcessConfig` echoing `entrypoint`, `arguments`, `tty`, `user` — the grounded shape for "what was run".

### RunOutputCapture
The immutable captured streams of one run, kept separately so a large capture can be truncated without altering the run record. Fields: `run_reference`, `stream` (`stdout` | `stderr`), `text`, `byte_count`, `line_count`, `truncated`, `captured_at`. Stdout and stderr are **separate** streams (Docker multiplexes them when `AttachStdout`/`AttachStderr` are set and `Tty` is false; Jupyter/GitHub log retrieval also keep one text stream per job, so the simulator keeps both and marks them by name).

### RunFileChange
One line of the run's file effect, produced by diffing the workspace snapshot before and after the run. Fields: `run_reference`, `relative_path`, `change_kind` (`added` | `modified` | `deleted`), `size_bytes_after`, `sha256_after`. Grounded on Docker's `GET /containers/{id}/changes`, whose `Kind` values are documented as 0 = Modified, 1 = Added, 2 = Deleted; the simulator uses readable names instead of the integers.

### RunEvent
Append-only audit: run started, run finished, run voided, run superseded, file revision voided, capture truncated — each with `at`, `actor`, `reason_code`, `note`, and the previous values a correction replaced.

## 4. Tools

Capabilities the workflow needs (local names/signatures are Draft's choice; nothing below is a vendor endpoint):

1. **Read the case workspace** — by case reference: the workspace root, its file listing with size, media type, checksum, placed/modified instants, current revision per path, and the latest and latest-successful run pointers. Refusal: unknown case/workspace returns a not-found result naming the case reference rather than an empty workspace (Jupyter's `No such file or directory: <path>` precedent).
2. **Place a file** — write text or base64 content at a relative path with `source_reference` and `media_type`; creates the workspace on first use, appends a revision when the path already exists, computes `sha256` and `size_bytes`, and marks any file it replaces as `used`/superseded rather than deleting it. Refusals: absolute path or `..` escaping the root, empty content where a program file is required, oversized payload.
3. **Correct or void a placed file** — before a run consumes it, a wrong value file is corrected by a new revision or voided with a reason; after a run has consumed it, the file revision is immutable and only a new revision plus a new run can change the figures.
4. **Read one file** — its current or a named revision's content and metadata, so the analyst can confirm the header line the program will parse.
5. **Run an analysis command** — one command with arguments executed with the workspace root as working directory; returns `run_reference` plus status, integer exit code, duration, both captures and the changed-file list in one result. Preconditions/refusals: no workspace or no command file present → refused with a coded reason and **no** run record that could be mistaken for a failure of the client's analysis; a command outside the documented runnable set → a run recorded with the shell's "command not found" semantics rather than a fabricated success; a run already in progress on the same case → conflict refusal (Docker returns 409 on exec against a non-running container).
6. **Read a run** — full readback: command, working directory, input manifest with checksums and cited upstream references, status/exit code, timings, changed files, supersession/void links.
7. **Read run output** — the stdout or stderr text of one run, with byte/line counts and a truncation flag; a truncated capture returns its metadata and reference plus the retained head/tail.
8. **List runs for a case** — newest first with status, exit code, attempt number and supersession links, so the analyst and delivery lead can find the clean run against the current dataset version and the failed ones behind it.
9. **Void or supersede a run** — retire a run built on the wrong input file or an abandoned premise with a stated reason, or link a replacement run to it, so the delivery lead never cites a stale run while the original stays readable.

Not included: file-diff inspection tools beyond the run's change list, artefact packaging, deliverable issuance, any dataset/query/calculation execution.

## 5. State & Rules

**Workspace lifecycle.** A case has no directory until the analyst places a file for it. Paths are relative to the workspace root; escaping the root is refused. The run's working directory is always the workspace root (Docker's `WorkingDir` is relative to the container root and is echoed back in `ProcessConfig`; Jupyter addresses everything by path relative to the server root).

**Run lifecycle.** `running` → `succeeded` (`exit_code = 0`) | `failed` (`exit_code ≠ 0`) | `cancelled` (simulator choice, recorded only when an explicit cancel capability is exposed; otherwise omit) | `timed_out` (simulator choice — GNU/coreutils convention maps a timeout to exit code 124; mark as local policy, not a Docker fact). Runs are synchronous: the call that starts a run returns the finished record, so exit status is known before the delivery lead is asked to cite it. Exit-code semantics follow the shell: 0 success, non-zero failure, 127 command not found, 126 not executable. The outcome vocabulary mirrors GitHub Actions' documented `conclusion` set only in spirit (success/failure/cancelled/timed_out); Workbench must not adopt `queued`/`in_progress` states, because nothing is scheduled here.

**Input pinning.** At start the run freezes the workspace snapshot: every file present with its revision reference, `sha256` and cited upstream reference. A run therefore always names dataset/query/calculation provenance indirectly — through the `source_reference` values on the files it consumed — which is how ReportDesk can confirm the run matches dataset version 2 rather than version 1. A caller assertion cannot override the snapshot: if the analyst claims a run used a file revision whose checksum differs from the snapshot, the snapshot wins and the claim is refused.

**Changed-file detection.** The workspace is snapshotted (path → sha256, size) immediately before and after the command; the run's change list contains `added`, `modified` and `deleted` entries only. Files untouched by the command are not listed. A run that writes nothing reports an empty change list, and that is a legitimate, visible outcome — not an error.

**Failure and recovery.** A non-zero exit is a real failure with its own error text; the failed run, its captures and its change list stay readable forever and are never rewritten. Recovery path: correct or replace the input file (new revision), then run again — the new run is a separate record that may name the failed one as `supersedes_run_reference`, and the failed run is marked superseded with a stated reason. Where the failure is caused by a program defect rather than input, the analyst replaces the program file (a new revision of `analyze.py`) and reruns; the earlier program revision stays readable. Deleting the only evidence of a bad run is not a path: a run is voided with a reason, not deleted. Captures are immutable; an oversized capture is truncated with `truncated = true` and its original byte count preserved, so the delivery lead can see that text was withheld.

**Time rules.** All instants stored UTC and rendered America/Chicago (CDT, UTC−5) for the operator; workshop hours 08:30–17:30 local Monday–Friday are a display/reporting convention, not a hard gate on running a command — the brief supplies no such gate, and inventing one would block a legitimate late run. Durations are whole milliseconds derived from recorded start and end instants, not estimated.

**Opening state.** At `2026-07-20T14:00:00+00:00` Workbench holds **zero** workspaces, zero files and zero runs: nothing has been registered, queried, run or delivered. No case reference, file name, exit code, run reference or output text is fixed by the shared facts; the case reference is obtained from BriefDesk at step 1 and the file names/contents come from the analyst's own handover from QueryBench and CalcDesk. A later failed or successful run is created only through the normal workflow at its proper time.

**Unknown / left to Draft.** (i) The runnable program set: the simulator cannot execute arbitrary Python, so it needs a documented, small analysis-program contract whose output is derived from the workspace's input files (a declared input CSV with expected columns, an output directory, a per-terminal CSV and chart image per terminal). The required behaviour — a missing or renamed expected column must exit non-zero with a readable stderr naming the column, and corrected input must change the generated figures — is a **simulation adaptation**, not a vendor fact. (ii) Whether a workspace can be re-keyed when the analyst typed the wrong case reference (recommended: no — void the workspace's files and start under the correct reference). (iii) Size/timeout limits and the maximum retained capture bytes.

## 6. Reference Data

Small closed catalogs the operator must not invent:

| Catalogue | Representative entries | Needed by |
|---|---|---|
| `run_status` | `running`, `succeeded`, `failed`, `cancelled`, `timed_out` | reading a run, listing runs, ReportDesk's "run passed" check |
| `change_kind` | `added`, `modified`, `deleted` (mapped from Docker Kind 1/0/2) | interpreting a run's file effect |
| `stream` | `stdout`, `stderr` | reading run output |
| `content_kind` / `format` | `text`, `base64` (Jupyter's file `format` values) | placing and reading files |
| `media_type` | `text/csv`, `text/x-python`, `image/png`, `application/json`, `text/plain` | file listing and the generated-file check |
| `run_refusal_code` | `workspace_not_found`, `case_reference_invalid`, `command_not_found`, `run_in_progress`, `path_outside_workspace`, `output_limit_exceeded` | refusing a run or a placement without inventing prose codes |
| `void_reason_code` | `wrong_input_file`, `wrong_case_reference`, `superseded_by_rerun`, `abandoned_premise` | void/supersede paths |

Prerequisite data: the case reference from BriefDesk, and at minimum one input CSV (grouped dwell values in hours with terminal and reason-code columns) and the analysis program file, both placed by the analyst. No seed database, no fixture runs. Workbench keeps **no** copy of the terminal master, reason-code catalog, unit catalog or dataset version catalog — those are peer-owned (DataShelf, CalcDesk); a `source_reference` string is carried verbatim and never validated or converted here.

## 7. Response Examples

Verified source shapes (documented, not simulator responses):

**Docker Engine API v1.43 — `GET /exec/{id}/json`** (exit status readback):
```json
{"CanRemove":false,"ContainerID":"b3e3…","DetachKeys":"","ExitCode":0,"ID":"9f2c…",
 "OpenStderr":true,"OpenStdout":true,"Running":false,"Pid":21732,
 "ProcessConfig":{"entrypoint":"python3","arguments":["analyze.py"],"privileged":false,"tty":false,"user":""}}
```

**Docker Engine API v1.43 — `GET /containers/{id}/changes`** (file effect; 0 Modified, 1 Added, 2 Deleted):
```json
[{"Kind":1,"Path":"/workspace/out/dwell_by_terminal.csv"},
 {"Kind":1,"Path":"/workspace/out/dwell_by_terminal.png"},
 {"Kind":0,"Path":"/workspace/analyze.log"}]
```

**Docker Engine API v1.43 — error body**: `{"message":"No such exec instance: 9f2c…"}`, HTTP 404; 409 for a conflict such as an exec on a non-running container.

**Jupyter Server Contents API v2 — `GET /api/contents/<path>?content=1&type=directory`** (directory listing; `content` omitted when `content=0`, file entries omit `content`):
```json
{"name":"dwell-case","path":"dwell-case","type":"directory","writable":true,
 "created":"2026-07-20T14:12:03Z","last_modified":"2026-07-20T15:02:41Z","mimetype":null,
 "content":[{"name":"analyze.py","path":"dwell-case/analyze.py","type":"file","size":1842,
             "mimetype":"text/x-python","created":"2026-07-20T14:12:03Z",
             "last_modified":"2026-07-20T14:12:03Z","writable":true}],
 "format":"json"}
```
File reads return `type: "file"` with `content`, `format` (`text` or `base64`), `size`, `created`, `last_modified`, `writable`; a missing path returns 404 `{"message":"No such file or directory: <path>","reason":null}`; `PUT /api/contents/<path>` returns 201 on create and 200 on overwrite.

**GitHub REST API, Actions** (run pinned to one exact revision, with a documented outcome vocabulary): a workflow run object carries `id`, `head_sha`, `head_branch`, `run_number`, `run_attempt`, `event`, `status` (`queued`, `in_progress`, `completed`, …), `conclusion` (`success`, `failure`, `cancelled`, `timed_out`, `skipped`, `neutral`, `stale`, `action_required`), `created_at`, `run_started_at`, `updated_at`, `logs_url`, `artifacts_url`; job objects add `started_at`, `completed_at` and per-step `status`/`conclusion`; artifact objects carry `name`, `size_in_bytes`, `created_at`, `expires_at`, `expired`. Job logs download as plain text.

**Limitation.** Workbench's own JSON — workspace read, file revision, run record, capture envelope, change list, pagination and error envelopes — is unverified by any single vendor and is left to Draft. The three shapes above must not be blended into one claimed provider contract; only their field semantics (integer exit code plus running flag, kind-tagged file changes, path/size/mimetype/`last_modified` file entries, run-bound input revision and an outcome vocabulary) are carried into the simulator, and the simulator uses readable enum names and local reference formats rather than Docker exec IDs or commit SHAs.