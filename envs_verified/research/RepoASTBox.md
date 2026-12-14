## 1. Direction

`RepoASTBox` — the Release Engineer's virtual Git monorepo and Python AST analyzer for `/repos/checkout-gateway/`. It fills the ecosystem's **code-fact gap**: nothing else in `KubeChronicle` can state *what changed between `a19b044` (`v2.13.4`) and `c8f41a2` (`v2.14.0`)*, prove `wal_autocheckpoint` moved from `1000` to `0` at the AST level, or stage `v2.14.1` with `wal_autocheckpoint = 1000`.

## 2. Overview

One signed-in Release Engineer operates a self-contained virtual repository rooted at `/repos/checkout-gateway/`: three-or-more seeded commits with refs `main`/`v2.14.0` → `c8f41a2` and `v2.13.4` → `a19b044`, a mutable working tree, an AST index built with Python's real `ast.parse`, and a deterministic offline check runner. Two connected workflows: (a) **attribute the code fact** — `git_log_commits` → `git_diff_revisions a19b044 c8f41a2` → `ast_symbol_search wal_autocheckpoint` → `grep_files`/`read_file`; (b) **stage the hotfix** — `edit_file` (`wal_autocheckpoint = 1000`, retry amplification reverted) → `diff_files` → `run_repo_check` (must pass) → `stage_hotfix_patch` creating branch `hotfix/v2.14.1`, commit, and tag `v2.14.1` marked *staged, not promoted*.

Scope exclusions (out of this member's facts, deliberately absent): live cluster/pod/PVC/CronJob state, telemetry reads, permits/quarantine, incident narrative. In particular, the CronJob manifest in the repo is *desired state only*; `cron/wal-log-compactor` actually being `suspended: true` is `ClusterControl`'s fact and is not derivable here.

**Research limitation.** There is no vendor product or public OpenAPI spec behind this member: the object under study is a simulated Git repository plus the Python standard library's `ast`. Grounding used, from public documentation (no web access in this run): git 2.x manual pages `git-log(1)`, `git-diff(1)`, `gitrevisions(7)` (abbreviated object names, `rev1..rev2`), `git-cat-file(1)`/`git-hash-object(1)` (object content addressing, 40-hex SHA-1, `blob <len>\0` prefix); the Python 3 Language Reference / `ast` module reference (`ast.parse`, node fields `lineno`/`col_offset`/`end_lineno`, `ast.Assign`, `ast.FunctionDef`, `ast.ClassDef`, `ast.Constant`, `ast.walk`, `ast.get_docstring`, `ast.unparse`); SQLite `PRAGMA wal_autocheckpoint` documentation (default `1000` pages; `0` disables automatic checkpointing); ripgrep's `-n`/line-oriented match reporting; Helm v3 `values.yaml` and Kubernetes manifest conventions. **All tool names, argument signatures, response envelopes, error codes and state layout are simulator-local adaptations chosen by Draft**, not vendor endpoints; verified facts below are Git/Python/SQLite *semantics and formats*.

## 3. Entities

Six entities. Field lists preserve documented primitives; identifiers/status catalogues are Draft's.

**1. Repository (root)** — single seeded repository, `root_path: "/repos/checkout-gateway"`, `default_branch: "main"`, `head: c8f41a2`, `layout` (`monorepo`), `vcs: "git"`, `remote: none` (offline adaptation: no fetch/push/PR operations exist). Owns: commits (immutable), refs/branches/tags, the working tree (mutable), and the AST index derived on demand.

**2. Commit** — immutable object. Fields with verified semantics: `sha` (40 lowercase hex; abbreviated form is a **unique prefix**, per `gitrevisions(7)`; the brief fixes prefixes `a19b044` and `c8f41a2`), `parents` (0..n shas), `tree_sha`, `author`/`committer` `{name, email, iso8601_with_offset}`, `message` (subject + optional body; subject = first line), `tags` (e.g. `["v2.14.0"]`), `paths_touched`/stats (derived). Scenario-fixed content: `c8f41a2` = `v2.14.0`, parent `a19b044`; `a19b044` = `v2.13.4`. Ordering: reverse chronological by commit timestamp (newest first), matching `git log` default.

**3. Tree entry / Blob at a revision** — `{path (repo-relative, no leading "/"), type: file|dir, mode (100644/100755/120000/040000), size_bytes, blob_sha (40 hex; content-addressed as `sha1("blob " + len + "\0" + bytes)`, the real Git scheme), revision}`. Revisions that can be named anywhere: branch (`main`), tag (`v2.13.4`), full/abbreviated sha, and `HEAD` (`HEAD` = tip of current branch = `c8f41a2` at opening). `rev:path` addressing (e.g. `c8f41a2:src/storage/wal_writer.py`) is supported per `gitrevisions(7)` for read-only access.

**4. PythonSymbol (AST record)** — produced by real `ast.parse` over a file's text at a revision. `{path, revision, name, qualname, kind, lineno, col_offset, end_lineno, signature?, value?, annotation?, decorators?}`. Kinds and their documented node sources: `class` (`ast.ClassDef.name`), `function` (`ast.FunctionDef`), `async_function` (`ast.AsyncFunctionDef`), `method` (a `FunctionDef` inside a class body), `constant`/`assignment` (`ast.Assign`/`ast.AnnAssign` whose target is an `ast.Name`, `value` rendered from `ast.Constant.value`), `import` (`ast.Import`/`ast.ImportFrom`). `signature` lists parameter names (`posonlyargs`, `args`, `vararg`, `kwonlyargs`, `kwarg`); default values are **not** evaluated. Consequential consequence of using `ast.parse`: comments, string-literal-only matches and non-Python files are invisible to AST search (that is what `grep_files` is for), and a syntactically invalid file yields no symbols for that file.

**5. RepoCheckRun** — `{check_run_id, revision|"working_tree", started_at/current_time, overall: passed|failed, results: [{check_id, status: passed|failed|skipped, message, path?, lineno?}], created_by: "release-engineer"}`. Read-only against the code; recording the run mutates only the repository's own run log.

**6. HotfixStaging (staged patch record)** — `{branch, base_sha, head_sha, tag, version, files_changed, diff, check_run_id, status: "staged"}`. Explicitly **not** deployment: `status` never becomes `deployed`/`promoted` here, and staging creates no cluster, telemetry, or permit fact. A later promotion belongs to `ClusterControl`/`ChangeGate` in their own environments.

## 4. Tools

Eleven operations, matching the assigned enumeration (the member's explicit list is authoritative; no extra CRUD/getters added). Names/signatures are local; envelope and error codes are Draft's.

- **`git_log_commits`** — read-only history listing. Inputs: `ref` (default `HEAD`), `max_count` (default 20, 1–100), `path` (optional path filter, history-limiting). Effect: none. Output: commits newest-first with full + short sha, parents, author/committer with `-06:00` offset, subject, tags. Refusals: unknown ref; **ambiguous abbreviated sha** (report candidate shas, per `gitrevisions(7)`); `max_count` out of range.
- **`git_diff_revisions`** — the primary attribution tool. Inputs: `base` (required), `head` (default `HEAD`), `path` (optional), `context_lines` (default `3`, 0–20 — Git's own default context). Effect: none. Output: `{base_sha, head_sha, files: [{path, status: added|modified|deleted, additions, deletions, binary, patch}], stats, truncated}` where `patch` is GNU/Git unified format (`diff --git a/… b/…`, `index <old>..<new> <mode>`, `--- a/…`, `+++ b/…`, `@@ -l,s +l,s @@`). Refusals: unknown/ambiguous revision. **Not an error**: `base == head` returns `files: []` and empty stats (Git exits 0), so a mistaken "no change" query is visibly correct rather than failing.
- **`ast_symbol_search`** — real `ast.parse`-backed symbol/config search. Inputs: `query` (name or dotted `Class.method`; case-sensitive, exact or optional prefix), `path` (file or directory, default `src`), `revision` (default `working_tree`), `kinds` (subset of the six kinds). Effect: none. Output: symbol records (see entity 4) plus `files_scanned` and `parse_errors: [{path, lineno, message}]` for files that fail to parse (other files still return results). Refusals: `regex`/wildcards not supported → error; path outside repo; no `.py` in path → empty result with a note, not an error.
- **`list_directory`** — read-only. Inputs: `path` (default `/` i.e. repo root), `revision` (default `working_tree`), `depth` (default 1, 1–3). Output: entries with type/size/mode, sorted by path. Refusals: path not found; path is a file; depth out of range.
- **`grep_files`** — line-oriented literal/regex scan (complements AST search: catches comments, YAML/Helm values, and pytest names). Inputs: `pattern` (Python `re` syntax), `path` (default root), `revision`, `include` (glob, default `*`, e.g. `*.py`, `*.yaml`), `case_sensitive` (default `true`), `max_matches` (default 200). Output: `[{path, line, column, text}]` sorted by path then line, plus `truncated`. Refusals: invalid regex (with compiler message); binary files skipped silently-with-notes.
- **`read_file`** — read-only. Inputs: `path` (required), `revision` (default `working_tree`), `start_line`/`end_line` (1-based inclusive, optional). Output: full text, `line_count`, `blob_sha`, `encoding: utf-8`. Refusals: not found; outside repo root; binary/undecodable; range out of bounds.
- **`edit_file`** — the patch tool. Inputs: `path`, `old_string`, `new_string`, optional `content_sha` guard (from `read_file`, detects stale edits). Effect: working tree only; returns a unified diff of the single change and the new `blob_sha`. Refusals (all with no mutation): file not found; `old_string` absent (0 matches); **`old_string` not unique (>1 matches, report count)**; `old_string == new_string` (no-op); `content_sha` mismatch. Local convention flagged: uniqueness-of-anchor replacement is a simulator choice mirroring editor tooling, not a Git feature.
- **`write_file`** — Inputs: `path`, `content`, `overwrite` (default `false`), `create_dirs` (default `false`). Effect: create/replace in working tree only; never writes a commit. Refusals: `path_exists` without `overwrite`; missing parent without `create_dirs`; outside repo root. Never accepts a revision (working tree only), so history cannot be rewritten.
- **`diff_files`** — working-tree review tool. Inputs: `path_a` + optional `revision_a`, `path_b` + optional `revision_b` (either side may be `working_tree`, `HEAD`, a sha/tag), `context_lines` (default 3). Typical use: `path_a="src/storage/wal_writer.py", revision_a="HEAD"` vs `path_b="src/storage/wal_writer.py"` → the pending hotfix diff. Output: same file/patch shape as `git_diff_revisions`. Refusals: either side not found; unknown revision.
- **`run_repo_check`** — deterministic, offline check runner (no network, no pip, no external helm/kubectl; syntax check is Python's own `compile()`, YAML parsed deterministically). Inputs: `revision` (default `working_tree`; a commit sha checks that immutable tree read-only), `checks` (optional subset of the four check ids in §6). Effect: appends a `RepoCheckRun`; never mutates files, refs, or other members' facts. Output: per-check `passed|failed` with message + `path`/`lineno`, and `overall`. Consequence fixed by the case: on the opening working tree `/ v2.14.0`, `wal-autocheckpoint` **fails** (`wal_autocheckpoint` is `0`); after the hotfix edit it passes.
- **`stage_hotfix_patch`** — the terminal write operation. Inputs: `branch` (default `hotfix/v2.14.1`), `base_revision` (default `HEAD`), `message` (required), `version` (default `2.14.1`), `tag` (default `v2.14.1`). Preconditions: working tree is dirty in the patched paths; **the most recent `run_repo_check` for the current working tree state passed and is newer than the last `edit_file`/`write_file`**; branch and tag do not already exist; `base_revision` resolves to a commit. Effect: creates a commit from the working tree on `branch`, creates a lightweight tag `v2.14.1` at it (tag objects are local choice), records `HotfixStaging{status: "staged"}`, leaves `main` at `c8f41a2`, leaves the working tree at the staged content. Refusals: `check_failed`/`check_stale` (message names the failing check ids), `no_changes`, `branch_exists`, `tag_exists`, `unknown_revision`. Staging a correction creates a **new commit on the same branch** (no amend, no forced tag move); moving `v2.14.1` requires an explicit `move_tag: true` and is reported as a moved tag (simulator choice).

## 5. State & Rules

- **Opening state (09:00 MDT = `2026-08-18T15:00:00Z`).** `main` → `c8f41a2` (tag `v2.14.0`); tag `v2.13.4` → `a19b044`; working tree **clean and identical to `c8f41a2`**; no `hotfix/*` branch; no `v2.14.1` tag; no `RepoCheckRun` yet. Nothing is patched, staged or promoted. Neither commit is future-dated (both authored before the opening instant).
- **Immutability boundary.** `edit_file`/`write_file`/`diff_files`/`run_repo_check` act on the working tree; `git_log_commits`/`git_diff_revisions`/`ast_symbol_search`(with `revision`)/`read_file`/`grep_files`/`list_directory` are read-only. No operation rewrites an existing commit, deletes history, or force-pushes. Only `stage_hotfix_patch` creates a commit, and only on a new branch.
- **Source-grounded code fact the member must be able to establish.** In `c8f41a2` relative to `a19b044`, `/repos/checkout-gateway/src/storage/wal_writer.py` changed the checkpoint setting from `1000` to `0` and enlarged the retry path (attempts increased with reduced/absent backoff — the brief's "retry amplification"; the exact numeric retry constants are a scenario choice and must appear in the diff). SQLite documents that `PRAGMA wal_autocheckpoint = 0` disables automatic checkpointing (default `1000` pages), which is why the hotfix restores `1000`. `ast_symbol_search(query="wal_autocheckpoint", revision="c8f41a2")` must find a module-level assignment whose literal value is `0`; the same query at `a19b044` (or `HEAD` after the patch) must yield `1000`. This AST/grep/diff finding is the *only* root-cause claim RepoASTBox owns; error rates, PVC utilization and CronJob suspension are other members' facts and must not be asserted here.
- **Check gate (the authoritative staging precondition).** `stage_hotfix_patch` requires a passing, non-stale `run_repo_check`. This makes "patch then verify then stage" the only successful order and gives a deterministic failure path (`check_stale`, `check_failed`) for an operator who stages the unpatched tree.
- **Time.** The repository clock equals the shared `current_time` (defaults to `2026-08-18T15:00:00Z`). Commit author/committer timestamps for new commits use that instant rendered with the `America/Denver` offset (`-06:00`), matching Git's own `%aI`-style offset format; no commit may be created with a timestamp before its parent's. No clock-skew tolerance and no future-dated backdating input exists (the operator cannot supply timestamps).
- **Determinism.** All listings sorted (paths lexicographically, commits newest-first, grep results by path then line), bounded outputs report `truncated: true` rather than random sampling, no wall-clock/id randomness: check ids and staging ids derive from content hashes / monotonic counters (Draft's choice). Identical inputs on identical state produce identical output.
- **Correction and mistaken-input coverage.** Wrong revision → `unknown_revision`/`ambiguous_revision` with candidates. Diff of a revision against itself → success + empty file list (not an error). Wrong patch value (e.g. `100` or a typo'd name) → a second `edit_file` (or `write_file` with `overwrite`) corrects the working tree; the failed `run_repo_check` remains in the run log as evidence. Edit anchored on a duplicated string → refused with match count, no partial write. Unsaved draft (`edit_file` done, nothing staged) is simply working-tree divergence visible through `diff_files`; it is absent from history and from every other member. A wrongly staged hotfix cannot be "dispatched": it stays a staged commit; the correction path is a new commit on the branch, with tag movement only on explicit request. Requests to touch cluster, telemetry, or to "promote"/"deploy" are refused as unsupported operations — RepoASTBox has no such effect.
- **Handoff semantics (fixed by the shared contract, not redefined here).** Downstream evidence from this member = commit `c8f41a2`, path `/repos/checkout-gateway/src/storage/wal_writer.py`, the `1000 → 0` (`wal_autocheckpoint`) finding, the passing check status, and the staged `v2.14.1` branch/tag. Those references are carried by operators, not by integration: no other member's database is readable here, and this environment needs no other environment to complete.

## 6. Reference Data

**Seeded refs and commits** (all timestamps `America/Denver`, `-06:00`; full shas are seeded literals whose first seven hex chars are fixed by the brief — the exact 40-hex tails are a scenario choice):

| ref / tag | sha (full) | short | subject | authored |
|---|---|---|---|---|
| `main`, `HEAD`, `v2.14.0` | `c8f41a2b6d94e07a1c3f5d8e2b4a6c9f0d1e7358` | `c8f41a2` | `perf(wal): reduce checkpoint stalls under load` | 2026-08-16T16:41:00-06:00 |
| `v2.13.4` | `a19b0447f3c1a8d2e94b05c6f7a81d3e5b09c241` | `a19b044` | `release: v2.13.4` | 2026-08-03T11:24:00-06:00 |
| ancestor (optional) | seeded | — | `release: v2.13.3` | 2026-07-27T15:02:00-06:00 |

**Seed file tree** (representative; exact bytes/line numbers are Draft's, but the two `wal_writer.py` versions must differ as stated):

| path | purpose | `c8f41a2` vs `a19b044` |
|---|---|---|
| `src/storage/wal_writer.py` | module-level `wal_autocheckpoint = 0` (was `1000`), `retry_max_attempts` raised, `class WALWriter` with `append`, `_apply_pragmas`, `_retry_append` | **changed — the case's code fact** |
| `src/storage/ledger.py` | ledger writes; additive only | unchanged |
| `src/api/handlers.py` | HTTP handlers that surface 500/503 on storage failure | unchanged |
| `helm/checkout-gateway/values.yaml` | `image.tag` / `walAutocheckpoint` values | tag `v2.13.4` → `v2.14.0` |
| `helm/checkout-gateway/Chart.yaml` | chart metadata | unchanged |
| `k8s/checkout-prod/deployment.yaml` | `checkout-gateway` image tag | tag `v2.13.4` → `v2.14.0` |
| `k8s/checkout-prod/cronjob-wal-log-compactor.yaml` | desired-state CronJob manifest (`schedule`, `suspend: false`) | unchanged; **live suspension is ClusterControl's fact** |
| `tests/test_wal_writer.py` | deterministic unit tests for pragma application and retry bound | updated with retry change |
| `pyproject.toml`, `README.md`, `.gitignore` | packaging/docs | unchanged |

**Check catalogue for `run_repo_check`** (4 guidelines; ids local, semantics fixed):

| check_id | verifies | behaviour on opening tree |
|---|---|---|
| `py-syntax` | every `.py` compiles via `compile(source, path, "exec")` | pass |
| `wal-autocheckpoint` | `/repos/checkout-gateway/src/storage/wal_writer.py` module assignment `wal_autocheckpoint` is an `int` ≥ 1 **and equals `1000`**; SQLite rationale: `0` disables automatic checkpointing | **fail** (value `0`, reports path + lineno); pass after hotfix |
| `manifest-pinning` | `helm/.../values.yaml` and `k8s/.../deployment.yaml` parse as YAML and pin `image.tag` matching `vX.Y.Z`; CronJob manifest has non-empty `schedule` | pass |
| `staging-gate` (policy, not code mutation) | required before `stage_hotfix_patch`: no destructive SQL (`DROP`/`TRUNCATE`) or deletion of `pvc-ledger-wal-01` introduced under `migrations/`/`k8s/`; staging ≠ promotion | pass (and refuses a violating patch) |

**Documentation constants referenced by checks** (SQLite): `wal_autocheckpoint` default is `1000` pages; `0` disables automatic checkpointing. PVC quota `64.0 GiB`, current `63.04 GiB` (`98.5%`) are `ClusterControl`'s reference values, listed only to mark the boundary — they are not seeded here.

## 7. Response Examples

No vendor response spec exists for this member (virtual Git + Python `ast`), so **all JSON envelopes, pagination/truncation flags and error bodies are Draft's**; only the primitives below are documented formats. Verified units: `sha` = 40 lowercase hex, short = unique 7-hex prefix (Git's `core.abbrev=auto` in git ≥ 2.11 may lengthen automatically — the brief's 7-char forms are used here as the fixed display width); sizes in bytes; timestamps ISO-8601 with numeric offset; unified-diff hunks `@@ -oldStart,oldCount +newStart,newCount @@`.

Git unified diff fragment for the case (format verified by `git-diff(1)`; line numbers/content are Draft's layout — the two consequential lines must both be visible, one as `-` and one as `+`):

```
diff --git a/src/storage/wal_writer.py b/src/storage/wal_writer.py
index 3b1f0e2..9d4c7a1 100644
--- a/src/storage/wal_writer.py
+++ b/src/storage/wal_writer.py
@@ -3,8 +3,8 @@
 import sqlite3
 
-wal_autocheckpoint = 1000
-retry_max_attempts = 3
+wal_autocheckpoint = 0
+retry_max_attempts = 8
```

`ast_symbol_search` record shape for the same fact (fields are the documented `ast` node attributes; envelope local):

```json
{"path": "src/storage/wal_writer.py", "revision": "c8f41a2",
 "name": "wal_autocheckpoint", "kind": "constant", "value": 0,
 "lineno": 5, "col_offset": 0, "end_lineno": 5, "end_col_offset": 23}
```

`git_log_commits` field mapping (documented `git log --pretty=format` placeholders — `%H %h %P %an %ae %aI %s` + `%(describe:tags)`): `sha`, `short_sha`, `parents[]`, `author.name`, `author.email`, `authored_at` (`2026-08-16T16:41:00-06:00`), `subject`, `tags[]`. `git_diff_revisions` per-file `patch` uses the fragment format above; `status`, `additions`, `deletions` correspond to the `--numstat`/`--name-status` notions.

Unverified/left to Draft: success and error envelopes, list paging or `truncated` semantics, error codes (`unknown_revision`, `ambiguous_revision`, `path_exists`, `check_failed`, `check_stale`, `branch_exists`, `tag_exists`, `no_changes`), check-run and staging-record JSON, and whether `read_file` returns a numbered or raw body.

**Conflicts:** none material. Boundaries worth restating so they are not breached at build time: promotion of `v2.14.1` and restoration of `WHK-PARTNER-09` occur **only** after other members' events, and RepoASTBox's staging never asserts deployment; the live `suspended: true` CronJob state is not a repository fact.