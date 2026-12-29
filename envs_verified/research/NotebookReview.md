1. **Direction**

**NotebookReview** — the dated materials-review record desk for the Amberline notebook. It closes the LabNotebookHub gap between "a compressed journal revision exists" and "that exact revision is verified against pinned formulation parameters", keeping history (pinned snapshots, verification attempts, superseded reviews) separate from current truth.

2. **Overview**

Operator: Dr. Miriam Ostrow, materials review chair at the fictional Halcyon Coatings Lab. She opens one dated review record for a stated compression point (2026-07-17), pins the FORM-AMBER-B parameter snapshot exactly as the chemist's readback returned it, confirms exactly one accepted NotebookDigest revision (revision 15, 2,180 of 2,500 Unicode characters), re-verifies the *live* parameter readback against the pinned snapshot to obtain MATCH or MISMATCH, records the decision, and later supersedes that record when a replacement review exists. She reads the journal and parameter facts but never edits either.

Source basis: there is no vendor product for this fictional lab, so NotebookReview has **no verified vendor endpoint**. Its review-record semantics are grounded in documented review/approval and quality-record practice: the GitHub REST API "Pull request reviews" documentation (review pinned to one commit SHA via `commit_id`, states APPROVED / CHANGES_REQUESTED / COMMENTED / PENDING / DISMISSED, `submitted_at` null while PENDING, and the `PUT .../reviews/{review_id}/dismissals` endpoint that records a dismissal with a required `message`), the OCI Image Spec / Docker Distribution content-digest model (a `sha256:` digest names immutable content while a tag is a mutable pointer — the analogue for "revision 15", never "latest"), and electronic quality-record practice from 21 CFR Part 11 §11.70 (a signature must be linked to its record so it cannot be excised or copied to another record) and §11.10(e) (secure, computer-generated, time-stamped audit trails), plus ISO/IEC 17025:2017 §7.5/§8.4 (technical records legible, retained and retrievable). These are **analogues and business practice**, not this product's API; IDs, states and envelopes below are simulator-local and left to Draft.

Scope/exclusions: review-record state only. No journal writing, no mutation of parameters, no lesson editing, no cap enforcement (NotebookDigest owns the 2,500-character limit), no formulation-state authority (NotebookParams owns ACTIVE / SUPERSEDED / WITHDRAWN). Peer facts arrive only as the operator's dated readbacks. At the opening instant **no review record exists** — the shared opening facts list journal, formulations and lessons, not reviews — so supersession and withdrawal are exercised inside the scenario, not seeded. (If the build wanted a pre-existing record it would need explicit opening facts; that is a scenario choice, not a brief conflict.)

3. **Entities**

**ReviewRecord** (local record; the desk's only primary entity)
- `review_id` — desk-local identifier, allocation left to Draft (not a NotebookParams, NotebookDigest or NotebookLessons identifier; the desks share no internal IDs).
- `project_code` — `PRJ-AMBER`. Shared cross-system case key.
- `compression_point_date` — the date being closed, `2026-07-17` (a past date relative to the 2026-07-20 opening instant; the review meeting on 2026-07-22 is a legitimate future schedule attribute).
- `pinned_parameter_snapshot` — peer-owned facts captured verbatim from NotebookParams at open: `formulation_code` (`FORM-AMBER-B`), `formulation_state` as observed (`ACTIVE`), `parameter_effective_date` (`2026-06-11`, the dated amendment), and five keyed values each with its fixed unit: `pigment_load_pct` 18.5 percent by mass, `dispersant_dosage_phr` 1.2 parts per hundred resin, `cure_temp_c` 145 degrees Celsius, `cure_min` 25 minutes, `gloss_60` 62 gloss units. Immutable once recorded.
- `pinned_digest_revision` — `revision` 15 (integer), `used_characters` 2180, `remaining_characters` 320, `cap_characters` 2500; plus the coordinator's measured figures as stated. Immutable once recorded; a draft has no revision and cannot be pinned.
- `cited_lesson_refs` — lesson references the compressed entry cites, e.g. `LSN-2604-B-01`, `LSN-2606-C-01`, with the retrievability result the chair observed in NotebookLessons.
- `verification_attempts[]` — append-only: `verified_at` (UTC instant), the live readback it compared (formulation code, state, effective date, keyed values with units), `result` MATCH | MISMATCH, and a `differences[]` list (missing keys, added keys, changed values with pinned vs live, formulation-state change, effective-date change, retired/missing lesson refs).
- `state` — local lifecycle catalog; Draft fixes the spelling (recommended: OPEN, CONFIRMED, MISMATCHED, SUPERSEDED, WITHDRAWN). Only the last verification attempt governs.
- Audit fields: `opened_at`, `opened_by` ("Dr. Miriam Ostrow"), `confirmed_at`, `superseded_by` (successor `review_id`), `superseded_reason`, `withdrawn_reason`, `withdrawn_at`. Displayed in America/Indiana/Indianapolis (EDT, UTC-4 at opening).

**Peer-owned facts this desk holds only as dated copies** (never as an eligibility catalog): formulation codes/states/effective dates and parameter values (NotebookParams); journal revision numbers, used/remaining characters (NotebookDigest); lesson existence and retirement (NotebookLessons). Relationships: one review record pins exactly one digest revision and exactly one parameter snapshot; a review record may cite many lesson refs; a CONFIRMED or MISMATCHED record may have at most one successor.

4. **Tools**

Capability statement (source-grounded analogue in parentheses). Draft chooses names/signatures.

- **Open a review for a compression point** (`POST /repos/{owner}/{repo}/pulls/{pull_number}/reviews` analogue: a review created against a specific `commit_id` with a stated body). Inputs: project code, compression point date, the pinned parameter snapshot as read from NotebookParams (formulation code, observed state, effective date, all five keys with units — missing keys or units refused), cited lesson refs with observed retrievability. Effect: creates an OPEN record with `opened_at` from current_time. Refusals: missing/unknown parameter key or unit; duplicate — a second OPEN or CONFIRMED record for the same project and compression point is refused so two "current" reviews cannot coexist.
- **Pin the exact digest revision** (analogue: `commit_id` must name one commit; GitHub also lets a review be created against an explicit older SHA rather than implicit "latest"). Inputs: review id, revision integer, used characters, remaining characters, cap 2500. Effect: stores the immutable pin. Refusals: review not OPEN; revision already pinned (the pin is immutable — correction goes through withdrawal); used + remaining ≠ cap or used > cap (a consistency guard only — NotebookDigest enforces the cap); revision not a positive integer, i.e. a draft.
- **Re-verify live parameters against the pinned snapshot** (analogue: comparison/drift check; GitHub's "dismiss stale approvals when new commits are pushed" is the practice of invalidating an approval when the reviewed object moved). Inputs: review id, fresh readback of formulation code, state, effective date and the five keyed values, plus current retrievability of each cited lesson ref. Effect: appends a verification attempt and returns MATCH or MISMATCH with the difference list. Refusals: review not OPEN; no pinned revision yet (nothing to verify against); timestamps earlier than `opened_at` refused. The desk records the readback's provenance; it does not itself fetch peer state.
- **Record the decision** (analogue: submitting an APPROVE review — a review only becomes decided when submitted, and `submitted_at` stays null until then). Inputs: review id, decision (CONFIRMED). Effect: sets CONFIRMED and `confirmed_at`. Refusals: no pinned revision; latest verification attempt is not MATCH or is older than the revision pin; any cited lesson reported retired/absent; review already decided.
- **Re-verify a confirmed record** — same operation as above applied to a CONFIRMED record: on MISMATCH the record moves to MISMATCHED (its confirmation lapses), the pinned snapshot and history stay intact, and NotebookDigest's readback therefore no longer shows a verified compression. This is the only path that removes verified status; nothing is deleted.
- **Supersede an earlier review record** (analogue: `PUT /repos/{owner}/{repo}/pulls/{pull_number}/reviews/{review_id}/dismissals` — dismissal requires a `message`, returns the review with state DISMISSED, leaves it in the list, and returns 422 for a review that cannot be dismissed; the dismissed record is never edited into a different approval). Inputs: review id, successor review id, reason (required, non-empty). Effect: earlier record → SUPERSEDED with `superseded_by` and `superseded_at`; terminal but readable. Refusals: earlier record is OPEN or WITHDRAWN; successor does not exist, is in another project, is withdrawn, or is itself superseded.
- **Withdraw an OPEN record** — recovery path when the chair opened against the wrong compression point or mistyped the pinned snapshot (pinned evidence cannot be edited). Inputs: review id, reason. Effect: WITHDRAWN, terminal, readable, not confirmable, not supersedable. Refusal: record is not OPEN — a decided record is corrected only by supersession.
- **Read one review record** — full independent readback: pinned snapshot, pinned revision and capacity figures, all verification attempts with their timestamps and differences, state, decision and supersession fields. Needed for Dr. Ostrow's later session with no prior dialogue.
- **List review records** — by project code and optional state, newest first, so the chair can find the record to supersede. (If Draft needs the budget, this is the one tool to fold into the get operation.)

All eight are single-step reads or writes; none both opens and confirms, and none reaches into another desk.

5. **State & Rules**

Lifecycle and authorization (simulator-local, grounded in the analogue above):
1. OPEN is created only with a complete pinned snapshot; the desk must never infer a formulation's abandonment from journal prose — a SUPERSEDED/WITHDRAWN state is recorded only as NotebookParams reported it.
2. CONFIRMED requires: revision pinned, latest verification = MATCH, and all cited lessons retrievable and not retired at verification time. Only the confirmed record makes the digest revision verified; the chair never confirms a draft (a draft has no revision number, and its stated length is intermediate between two integer revisions — a draft under its cap still fails to be a draft-overflow already rejected atomically by NotebookDigest, so overflowing text never reaches review in the first place).
3. Verification semantics: MATCH requires exact equality of formulation code, observed state, effective date and all five keyed values; a single changed value (even 0.1 of `dispersant_dosage_phr`), an added key, a missing key, a state change ACTIVE → SUPERSEDED, or a new amendment date is MISMATCH with the difference listed. **Simulator choice: exact equality, no numeric tolerance** — units are fixed once and compared verbatim. A retired or missing cited lesson also yields MISMATCH (knowledge the failure library removed cannot be cited).
4. Staleness: only the most recent verification attempt governs. A later MISMATCH does not coexist with an older MATCH on a CONFIRMED record; the record is MISMATCHED until a new MATCH and a new decision. Re-verification never alters the pinned snapshot — that is what makes the drift observable.
5. Supersession and correction: a pinned snapshot or pinned revision is immutable. A mistaken compression-point date, formulation code, or mistyped parameter value is corrected by withdrawing an OPEN record (or superseding a decided one) and opening a new record — never by editing pinned evidence, and never by forcing a known-wrong pin through verification. History stays readable: OPEN → (WITHDRAWN) and OPEN/CONFIRMED → SUPERSEDED are terminal non-current states; a MISMATCHED record may be superseded by the re-compressed revision's review.
6. Temporal rules: every timestamp derives from `default current_time` = 2026-07-20T14:00:00Z (10:00 EDT at 214 Sycamore Street, Bloomington, Indiana). No confirmation or verification may precede its record's opening; no future-event tolerance is invented. The 2026-07-22 review meeting is a future schedule attribute, not a processed event.
7. Read-only boundary: the desk never writes journal text, never changes a parameter value or formulation state, never edits or retires a lesson. It stores readbacks as evidence with provenance and compares them; a caller's stated readback cannot be used to overwrite the pinned snapshot.
8. Independent readback: reading a review record after any interval returns pinned snapshot, pinned revision, every attempt and the current state without requiring prior dialogue.

6. Reference Data

Static lookups the review desk may keep (needed to validate inputs, not to decide validity):
- Parameter keys and fixed units (shared, closed): `pigment_load_pct` percent by mass; `dispersant_dosage_phr` parts per hundred resin; `cure_temp_c` degrees Celsius; `cure_min` minutes; `gloss_60` gloss units. Used to reject snapshot payloads with unknown keys or missing units.
- Verdict values: MATCH, MISMATCH. Local review states, once Draft fixes spellings.
- Known project: `PRJ-AMBER` (Amberline color-swatch family). Representative compression point: `2026-07-17`.

Peer-owned mutable facts — arrival path only, never a seeded eligibility catalog:
- Formulation codes/states/effective dates (`FORM-AMBER-A` SUPERSEDED as of 2026-04-19; `FORM-AMBER-B` ACTIVE since 2026-04-22, amended 2026-06-11) arrive solely through the pinned snapshot the chair captures from NotebookParams; a stale seed list must not override a later amendment readback.
- Journal revision figures (opening: revision 14, 2,441 used; target pin: revision 15, 2,180 used / 320 remaining, cap 2,500) arrive from NotebookDigest via the coordinator.
- Lesson refs (`LSN-2604-B-01` ORANGE_PEEL / TRL-2604-B / 2026-04-19; `LSN-2606-C-01` CRACKING / TRL-2606-C / 2026-06-11) and their retired/retrievable status arrive from NotebookLessons.
- No review record exists at opening, so there is no seeded review id, no seeded prior compression point and no seeded pinned snapshot.

7. Response Examples

Verified source shapes (GitHub REST API pull request reviews, as documented on docs.github.com — the record model NotebookReview adapts):

```json
// PUT /repos/{owner}/{repo}/pulls/{pull_number}/reviews/{review_id}/dismissals
// request
{ "message": "Superseded by review for revision 16", "event": "DISMISS" }

// 200 response (review object; note commit_id pin and terminal-but-listed state)
{
  "id": 80,
  "node_id": "MDE3OlB1bGxSZXF1ZXN0UmV2aWV3ODA=",
  "user": { "login": "octocat", "id": 1, "type": "User" },
  "body": "Here is the body for the review.",
  "state": "DISMISSED",
  "html_url": "https://github.com/octocat/Hello-World/pull/12#pullrequestreview-80",
  "pull_request_url": "https://api.github.com/repos/octocat/Hello-World/pulls/12",
  "author_association": "COLLABORATOR",
  "submitted_at": "2019-11-17T17:43:43Z",
  "commit_id": "ecdd80bb57125d7ba9641ffaa4d7d2c19d3f3091"
}
```

Documented facts preserved from that source: `commit_id` is nullable and identifies the exact revision reviewed (reviews pinned to a stale SHA stay valid records but can be dismissed); `submitted_at` is null while `state` is PENDING and set once submitted; `state` is a closed set (APPROVED, CHANGES_REQUESTED, COMMENTED, PENDING, DISMISSED); dismissal requires a non-empty `message`, returns the same object with state DISMISSED, and returns 422 when the review is not dismissable (exact error body wording is a documented-code claim I did not verify verbatim); 404 for an unknown review. Listing endpoints paginate (`per_page`, `page`).

Unverified for this member: NotebookReview has no public vendor API, so its record JSON, list envelope, error envelope, `review_id` format and state spelling are simulator-local and left to Draft. No local review-record JSON should be presented as a vendor response; the established business fields and consequences are in Entities and State & Rules, and the shared wire contract for `PRJ-AMBER`, `FORM-AMBER-B`, revision 15 / 2,180 / 320 / 2,500 and the lesson refs is referenced, not restated.