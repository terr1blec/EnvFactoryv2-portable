1. **Direction**

WillowVoterCure fills the cure-outreach gap in the MillbrookCountyElections network: the cure coordinator receives challenged-envelope cure notices, documents voter contact and cure affidavits, and exports versioned cure resolutions to the ballot processing center.

2. **Overview**

WillowVoterCure is the signed-in cure outreach coordinator’s desk for voters whose mail-ballot envelopes are challenged in the fictional Millbrook County, Oregon, 2026 municipal general election. Its two connected workflows are: (1) import and read back cure notices, then record outreach attempts; and (2) record the voter’s cure affidavit/evidence, decide whether the cure is timely and sufficient, and export a versioned `CURED`, `NOT_CURED` or `WITHDRAWN` cure resolution to RivertonBallotProcessing. The process is grounded in Oregon’s statutory notice-and-cure procedure, ORS 254.431 (current through early 2026), OAR 165-007-0045, and current Multnomah County, Oregon cure guidance for the November 2026 election ([ORS 254.431](https://oregon.public.law/statutes/ors_254.431); [OAR 165-007-0045](https://www.law.cornell.edu/regulations/oregon/Or-Admin-Code-SS-165-007-0045); [Multnomah County 2026 guidance](https://multco.us/info/signature-challenge-resolution-letters-november-2026-general-election)). There is no public vendor API, OpenAPI specification, SDK, or standard response envelope for ballot-cure outreach; this is a business-process adaptation, not a vendor integration. The county and RivertonBallotProcessing are fictional. Oregon law assigns the mailed notice to the county clerk; this ecosystem instead assigns notice production to the county ballot-processing center, which is an ecosystem adaptation.

Scope includes cure-notice intake/readback, contact-attempt records, affidavit/evidence records, and resolution export/correction/withdrawal. Excluded: voter registration changes, signature comparison or verification, ballot custody or acceptance, ballot printing or mailing, provisional ballots, and canvass certification. At the shared opening instant `2026-09-14T16:00:00Z`, WillowVoterCure holds reference data only: no cure notices, contact attempts, affidavits, or resolutions. The supplied `CURE-2026-0007` / `CR-2026-0007` examples are future wire examples, not opening records.

3. **Entities**

- **CureNotice** — received, peer-owned by RivertonBallotProcessing; immutable except through a new imported version. Fields: `cure_id` (opaque business ID), `cure_version` (integer, at least 1), `election_id` (`ELE-2026-11` in this environment), `voter_id` and `envelope_id` (opaque shared business IDs), `notice_reason` (closed shared enum: `SIGNATURE_MISMATCH`, `MISSING_SIGNATURE`, `ENVELOPE_DEFECT`, `ID_MISMATCH`), `notice_date` and `cure_deadline` (calendar dates interpreted in `America/Los_Angeles`), and `status` (`OPEN` or `CLOSED` for this record family). All fields are required. The highest `cure_version` for a `cure_id` is current; lower versions remain readable. The notice carries no voter registration, ballot-style, party, precinct, or signature-image data, and this desk must not infer any. One notice concerns one voter/envelope pair, but multiple notices for the same voter are possible and must remain keyed by `cure_id`.

- **ContactAttempt** — local, append-only outreach record. Fields: local `attempt_id`, `cure_id`, `cure_version` it was made against, `attempted_at` (ISO 8601 UTC), `method` (local code such as `PHONE`, `EMAIL`, `TEXT`, `MAIL`, `IN_PERSON`), `result` (local code such as `REACHED`, `LEFT_MESSAGE`, `NO_ANSWER`, `DELIVERED`, `BOUNCED`, `OTHER`), `notes`, and operator identifier. It is not a wire object and does not itself authorize a cure. No telephone number, email address, or other registration contact data is stored or looked up by this desk.

- **CureAffidavit** — local evidence record for the voter’s returned instrument. Fields: local `affidavit_id`, `cure_id`, `cure_version`, `received_at` (ISO 8601 UTC), `channel` (`MAIL`, `EMAIL`, `IN_PERSON`, or local equivalent), `instrument_type`, an opaque evidence/reference locator if needed, a local review state, and operator identifier. It records receipt and completeness, not a signature image and not a signature-match determination. Multiple affidavits may exist for one cure; only a timely, sufficient one supports a `CURED` resolution.

- **CureResolution** — produced by WillowVoterCure. Fields exactly as the shared contract: `resolution_id`, `resolution_version` (integer), `cure_id`, `cure_version`, `envelope_id`, `outcome` (`CURED`, `NOT_CURED`, `WITHDRAWN`), optional `affidavit_received_at` (ISO 8601 UTC), and `status` (`FINAL` or `WITHDRAWN` in this workflow). There is no `voter_id` and no `prior_resolution_id` in the wire; identity is carried by the cited cure and envelope. All versions of a `resolution_id` are preserved; higher versions are current, subject to the recipient’s “only before envelope accepted” rule. A resolution does not transfer custody or accept a ballot.

4. **Tools**

- **`import_cure_notice`** — the declared receive operation; payload path `[]`. Accepts the exact nine-key cure-notice payload with no added wire fields. It validates required types, the `ELE-2026-11` election scope, the shared reason/status enums, and date order (`cure_deadline` not before `notice_date`). It stores every received version verbatim and makes the highest `cure_version` current. An exact duplicate (`cure_id` + `cure_version` + identical payload) returns a native error without writing; the same `cure_id` + `cure_version` with different content is a version conflict and is refused. An older version received after a newer one is preserved but does not displace the current version.

- **Cure-notice readback** — list/detail lookup by `cure_id`, `cure_version`, `voter_id`, `envelope_id`, and `status`, returning all received versions and marking the current one. Local database IDs may differ; all wire values remain visible.

- **Record contact attempt** — requires an existing current cure notice that is `OPEN`; records the attempt against that `cure_version`. `attempted_at` may not be in the future. It has no wire effect and does not change the notice. A mistaken attempt is handled by appending a corrected/voiding local record, not by rewriting the wire or changing the affidavit timestamp.

- **Record cure affidavit** — requires an existing current cure notice; records `received_at`, channel, instrument type, and review state. It may record a late or defective instrument for audit, but only a timely, sufficient instrument supports `CURED`. It does not change voter registration, verify a signature, or accept a ballot.

- **`export_cure_resolution`** — the declared produce operation; payload path `[]`. It creates the exact eight-key resolution payload and refuses any extra field. Preconditions: a current `CureNotice` exists; the notice is `OPEN` for a new `CURED`/`NOT_CURED` resolution; `cure_version` equals the current notice version; `envelope_id` matches the notice; and the requested outcome is supported by the evidence and time rules below. A `CURED` export requires a timely, sufficient affidavit and includes `affidavit_received_at`; a `NOT_CURED` export is allowed only after the cure deadline and omits `affidavit_received_at`; a `WITHDRAWN` export is a new `resolution_id` that cites the prior cure/version/envelope and omits `affidavit_received_at`. Re-exporting the same `resolution_id`/`resolution_version` is refused; a correction must increment `resolution_version`, and a wrong-voter/wrong-envelope correction must use a new `resolution_id` with `WITHDRAWN`.

- **Cure-resolution readback** — list/detail lookup by `resolution_id`, `resolution_version`, `cure_id`, `envelope_id`, `outcome`, and `status`, returning all exported versions and marking currentness. No resolution is deleted or overwritten.

- **Local draft/discard capability** — if Draft adds unsent resolution or affidavit drafts, they are local only; discarding one produces no wire record and cannot authorize acceptance. Names, signatures, pagination, and error envelopes for these local tools are Draft’s choice.

5. **State & Rules**

- **Notice authority and currentness.** The current cure notice is the highest `cure_version` for its `cure_id`; all lower versions remain preserved for audit. A later version supersedes the earlier version for outreach and resolution. A correction may change the reason, dates, voter, or envelope; the desk must re-evaluate the case against the new version rather than carrying forward the prior version’s authority. A `CLOSED` notice is peer-owned and terminal for new cure work; only a withdrawal/correction of an already-exported resolution may still reference it.

- **Oregon statutory frame.** ORS 254.431 requires the county clerk to mail the voter a notice describing the nature of a missing-signature or nonmatching-signature challenge; the voter must provide evidence sufficient to disprove the challenge not later than the 21st calendar day after the election. For an unsigned return envelope, sufficient evidence may include a certified statement on the standard form. If a nonmatching-signature challenge is not disproved by that deadline, the voter’s registration is treated as inactive under ORS 254.431(2)(b) ([ORS 254.431](https://oregon.public.law/statutes/ors_254.431)). This desk records and forwards cure evidence; it does not change registration status and does not make the inactive-registration determination. OAR 165-007-0045 requires the ORS 254.431 process to be completed before the ballot is accepted or rejected, and treats a late unsigned envelope as invalid ([OAR 165-007-0045](https://www.law.cornell.edu/regulations/oregon/Or-Admin-Code-SS-165-007-0045)).

- **Notice reasons and instruments.** For `MISSING_SIGNATURE`, the standard cure instrument is a signed and dated voters’ statement/certified statement; for `SIGNATURE_MISMATCH`, current Multnomah County guidance instructs the voter to sign the voter-registration card printed on the back of the challenge letter and return it ([Multnomah County 2026 guidance](https://multco.us/info/signature-challenge-resolution-letters-november-2026-general-election)). E-signatures must represent the signer’s true/wet signature; typewritten or DocuSign-style signatures are not accepted under that guidance. The desk records receipt and completeness of the instrument, not a signature comparison. `ENVELOPE_DEFECT` and `ID_MISMATCH` are shared-enum reasons with no direct ORS 254.431 analog; their required evidence and whether they can be cured are not established by the Oregon sources reviewed and must be explicitly defined by Draft as local policy, not presented as Oregon statutory requirements.

- **Deadline and timestamps.** `notice_date` and `cure_deadline` are calendar dates in `America/Los_Angeles`; `attempted_at` and `affidavit_received_at` are ISO 8601 UTC. The source-grounded county cutoff is 5:00 p.m. Pacific on the deadline date; the wire carries only a date, so Draft should map `cure_deadline` to that cutoff if it wants county fidelity, and must document any different local cutoff as a simulator choice. A `CURED` resolution requires `affidavit_received_at` on or after the notice date, not in the future, and no later than the cutoff. A late affidavit may be recorded for audit but cannot support `CURED`; it supports only a later `NOT_CURED` resolution. No clock skew or future-event tolerance is introduced.

- **Resolution outcomes.** `CURED` means the desk received the required voter-signed instrument for the cited cure version by the deadline; it is not a signature-verification result, ballot acceptance, or custody transfer. `NOT_CURED` means the deadline passed without a timely sufficient instrument; it is exported only after the deadline with `status: FINAL` and no `affidavit_received_at`. `WITHDRAWN` withdraws a prior resolution and is exported with a new `resolution_id`, `status: WITHDRAWN`, and no affidavit timestamp. A `CURED` or `NOT_CURED` resolution uses `status: FINAL`.

- **Correction and replacement.** A corrected resolution for the same cure, version, envelope, and outcome basis increments `resolution_version`; the prior version remains in readback and is superseded only for currentness. The shared rule says a corrected resolution supersedes lower versions only before the envelope is accepted; because this desk has no acceptance feed, it preserves and exports the correction and does not claim to revoke an already accepted ballot. A correction to a wrong `voter_id` or `envelope_id` is not versioned: the desk must issue a new `resolution_id` with `WITHDRAWN`, preserve the prior record, and then issue a separate new resolution for the correct cure. The wire has no `prior_resolution_id`, so the withdrawal is identified by its new `resolution_id` and the cited cure/version/envelope. A later cure-notice version makes a prior resolution’s `cure_version` stale; the desk must correct or withdraw it as appropriate.

- **Contact attempts.** Contact attempts are audit records, not statutory authorizing evidence. Oregon’s procedure requires the mailed notice and sufficient evidence; it does not establish a minimum number or sequence of telephone/email/text attempts. A `CURED` resolution may be issued without a logged contact attempt if the affidavit arrived; a `NOT_CURED` resolution does not require a contact attempt, though the desk may record outreach. No attempt may be backdated or made future-dated.

- **Mistaken inputs and unsent work.** A resolution citing a non-current `cure_version`, an envelope not on the current notice, or an election other than `ELE-2026-11` is refused. An affidavit timestamp that predates the notice, is in the future, or is after the deadline cannot support `CURED`. A `NOT_CURED` export before the deadline is refused. A `CLOSED` notice cannot receive a new cure resolution. Unsent local drafts may be discarded without a wire record and never authorize acceptance.

- **Scope boundary and terminality.** WillowVoterCure cannot update voter registration, compare or verify signatures, mark an envelope accepted or rejected, transfer custody to the canvass board, or certify election results. Its only operative output is the cure-resolution wire. RivertonBallotProcessing remains the accepting authority; a current `CURED` resolution does not itself change custody. A `FINAL` resolution is terminal for this desk’s work unless a correction/replacement is later exported; canvass certification is outside this member.

- **Source/brief conflict to carry forward.** The shared facts fix `cure_deadline` at `2026-11-10`, seven days after election day. ORS 254.431(2)(a) allows evidence through the 21st calendar day after the election, which is `2026-11-24`, and Multnomah County’s 2026 guidance uses 5:00 p.m. on `2026-11-24`. This report treats `2026-11-10` as a scenario-fixed notice deadline and requires the desk to honor the imported `cure_deadline`, not recompute a statutory 21-day date. If the project requires Oregon-law fidelity, the shared deadline needs to be changed to `2026-11-24`; otherwise the simulator may reject cures that Oregon law would still permit after `2026-11-10`. This is a material source/brief divergence, not a vendor API fact.

6. **Reference Data**

- **Election reference**

| `election_id` | Name | Election day |
|---|---|---|
| `ELE-2026-11` | 2026 Millbrook Municipal General Election | `2026-11-03` |

This is the only shared election reference needed for notice validation and readback. `JUR-MC-01`, ballot styles `BS-NORTH`/`BS-SOUTH`/`BS-AT-LARGE`, voter registration, and precinct data are peer-owned and are not used by this member.

- **Notice reason / instrument mapping**

| `notice_reason` | Source status | Standard instrument this desk records |
|---|---|---|
| `MISSING_SIGNATURE` | ORS 254.431 unsigned return envelope | Signed/dated voters’ statement or certified statement |
| `SIGNATURE_MISMATCH` | ORS 254.431 nonmatching signature | Signed voter-registration card / signature update |
| `ENVELOPE_DEFECT` | Shared enum; no direct ORS analog | Local policy; not established by reviewed Oregon sources |
| `ID_MISMATCH` | Shared enum; no direct ORS analog | Local policy; not established by reviewed Oregon sources |

The first two mappings are source-grounded; the last two are shared scenario codes and must not be presented as Oregon statutory categories.

- **Resolution outcomes and statuses**

| `outcome` | Allowed status | Meaning |
|---|---|---|
| `CURED` | `FINAL` | Timely sufficient instrument received for the cited cure version |
| `NOT_CURED` | `FINAL` | Deadline passed without timely sufficient instrument |
| `WITHDRAWN` | `WITHDRAWN` | Prior resolution withdrawn; new `resolution_id`, same cure/version/envelope |

`status` remains a required shared-enum field; this member uses `OPEN`/`CLOSED` for notices and `FINAL`/`WITHDRAWN` for resolutions. Other shared status values belong to peer records, not this wire.

- **Local contact codes (illustrative, not source-mandated):** `PHONE`, `EMAIL`, `TEXT`, `MAIL`, `IN_PERSON`; results `REACHED`, `LEFT_MESSAGE`, `NO_ANSWER`, `DELIVERED`, `BOUNCED`, `OTHER`. Draft may close these vocabularies, but they must remain local audit data outside the wire.

- **Prerequisite data:** `ELE-2026-11` and the shared code lists. No voter, envelope, cure, contact, or resolution rows exist at opening. The supplied future example values (`CURE-2026-0007`, `V-MC-0001842`, `MC-0001842`, `CR-2026-0007`) are illustrative wire cases, not seeded records.

7. **Response Examples**

No verified public API response exists for Oregon ballot-cure notices or cure resolutions, so there is no vendor response envelope, pagination shape, or SDK model to reproduce. The only fixed wire shapes are the two supplied handoff payloads, both at payload path `[]`:

- Cure notice received from RivertonBallotProcessing via `import_cure_notice`: the supplied nine-key payload, including required `status`, date-only `notice_date`/`cure_deadline`, and no voter-registration or ballot-style fields.
- Cure resolution produced by WillowVoterCure via `export_cure_resolution`: the supplied eight-key payload; `affidavit_received_at` is present only for a `CURED` outcome and absent for `NOT_CURED`/`WITHDRAWN`.

Use those supplied examples verbatim as future examples; do not add fields, wrappers, or local routing metadata to either wire. Local list/detail JSON, pagination, error bodies, and any draft records are simulator-local decisions for Draft.