# ReleaseTeam

## Workflow

The release coordinator at Arborline Software in Ann Arbor, Michigan wants to publish Trellis 2.4.0 — the shared volunteer shift-scheduling application — on Friday 24 July 2026. A version may only be published for one revision that a reviewer approved and that a test run exercised, both on that same commit. At the start, issue #412 (month-end shift roster export returns an empty CSV on Trellis 2.3.1) has just been reported, no branch or pull request exists, the trellis-client 2.4 documentation is published but has not been read for this change, and 2.4.0 has no release candidate.

1. **IssueDesk.** The triage coordinator confirms the report, records reproduction steps and the affected version, and moves issue #412 to accepted. The maintainer reads the accepted issue and carries its issue reference forward.

2. **RepoBench.** The maintainer creates branch fix/412-month-end-export from main, inspects the worktree, the staged diff and the commit history, commits the change, and opens a pull request that cites issue #412. The pull request names one head revision and one base revision as commit SHAs.

3. **DocsLibrary.** While preparing the change the maintainer opens the published trellis-client 2.4 documentation version and reads the documented month-end and date-range semantics, so the fix follows the current documented behaviour rather than an older doc version; the pull request notes which documentation version was used.

4. **ReviewGate.** A reviewer other than the author opens the pull request, reads the diff at that head revision, and records an approve verdict bound to that revision.

5. **TestBench.** The build operator runs the full test suite against the same head revision. The run record captures exit status, pass and fail counts, failing test names and the full output, keyed to that revision.

6. **ReleaseDesk.** The release coordinator builds candidate 2.4.0 from the approved revision plus its passing run, checks that both name the same revision, and publishes release notes that list issue #412 as fixed. IssueDesk then shows #412 as fixed in 2.4.0.

7. The work is complete when the published 2.4.0 release record in ReleaseDesk can be read with its notes, revision and test run, and the issue in IssueDesk no longer sits open.

## Member cooperation

- **IssueDesk → RepoBench.** After triage accepts the report, the maintainer reads issue #412 and puts that exact reference on the pull request; the later release notes resolve the same case through it.
- **DocsLibrary → RepoBench.** The maintainer reads the published trellis-client 2.4 documentation version before finalising the change. The documented meanings it supplies — ISO 8601 calendar dates and month-end-inclusive ranges — are what the staged diff must satisfy, and the documentation version is cited on the pull request.
- **RepoBench → ReviewGate.** The pull request hands over the head revision SHA and the base revision SHA. The reviewer identifies the case by pull request plus revision, and the verdict covers that revision only; the author cannot approve their own change.
- **RepoBench → TestBench.** The test operator runs the suite on the head revision named by the pull request. Pass and fail counts, failing test names and output belong to that run and that revision; nothing is inherited by a later commit.
- **ReviewGate → ReleaseDesk** and **TestBench → ReleaseDesk.** The release coordinator accepts only an approval and a passing run that name the same revision. The coordinator, not the reviewer or the test operator, decides publish or defer, and only that decision makes release notes public.
- **ReleaseDesk → IssueDesk.** Once notes are published, the release record names the issue and the version, and triage can mark #412 fixed in 2.4.0 against that published record.

Each member chooses its own tool names, argument names and response layout; only the issue reference, revision SHAs, documentation version, verdict and run result cross a boundary.

## Observable outcomes

- **Completed workflow.** ReleaseDesk serves a published 2.4.0 release record — release notes listing #412, the approved revision SHA, the reviewer's approve verdict and the passing run with its counts and output — and IssueDesk shows #412 fixed in 2.4.0. Neither was present at 10:00 local on 20 July.
- **If a later fix supersedes the candidate.** If the maintainer pushes another commit to the branch after approval (for example a follow-up to a second report) or the run on the candidate revision fails, the approval and the run no longer cover the head revision. ReleaseDesk records candidate 2.4.0 as superseded or deferred and publishes no notes; the operator sees the newer head revision with no approval and no passing run, and 2.4.0 waits for a fresh review and a fresh test on that revision.
