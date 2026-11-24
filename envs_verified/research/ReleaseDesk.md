## 1. Direction

**ReleaseDesk** — the release coordinator's desk for Trellis 2.4.0 at Arborline Software (Ann Arbor, Michigan): it takes a reviewer's approve verdict and a passing test run that name the *same* commit SHA, assembles candidate 2.4.0 from that revision, publishes numbered release notes naming issue #412 as fixed, and records deferral, supersession or withdrawal the moment the evidence stops covering the head revision. It fills the last gap in the ReleaseTeam ecosystem: nobody currently owns "the evidence covers this exact revision, so notes may go public".

## 2. Overview

One signed-in operator, the release coordinator, works two connected workflows for one version: (a) **assemble and publish 2.4.0** from an approved revision plus a passing run on that same revision, with notes naming the fixed issue; (b) **refuse to publish when coverage breaks** — a later commit on the fix branch, a failed run, a dismissed/superseded verdict — by recording the candidate as superseded or deferred and publishing nothing, then reopening the version for a fresh review and a fresh run. Upstream evidence arrives as operator-recorded readbacks from ReviewGate (verdict) and TestBench (run result); the issue reference `#412` is a string carried in the notes and in the deferral/publish record, not a mirrored issue model.

**Business basis and verified reference model.** Arborline/Trellis are fictional, so no vendor contract exists for ReleaseDesk itself. The local record model is modelled on **GitHub Releases** for the release record and notes (REST API, api version `2022-11-28`: "Create a release", "Update a release", "Generate release notes", "Get a release"), on **GitHub Checks / Actions workflow runs and commit statuses** for the run evidence shape, on **GitHub pull-request reviews** for the verdict shape, and on **GitHub protected-branch rules** ("Require approvals", "Dismiss stale pull request approvals when new commits are pushed", "Require status checks to pass") for the rule that a later commit voids an approval and a run. Version identity follows **Semantic Versioning 2.0.0** (2.4.0 is a MINOR release off 2.3.1); notes sections follow **Keep a Changelog 1.1.0** (`Fixed`); pass/fail counts follow the **JUnit XML** suite attributes (`tests`, `failures`, `errors`, `skipped`). Every one of these is a reference for *shape and rule*, not a claim that GitHub exposes a ReleaseDesk endpoint: GitHub has no "defer", no "supersede candidate", and no pass/fail counts on a workflow run — those are labelled adaptations below.

**Scope.** Release record + notes + evidence coverage + the publish/defer/supersede/withdraw/reopen/correct paths. **Excluded:** writing issues (IssueDesk), pushing commits or opening pull requests (RepoBench), submitting verdicts (ReviewGate), executing tests (TestBench), authoring documentation (DocsLibrary), artefact/asset upload and CDN distribution, and any mirror of peer-internal state.

## 3. Entities

**ReleasePlan** (single seeded record; not writable)
The target release definition the coordinator works against: application `Trellis`, planned version `2.4.0` (semver, tag `v2.4.0`), planned release date `2026-07-24` (America/Detroit local date, the Friday), default branch `main`, previously released version `2.3.1` (the version the reported defect affects), client library `trellis-client` documented per release. The plan is reference data, not a candidate: at `2026-07-20T14:00:00+00:00` **no candidate, no notes and no published 2.4.0 exist**.

**ReviewVerdictRecord** (evidence intake, immutable except for retirement)
The operator's readback of a ReviewGate verdict: `record_id`; `pull_request_number`; `revision` (full 40-hex commit SHA — the *only* revision identity); `verdict` ∈ {`approve`, `request_changes`, `comment`} (GitHub review states `APPROVED` / `CHANGES_REQUESTED` / `COMMENTED`); `reviewer` login; `pull_request_author` login (so a self-approval can be refused even if asserted); `submitted_at` (instant, ≤ current time); `review_id` (peer id, opaque string); `recorded_at`, `recorded_by`; `standing` flag with `retired_reason` (`superseded_by_review`, `dismissed`, `head_moved`, `withdrawn_by_operator`) and `retired_at`. Only a `standing` `approve` on revision R authorizes R.

**TestRunRecord** (evidence intake)
The operator's readback of a TestBench run: `run_id` (peer id); `revision` (full SHA, the run's `head_sha`); `workflow` name (e.g. `ci`); `exit_status` integer (0 = pass); `conclusion` from the GitHub check-run vocabulary {`success`,`failure`,`cancelled`,`timed_out`,`neutral`,`skipped`,`action_required`,`stale`,`startup_failure`}; `passed_count`, `failed_count`, `skipped_count` (non-negative integers); `failing_tests` (array of test identifiers, empty on success); `output_text` (full captured stdout/stderr or log excerpt — the record must keep the output, not a summary); `started_at`, `completed_at` (instants, ≤ current time); `recorded_at`, `recorded_by`; `retired_reason`/`retired_at` when superseded. A run covers exactly its own `revision`; nothing is inherited by another commit.

**RevisionCoverage** (derived, read-only)
For one revision: which standing approve verdict (if any) and which passing run (if any) name it, whether both are present, `covers_current_head` (true only when the revision equals the candidate's recorded head revision), and a `blocking_reasons` list drawn from the closed catalog. This is the object the coordinator must see before assembling and again at publish time.

**ReleaseCandidate**
The version under assembly: `candidate_id`; `version` (`2.4.0`); `revision` (the single SHA all evidence must name); `planned_release_date` (`2026-07-24`); `state` ∈ {`assembled`, `deferred`, `superseded`, `published`}; `approve_verdict_id`, `test_run_id` (the pinned evidence); `notes_draft_id`; `head_revision` (latest head the coordinator has recorded for the branch/PR, used for the coverage re-check); `state_reason_code`, `state_note`, `state_changed_at`; `created_at`, `created_by`; `published_release_id` when published. One live candidate per version: a second `create` for `2.4.0` while an `assembled`/`published` candidate exists is refused.

**ReleaseNotesVersion** (numbered per version)
A notes snapshot: `notes_number` (1, 2, … per version, monotonic — the "numbered notes" identity downstream cites); `version`; `revision` (must equal the candidate revision at publish); `title` (e.g. `Trellis 2.4.0`); `body` (Markdown, sections from the `Added`/`Changed`/`Fixed`/`Security` catalog); `fixed_issues` (array of issue references in the shared `#412` form, unique); `state` ∈ {`draft`, `published`, `withdrawn`}; `created_at`, `updated_at`, `published_at` (null while draft — the GitHub `published_at` nullability); `corrections` (ordered prior-value entries with reason). A draft is invisible to any published read; a published note body may be corrected with a reason and the prior body kept in `corrections` (parity with `PATCH /releases/{id}` allowing edits to a published release's `name`/`body`).

**Release** (the published record downstream reads)
`release_id`; `version`/`tag_name` (`v2.4.0`); `revision` (full SHA — GitHub `target_commitish` given as a commit SHA so the tag is created from that exact commit; note that GitHub ignores `target_commitish` once the tag exists, so the record keeps the SHA as its own authority); `notes_number` + rendered notes; pinned `approve_verdict` summary (reviewer, `review_id`, `submitted_at`) and pinned `test_run` summary (run id, counts, failing tests, output reference); `published_at`; `state` ∈ {`published`, `withdrawn`}; `withdrawal_reason_code`, `withdrawal_note`, `withdrawn_at`, `superseded_by_version`. `fixed_issues` is derived from the published notes and is what makes `#412` "fixed in 2.4.0" upstream; withdrawal removes that standing while keeping the notes readable for audit.

**ReleaseEvent**
Append-only timeline over candidates, notes versions and releases: `event`, `at`, `actor`, `reason`, `previous`, `current`. Local audit metadata only — never part of a peer payload.

## 4. Tools

Local names/signatures are Draft's to finalise; the source endpoint or documented rule each capability rests on is named here.

**Discovery / reference**
- `get_release_reference_data` — returns the `ReleasePlan`, the closed catalogs (verdicts, run conclusions, note sections, deferral and withdrawal reason codes, issue-reference format), the signed-in coordinator and the current America/Detroit instant. Modelled on `GET /repos/{owner}/{repo}` + the static picklists; needed because every write validates against these.
- `get_release_plan` — the single target-release readback (2.4.0, `2026-07-24`, `main`, previous `2.3.1`) so the operator confirms version and planned date before assembling. GitHub parity: `GET /releases/tags/{tag}` returns the release identity before anything is created; here nothing exists yet, so the plan is seeded reference data.

**Evidence intake (peer readbacks — the coordinator records what ReviewGate and TestBench reported)**
- `record_review_verdict` — inputs: pull request number, revision SHA, verdict, reviewer, pull-request author, `submitted_at`, peer `review_id`. Effect: appends a standing verdict and, if an earlier standing verdict existed for the same pull request on a different revision, retires it as `superseded_by_review` (GitHub review list is per PR and per `commit_id`). Refusals: `submitted_at` later than current time; malformed SHA; reviewer equal to pull-request author; duplicate `review_id` for a different revision (idempotent when identical).
- `record_test_run` — inputs: `run_id`, revision SHA, workflow, `exit_status`, `conclusion`, pass/fail/skipped counts, `failing_tests`, `output_text`, `started_at`, `completed_at`. Effect: appends an immutable run record tied to that SHA; re-recording the same `run_id` with corrected counts/output replaces the standing record and keeps the prior values in the event timeline (a mis-keyed revision or swapped counts must be correctable without inventing a second run). Refusals: `completed_at`/`started_at` later than current time; counts inconsistent with `exit_status` (e.g. `exit_status` 0 with `failed_count` > 0 or non-empty `failing_tests`); empty `output_text` on a failed run. Shapes follow the check-run / workflow-run objects, whose `conclusion` vocabulary is documented; counts are an adaptation (see §5).

**Coverage read (the gate, exposed for discovery)**
- `check_revision_coverage` — input: revision SHA. Returns the `RevisionCoverage` view: standing approve verdict + passing run naming that SHA, plus every blocking reason. This is the "discover a valid input" read before `create_release_candidate`, mirroring `GET /commits/{ref}/status` / `GET /commits/{ref}/check-runs` + review state, but the combined judgement is local.

**Candidate lifecycle**
- `create_release_candidate` — inputs: version (`2.4.0`), revision SHA, planned release date, optional notes title. Effects: pins the approve verdict and the passing run whose revisions equal the input SHA and sets state `assembled`. Refusals: no standing `approve` on that SHA; no passing run (`exit_status` 0 / `conclusion` `success`) on that SHA; evidence names a different SHA (return both SHAs); version not in the release catalog; a live candidate for the version already exists; planned date before current local date. This is the ReleaseDesk analogue of a protected-branch merge gate ("Require approvals" + "Require status checks to pass before merging").
- `get_release_candidate` — full readback: state, pinned evidence with revisions, notes draft, head revision, live `RevisionCoverage` recomputed at read time, and timeline.
- `correct_release_candidate` — inputs: candidate id, reason, and any of {revision, planned_release_date, notes title}. Effect: fixes a mis-keyed SHA/date while preserving prior values in the timeline; a revision change re-runs the coverage gate and, if the new SHA has no matching approve+passing run, leaves the candidate `deferred` with `evidence_not_covering_revision`. Refused once published (use withdrawal instead).
- `record_superseding_revision` — inputs: candidate id, `new_revision` SHA, reason (`followup_commit`, `second_report_fix`, `rebase`, `force_push`). Effect: sets `head_revision`, moves the candidate to `superseded` when the new head differs from the pinned revision, blocks any later publish, and leaves the earlier approval and run readable as history. This is the adaptation of "Dismiss stale pull request approvals when new commits are pushed" plus the fact that a check run's `head_sha` no longer matches the PR head.
- `defer_release` — inputs: candidate id, reason code (`evidence_not_covering_head_revision`, `failing_test_run`, `approval_missing_or_dismissed`, `approval_superseded`, `target_date_slipped`, `scope_change`), note. Effect: state `deferred`, publishes no notes, keeps all evidence readable. GitHub has no deferral concept (a release simply stays a draft); flagged as adaptation.
- `reopen_release_candidate` — inputs: candidate id, reason. Effect: returns a `deferred`/`superseded` candidate to `assembled` **only** when a fresh standing `approve` and a fresh passing run both name the candidate's current `head_revision`; otherwise it stays deferred with the blocking reasons. This is the "2.4.0 waits for a fresh review and a fresh test on that revision" recovery path.

**Notes**
- `create_release_notes_draft` — inputs: version, title, body, `fixed_issues[]`. Effect: allocates the next `notes_number` and stores a `draft` (invisible to published reads). Refusals: issue reference not in the shared `#nnn` form; duplicate issue; unknown version; no candidate for the version.
- `update_release_notes_draft` — inputs: notes number, reason, and any of {title, body, `fixed_issues[]`}. Effect: corrects wording or a mis-keyed issue reference before publication; prior values preserved. Refused when the notes version is `published` (a published body is corrected through `correct_published_notes`-style handling — Draft may fold this into `update` with a stricter reason requirement).
- `discard_release_notes_draft` — throws away an abandoned draft without consuming a published number and without touching any published note.

**Publish / readback**
- `publish_release` — inputs: candidate id, notes number, `published_at` (operator clock). Preconditions re-checked at publish, not trusted from creation: candidate `assembled`; `RevisionCoverage` on the candidate revision still shows a standing `approve` and a passing run naming it; candidate revision equals `head_revision`; notes `draft` with ≥1 fixed issue and `revision` equal to the candidate revision. Effects: creates the `Release` (`state` `published`, `published_at` set), marks the notes `published`, sets the candidate `published`. Refusals: any coverage failure (return the blocking reason and the two differing SHAs); notes missing or naming no issue; version already published. This is `POST /releases` with `draft: false` (or `PATCH` `draft: false`) plus the protected-branch gate; GitHub's own draft→publish toggle has no evidence gate, so the gate is local.
- `get_release` — the readback the observable outcome needs: version/tag, revision SHA, notes number + body + fixed issues, pinned verdict (reviewer, review id, submitted_at) and pinned run (run id, counts, failing tests, output), `published_at`, state, withdrawal data. GitHub parity: `GET /releases/{id}` / `GET /releases/latest` returning `tag_name`, `target_commitish`, `body`, `draft`, `prerelease`, `created_at`, `published_at`.
- `list_releases` — discover candidates and published releases by version, state and fixed-issue reference (GitHub parity: `GET /releases` list with pagination).
- `withdraw_release` — inputs: release id, reason code (`superseded_by_version`, `regression_found`, `evidence_invalid`, `version_pulled`), note, optional replacement version. Effect: state `withdrawn`, notes stay readable but stop being public, `#412` no longer stands as fixed in 2.4.0. GitHub parity: `PATCH` with `draft: true` / `DELETE /releases/{id}`; the audit-preserving withdrawal is an adaptation because deletion removes the record.
- `list_release_events` — append-only timeline for one candidate, notes version or release.

Peripheral CRUD (asset upload, prerelease toggles, tag management, `generate_release_notes` auto-drafting) is deliberately omitted.

## 5. State & Rules

**R1 — Same-revision rule (source-grounded).** A version may be assembled only from one revision R where a standing `approve` verdict names `commit_id = R` and a completed run with `exit_status` 0 / `conclusion` `success` names `head_sha = R`. GitHub's protected-branch settings express the same conjunction ("Require approvals" plus "Require status checks to pass before merging", with `required_status_checks.strict` requiring the check to be on the current head); ReleaseDesk enforces it locally because it is the system that decides publish.

**R2 — Verdict scope and stale approval (source-grounded).** A verdict covers one `commit_id` only. A later review on the same pull request naming a different revision retires the earlier verdict as `superseded_by_review`; an explicit dismissal retires it as `dismissed`; a recorded new head retires it as `head_moved`. This mirrors GitHub review `state` (`APPROVED`, `CHANGES_REQUESTED`, `COMMENTED`, `DISMISSED`) and "Dismiss stale pull request approvals when new commits are pushed". A `request_changes` verdict on the candidate revision blocks publishing even if an older approve exists on that same revision — the later review wins (later-submitted `submitted_at`, then later `recorded_at`).

**R3 — Run scope, no inheritance (source-grounded).** Counts, failing test names and output belong to one run and one `head_sha`; a run on another commit never contributes. A failed run on the candidate revision (`exit_status` ≠ 0, or `conclusion` ∈ {`failure`,`timed_out`,`cancelled`,`action_required`,`startup_failure`,`stale`}) removes coverage and forces `defer_release` (`failing_test_run`) or `record_superseding_revision` when a newer commit exists.

**R4 — Supersession on a newer head.** If the maintainer pushes another commit after approval (a follow-up to a second report) or the pull request head otherwise moves, the operator records the new head; the candidate becomes `superseded`, notes stay unpublished, and no publish is possible until a fresh approve and a fresh passing run name that new head and `reopen_release_candidate` succeeds. The release record for a superseded candidate does not exist at all — supersession is not a published-then-withdrawn path.

**R5 — Publish is a re-checked decision.** Coverage is evaluated again at `publish_release`; a candidate assembled at 10:00 that lost its verdict at 11:00 cannot publish. Publishing is refused, never partially applied: no release record, no public notes, candidate unchanged, reason returned. The coordinator, not the reviewer or test operator, makes this call — the evidence is a precondition, never an instruction.

**R6 — Evidence timing.** `submitted_at` and `completed_at` may not be later than the operator's current time; a candidate may not be created before both of its evidence records exist; `published_at` is the operator clock at publish, not a back-dated value. The planned release date `2026-07-24` is descriptive reference data and does not gate publishing — publishing before Friday is permitted and recorded (simulator choice: gating on a future date would make the documented completion path unreachable; Draft must not add a future-event tolerance or clock skew to "fix" this). Future-dated `planned_release_date` values remain legitimate attributes.

**R7 — Correction coverage (adaptation, GitHub-parity where noted).** Mistaken identities and references are correctable, never silently overwritten: a mis-keyed verdict revision is retired and re-recorded; a mis-keyed run revision or swapped pass/fail counts are re-recorded against the same `run_id` with the prior values kept; a mis-keyed candidate SHA or planned date is fixed by `correct_release_candidate` with the coverage gate re-run; a wrong issue reference in unpublished notes is fixed by `update_release_notes_draft`. An unsent notes draft is absent from every published read and can be discarded without consuming a number. A published note body is corrected only with a reason, keeping the prior body (parity with editing a published release's `body` via `PATCH`). No path forces a known-wrong record to be published.

**R8 — Deferral, withdrawal, terminality.** `deferred` publishes nothing and keeps evidence readable; it is recoverable via `reopen_release_candidate` only with fresh evidence on the current head. `published` → `withdrawn` is the terminal path for a shipped version whose evidence fails (regression found, evidence invalid, version pulled); withdrawal keeps notes readable for audit, removes `#412` from the fixed-in-2.4.0 standing upstream, and blocks re-publishing the same version — a replacement requires a new version. A published release is never silently mutated.

**R9 — One candidate per version.** `2.4.0` has at most one live candidate and at most one published release; notes numbers increase monotonically per version.

**R10 — No peer obligations.** ReleaseDesk does not assert issue state, verdicts or run outcomes it has not been given, and its event metadata (record ids, actor, recorded_at) never enters a peer payload. It carries only the issue reference, revision SHAs, documentation version if echoed in notes, the verdict and the run result across the boundary, exactly as the shared contract states. **Unverified:** whether the coordinator should independently verify `#412`'s accepted state upstream — IssueDesk's read surface is not part of this environment, so ReleaseDesk validates only the reference form and uniqueness.

## 6. Reference Data

| Table | Representative entries | Needed by |
|---|---|---|
| Release plan (seeded, single row) | version `2.4.0`, tag `v2.4.0`, planned date `2026-07-24`, branch `main`, previous version `2.3.1`, app `Trellis`, library `trellis-client` | `get_release_plan`, `create_release_candidate`, notes title |
| Verdict values (GitHub review states) | `approve` (APPROVED), `request_changes` (CHANGES_REQUESTED), `comment` (COMMENTED) | `record_review_verdict`, coverage |
| Run conclusions (GitHub check-run vocabulary) | `success`, `failure`, `cancelled`, `timed_out`, `neutral`, `skipped`, `action_required`, `stale`, `startup_failure` | `record_test_run`, coverage |
| Coverage blocking reasons | `no_standing_approve`, `approve_names_other_revision`, `no_passing_run`, `run_names_other_revision`, `run_failed`, `verdict_dismissed`, `head_moved`, `candidate_not_assembled` | `check_revision_coverage`, publish refusals |
| Deferral reason codes | `evidence_not_covering_head_revision`, `failing_test_run`, `approval_missing_or_dismissed`, `approval_superseded`, `target_date_slipped`, `scope_change` | `defer_release` |
| Withdrawal reason codes | `superseded_by_version`, `regression_found`, `evidence_invalid`, `version_pulled` | `withdraw_release` |
| Notes sections (Keep a Changelog) | `Added`, `Changed`, `Deprecated`, `Removed`, `Fixed`, `Security` | `create/update_release_notes_draft` |
| Issue reference format | `#` + decimal (e.g. `#412`), unique within notes | notes draft validation |

Prerequisite data at `2026-07-20T14:00:00+00:00`: the plan row and the catalogs above only. **No** candidate, notes draft, verdict record, run record or release exists — the reviewer's verdict and the build operator's run must arrive through the normal workflow, and `#412` is not yet fixed anywhere. Peer-owned values (verdicts, runs, head SHAs) are mutable upstream and arrive only as recorded readbacks; the catalogs are static and cannot be extended by a caller.

## 7. Response Examples

Verified **source shapes** (GitHub REST API, api version `2022-11-28`, documentation: "Releases", "Checks", "Actions workflow runs", "Pull request reviews", "Commit statuses"). These illustrate the fields ReleaseDesk's local records must preserve — they are not ReleaseDesk envelopes.

Release (published) — note `target_commitish` accepting a commit SHA and `published_at` being non-null only after publishing:

```json
{
  "id": 187654321, "tag_name": "v2.4.0", "target_commitish": "9f2c1e4b7a0d5c8e1f3b6a9d2c4e7f0a1b3c5d6e",
  "name": "Trellis 2.4.0", "body": "## Fixed\n* Month-end shift roster export no longer returns an empty CSV (#412)\n",
  "draft": false, "prerelease": false,
  "created_at": "2026-07-24T14:55:00Z", "published_at": "2026-07-24T15:02:11Z",
  "author": {"login": "release-coordinator", "type": "User"}, "assets": []
}
```

Draft release (same object, `published_at` omitted/null, `draft: true`) — the consequential nullability to preserve. `POST /releases/generate-notes` returns only `{"name": "...", "body": "..."}`; GitHub autolinks `#412` in the body but does not verify the issue.

Check run (source of `head_sha`, `status`, `conclusion`, `output`):

```json
{
  "id": 4411, "name": "full test suite", "head_sha": "9f2c1e4b7a0d5c8e1f3b6a9d2c4e7f0a1b3c5d6e",
  "status": "completed", "conclusion": "success",
  "started_at": "2026-07-20T15:10:04Z", "completed_at": "2026-07-20T15:19:47Z",
  "output": {"title": "full test suite", "summary": "412 passed, 0 failed", "text": "…", "annotations_count": 0},
  "pull_requests": [{"number": 118, "head": {"ref": "fix/412-month-end-export", "sha": "9f2c1e4b7a0d5c8e1f3b6a9d2c4e7f0a1b3c5d6e"}}]
}
```

Workflow run (`GET /repos/{owner}/{repo}/actions/runs/{run_id}`) carries `head_sha`, `run_attempt`, `status`, `conclusion`, `run_started_at`, `updated_at`, `logs_url` — **no pass/fail counts and no failing-test names**; those come from the JUnit report (`tests`, `failures`, `errors`, `skipped`). Recording counts and failing test names on the run is therefore a **labelled adaptation**, not a GitHub field.

Combined commit status: `{"state": "success", "total_count": 1, "statuses": [{"context": "ci/full-suite", "state": "success", "created_at": "...", "updated_at": "..."}]}` — the per-commit status read that justifies keying everything to one SHA.

Pull-request review (verdict source): `{"id": 908877, "user": {"login": "code-reviewer"}, "state": "APPROVED", "body": "...", "commit_id": "9f2c1e4b7a0d5c8e1f3b6a9d2c4e7f0a1b3c5d6e", "submitted_at": "2026-07-20T15:02:00Z", "author_association": "MEMBER"}`. A new `commit_id` review supersedes the standing one for the earlier SHA; `DISMISSED` is a state, not a deletion.

**Unverified / left to Draft:** ReleaseDesk's own record, list, pagination and error JSON (no public specification exists for it); the exact wording of coverage-refusal errors; whether a `prerelease` flag or asset list is modelled at all (recommended: omit). GitHub's release object in recent versions also carries an `immutable` flag and `make_latest` on create; both are version-uncertain from memory and should not be modelled.