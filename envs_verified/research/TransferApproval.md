## 1. Direction

TransferApproval — the approving HR manager's scoped-decision console inside PeopleTransferHub. It fills the missing "authorising evidence" step between the confirmed staff identity (TransferTree/TransferPersonnel) and the handover notification (TransferNotice): one case scope can be opened only with the exact case reference, staff key and effective date, and it yields exactly one terminal `APPROVED`/`DECLINED` decision with a reason code.

## 2. Overview

The operator opens the approval scope for case `HR-TRF-26-0716-042` by supplying the confirmed trio (`case_reference`, `staff_key`, `effective_date`) relayed from the current dated transfer slip via TransferPersonnel, observes the pending record `APR-26-0716-042-01`, and records `APPROVED` with `DESTINATION_CONFIRMED` (canonical path) or `DECLINED` with `DESTINATION_NO_VACANCY` (alternate path); the decided record is read back by exact approval ID and its payload is relayed to TransferNotice.

Source grounding and limitation: this run has no web access and no public API specification for a case-scoped HR transfer approval record was verifiable. No endpoint-level contract, response envelope, error body or vendor product is asserted here. The business semantics used are the common, well-known pattern of HR-transaction approvals — an approval step is created pending by a business process, is scoped to the transaction's subject and effective date, records exactly one decision with a reason, and is immutable afterwards (as in Workday business-process approval steps, SAP SuccessFactors Employee Central transfer workflows, and ServiceNow HR approvals with pending/approved/declined states). Those are cited as business pattern only; **all** record shapes, identifiers, error tokens and status catalogs below are simulator-local adaptations for Draft to finalise, consistent with the shared PeopleTransferHub contract.

Scope: one approval record type, three capabilities (open scope, record decision, read back by exact ID). Exclusions: no approval queue, no list/search, no bulk export, no approver-role administration, no attachments, no mirror of the restricted personnel grid or the shared drive, no pre-approved or auto-approved status, no currency/units.

## 3. Entities

**ApprovalRecord** (owned solely by TransferApproval; nothing else may be read from peers to populate it)
- `approval_id` — string, format `APR-YY-MMDD-NNN-NN`, derived locally from the case reference serial plus a per-scope sequence: `HR-TRF-26-0716-042` + sequence `01` → `APR-26-0716-042-01` (fixed canonical value).
- `case_reference` — string, format `HR-TRF-YY-MMDD-NNN`; fixed canonical value `HR-TRF-26-0716-042`.
- `staff_key` — string, format `SN-#######`; canonical value `SN-2849176`. Stored as the identity binding; no name, post, department or site is copied in (approval must not mirror TransferPersonnel).
- `effective_date` — ISO local date `YYYY-MM-DD`; canonical value `2026-08-03`. Legitimately a future date at the opening clock; no proximity rule.
- `status` — closed enum `PENDING | APPROVED | DECLINED`; opening value `PENDING`. Derived from `outcome` once decided.
- `outcome` — enum `APPROVED | DECLINED`; nullable/absent while `PENDING`.
- `reason` — enum `DESTINATION_CONFIRMED | DESTINATION_NO_VACANCY | EFFECTIVE_DATE_CONFLICT`; nullable/absent while `PENDING`.
- `created_at` — UTC instant, ISO-8601 with `Z`; never later than `decided_at`, never later than the operator's current time (default `2026-07-20T14:00:00Z`).
- `decided_at` — UTC instant; null/absent while `PENDING`. **Decision time is sourced from the operator's current time, never fabricated.**
- `decided_by` — local audit label for the signed-in approving manager (outside any peer payload).
- Identity of the record = the exact triple (`case_reference`, `staff_key`, `effective_date`); the canonical instance is the only record the workflow creates.

**DecisionSummary** is not a second record: readback by `approval_id` returns the same fields. The selection basis (current vs superseded slip) is *not* owned here — it belongs to TransferNotice.

## 4. Tools

Capabilities required (names/signatures are Draft's choice; no source endpoint is claimed):

1. **Open exact case scope** — inputs: `case_reference`, `staff_key`, `effective_date` (all three required; no case-only or case+key form). Effect: returns the record whose binding equals exactly this triple, with `approval_id` and `status: PENDING`, `outcome: null`, `reason: null`. It is idempotent: re-opening the same correct triple returns the same record and ID (this is also how an operator recovers a lost ID). A full triple that does not equal the stored binding returns `SCOPE_MISMATCH` **with no expected values, no partial echo and no hint that the case exists** — the same token for a wrong case, the namesake key `SN-1904652`, or the superseded effective date `2026-07-20`. A partially specified triple returns an ordinary missing-field input error naming only the caller's own omitted arguments. The tool never creates a new scope for a rejected triple, so a wrong key or date can never reach a decision.
2. **Record decision** — inputs: `approval_id`, `outcome`, `reason`. Preconditions: record exists by exact ID; `status = PENDING`; `outcome` and `reason` both present and mutually consistent. Effect: sets `status`, `outcome`, `reason`, `decided_at`, `decided_by`; returns the decided record. Refusals: unknown ID → `NOT_FOUND` (no suggestion of valid IDs); a second decision with a different outcome/reason on the same ID → `ALREADY_DECIDED` and nothing changes; incompatible outcome/reason pair → rejected without altering state. Identical replay of the same decision is idempotent.
3. **Read back by exact approval ID** — input: `approval_id` only. Returns binding triple, status, outcome, reason, `created_at`, `decided_at` — the independent completion check the workflow uses, separate from TransferNotice readback. No list, no status filter, no date-range query, no export.

Deliberately omitted: alias getters, "approve without reason", queue/list endpoints, re-decision, bulk operations.

## 5. State & Rules

- **Opening state (fixed fixture).** At `2026-07-20T14:00:00Z` exactly one approval record exists: `APR-26-0716-042-01`, binding `HR-TRF-26-0716-042` / `SN-2849176` / `2026-08-03`, `status: PENDING`, `outcome: null`, `reason: null`, `decided_at: null`. The record's `created_at` is a local choice Draft may set to the opening instant or the current slip date `2026-07-16` (both ≤ opening clock); it must not post-date the opening clock. No success is pre-seeded.
- **Scope rule.** Only the exact triple binds. Everything else — other case references, the namesake key `SN-1904652`, or any other effective date including the superseded slip's `2026-07-20` and unrelated dates — is rejected with `SCOPE_MISMATCH` and no echo. This is the authorising-evidence rule: the approval holds only the identity and effective date the exact current slip supplied, so the namesake and the stale date are decoys that cannot silently become the approved subject. Fixed by the shared contract.
- **Reason/outcome consistency (simulator choice; brief lists a flat enum without cross-mapping).** `DESTINATION_CONFIRMED` is valid only with `APPROVED`; `DESTINATION_NO_VACANCY` and `EFFECTIVE_DATE_CONFLICT` are valid only with `DECLINED`. Rationale: a "destination no vacancy" approval would make the downstream notice self-contradictory. Canonical path: `APPROVED` + `DESTINATION_CONFIRMED`. Alternate path: `DECLINED` + `DESTINATION_NO_VACANCY` (independent instance; it is not recorded after an approval on the same ID). `EFFECTIVE_DATE_CONFLICT` is documented as an available decline reason but is not used by the canonical or the alternate fixture.
- **Terminality and correction.** A decided record is immutable: no reopen, no in-place outcome change, because TransferNotice binds `approval_id` **plus** `outcome` and would otherwise be contradicted by later edits. The supported correction path for the realistic error class is prevention — a mistaken key or date fails at scope open with `SCOPE_MISMATCH` and never appears on a record. Remaining gap for Draft: whether a decision recorded on a genuinely correct-but-wrong-in-hindsight scope needs a replacement record (`…-042-02`); the brief does not provide one and the canonical example must remain `…-042-01`, so the recommended minimum is a terminal refusal with `ALREADY_DECIDED` plus honest readback.
- **Temporal rules.** `effective_date` may be in the future at decision time (it is: `2026-08-03` vs `2026-07-20`); a decision has no waiting period, no clock skew, no early-processing tolerance. `decided_at` equals the operator's current time (default the shared opening instant) and must be ≥ `created_at`.
- **Payload consistency with the downstream notice.** The relay payload must be exactly `case_reference`, `staff_key`, `effective_date`, `approval_id`, `outcome` taken from this record's readback — no browser-side fabrication. TransferNotice echoing `SCOPE_MISMATCH` is not this member's; if the two disagree, this member's readback by exact ID is the arbiter of what was decided.
- **No enumeration.** Only an exact approval ID or the exact triple yields data; there is no way to discover other records, counts or the correct key/date through errors. Caller assertions never override the stored binding.

## 6. Reference Data

Static codes and formats needed to build a valid request (no fixture database needed):

| Lookup | Values | Used by |
| --- | --- | --- |
| `outcome` | `APPROVED`, `DECLINED` | record decision, readback |
| `reason` | `DESTINATION_CONFIRMED` (→ APPROVED), `DESTINATION_NO_VACANCY` (→ DECLINED), `EFFECTIVE_DATE_CONFLICT` (→ DECLINED) | record decision |
| `status` | `PENDING`, `APPROVED`, `DECLINED` | readback only; never an input that can be set to a decided value |
| Formats | case `HR-TRF-YY-MMDD-NNN`; staff key `SN-#######`; approval `APR-YY-MMDD-NNN-NN`; date `YYYY-MM-DD`; instants ISO-8601 UTC `Z`; business timezone Europe/London (BST at opening) | all inputs |

Peer-owned values are **not** replicated here: the staff key and effective date arrive in the request; the approval does not seed, cache or reference TransferPersonnel's rows or TransferTree's slips. The legitimate arrival path is the operator's relay from the confirmed slip; seed examples are not a closed catalog of valid scopes, and additional scopes are simply refused under the canonical rule.

## 7. Response Examples

No source-vendor response shape is verifiable in this run (no web access; no public specification found for a case-scoped HR transfer approval record). The local shapes below are **simulator-local** and indicative only — Draft owns the final envelope, null/omission convention and error body.

Pending readback (illustrative, local):

```
{ "approval_id": "APR-26-0716-042-01",
  "case_reference": "HR-TRF-26-0716-042",
  "staff_key": "SN-2849176",
  "effective_date": "2026-08-03",
  "status": "PENDING",
  "outcome": null,
  "reason": null,
  "created_at": "2026-07-20T14:00:00Z",
  "decided_at": null }
```

Decided readback after `APPROVED` / `DESTINATION_CONFIRMED`:

```
{ ...same binding..., "status": "APPROVED", "outcome": "APPROVED",
  "reason": "DESTINATION_CONFIRMED",
  "decided_at": "2026-07-20T14:00:00Z" }
```

Declined readback (alternate path): `"status": "DECLINED"`, `"outcome": "DECLINED"`, `"reason": "DESTINATION_NO_VACANCY"`, same `staff_key` and `effective_date` — the subject is unchanged by the outcome.

Error tokens (local, non-echoing): `SCOPE_MISMATCH` (wrong case / `SN-1904652` / `2026-07-20`; no expected values, no case-existence hint), `NOT_FOUND` (unknown approval ID), `ALREADY_DECIDED` (second conflicting decision; state unchanged). Wire payloads for the Approval → Notice handoff (`case_reference`, `staff_key`, `effective_date`, `approval_id`, `outcome`) come from the supplied shared contract and are neither restated nor altered here.