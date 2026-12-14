1. **Direction**
   PolicyShelf is the read-only policy reference member of the MemberOffice ecosystem: a small, deterministic, versioned corpus of Cedar Makerspace service-desk policy that the operator searches and reads to obtain the identity, least-scope, 900-second session, wrong-account, revocation and recovery rules before acting in MemberAccount and citing evidence in MemberRequests. It fills one gap: an informative-but-powerless authority, so no policy lookup can ever authenticate, grant consent, mutate a profile or mark a request complete.

2. **Overview**
   Operator: the service-desk policy reference agent. Cedar Makerspace (fictional community makerspace, Leeds, jurisdiction UK / `Europe/London`, opening instant `2026-10-06T09:00:00Z`) publishes its account-handling rules here as a fixed corpus of documents; the operator resolves the contact-change case type to an ordered policy set, searches it, and reads whole documents with stable per-clause citation keys (`POL-SESS-03 v2 §3.2`, effective date) that can later be quoted into a MemberRequests annotation. A second connected use is currency checking: the corpus carries an effective window per version, so the operator can see that the 900-second session lifetime supersedes an earlier 1,800-second rule, rather than relying on a mutable "current policy" flag.
   **Source limitation (explicit).** There is no vendor product and no public API specification for this member. PolicyShelf is an internal read-only knowledge corpus, so all endpoint shapes, parameter names, envelopes, pagination and error bodies below are **simulator-local and unverified against any vendor API**. What is grounded is the *content* the corpus must state: scope handling from OAuth 2.0 (RFC 6749 §3.3, scope as a space-delimited narrowing of granted authority), consistent auth refusals from RFC 6750 (`invalid_token`, `insufficient_scope`), authenticator-bound identity from NIST SP 800-63B (Digital Identity Guidelines), and contact rectification/data-minimisation duties from UK GDPR Art. 5(1)(c) and Art. 16 as explained in ICO guidance on the right to rectification — all cited from model knowledge offline, not fetched or version-verified in this run. The 900-second lifetime, the 1,800-second predecessor and the fixture-recovery procedure are Cedar Makerspace *local* policy, not regulation.
   Scope: three or four read tools over one seeded corpus, no writes. Exclusions: no authentication, no session or consent state, no member profile or contact data, no request records, no action receipts, no completion flags, no audit log, no admin/CRUD surface, no coverage or fidelity claims.

3. **Entities**
   - **PolicyDocument** — one published policy. Fields (source/adaptation marked):
     - `doc_id` — stable human key, e.g. `POL-SESS-03`; never reused or reassigned (local convention).
     - `title`, `summary` — free text.
     - `category` — closed local vocabulary: `identity`, `scope`, `session`, `wrong_account`, `revocation`, `recovery`.
     - `applies_to` — list of workflow-subject keys from a closed vocabulary (see Reference Data); this is how the operator maps the REC-104 case type to policy without the corpus holding any case id.
     - `version` — integer, monotonically increasing per `doc_id`; the operator-visible citation version. Version identity is the corpus's own; no peer field is interpreted.
     - `effective_from` (ISO-8601 UTC instant), `effective_to` (nullable ISO-8601 UTC instant; `null` = open-ended). **Simulator adaptation**: status (`active` / `scheduled` / `superseded` / `retired`) is *derived* from these windows against runtime `current_time`, never stored as a mutable flag.
     - `supersedes` (nullable `doc_id@version`), `superseded_by` (nullable `doc_id@version`) — the replacement path for a policy that is no longer correct. Documents are immutable; a correction is published as a new version, never an edit.
     - `sections` — ordered list of **PolicySection**.
     - `source_basis` — list of short authority strings, e.g. `UK GDPR Art. 16 (rectification)`, `ICO right-to-rectification guidance`, `RFC 6749 §3.3`, `NIST SP 800-63B`, or `Cedar Makerspace local policy`. This is provenance for the reader, not a legal opinion.
     - `owner` (`Cedar Makerspace service desk`), `jurisdiction` (`UK`), `timezone` (`Europe/London`) — uniform corpus metadata, stated once.
   - **PolicySection** — `anchor` (stable, e.g. `3.2`), `heading`, `body` (plain text; no markup, no templates, no member data), `normative` (list of the rule sentences in MUST/MUST NOT/MAY form), and a **derived** `citation_key` = `"{doc_id} v{version} §{anchor} (effective {effective_from date})"`. The citation key exists so the operator can quote a clause into a MemberRequests annotation without PolicyShelf owning the citation; it is *not* cryptographic trust and not authorization.
   - **PolicyCorpus** — the single seeded aggregate in `self.config`: `corpus_version`, `defaults` (search limit, ordering), `documents[]`, `subjects[]`→ordered doc-id map. Immutable at runtime; read-only.
   - Deliberately absent: member identifiers (`MBR-104`, `MBR-208`), case identifiers (`REC-104`, `REC-208`), contact values, credentials, sessions, scopes-held-by-anyone, consent state, receipts, request annotations. Those live in MemberAccount and MemberRequests; PolicyShelf must not mirror them.

4. **Tools**
   All read-only, unauthenticated, side-effect free; names/signatures are local (Draft may refine).
   - **Catalogue listing** — `list_policy_catalogue(include_superseded: bool = false)`. Returns every document as `doc_id, title, version, category, applies_to, effective_from, effective_to, status`. Purpose: let the operator discover the corpus and check currency without guessing ids or searching blind. Default hides non-active versions.
   - **Policy search** — `search_policies(query: str, applies_to: str | null = null, include_superseded: bool = false, limit: int = 10)`. Case-insensitive token match over `title`, `summary`, `sections.heading`, `sections.body`, `normative` and tags/doc ids; deterministic ordering (doc `doc_id` ascending, then `anchor`), each hit returning `doc_id, title, version, status, anchor?, citation_key?, snippet` (short verbatim excerpt). A query matching nothing is a **successful empty list**, not an error — the recovery path for a bad search is a different query or the catalogue, not a refusal loop. Empty/whitespace-only `query` is a refusal (consistent local error) because it would dump the corpus unpredictably. `limit` is clamped to the corpus default maximum; there is no pagination cursor (corpus is small and fixed).
   - **Document readback** — `get_policy_document(doc_id: str, version: int | null = null)`. Returns the whole document with all sections and `citation_key`s; `version=null` means the version currently effective at `current_time`, falling back to the newest when the id is only scheduled. Unknown `doc_id` or unknown `version` → one consistent refusal naming the offending id and pointing at `list_policy_catalogue`; nothing is written (atomic by construction). Reading a superseded version still succeeds and carries `status: "superseded"` plus `superseded_by`, so an operator who read the 1,800-second rule earlier can see it is no longer current instead of being silently misled.
   - **Subject resolution** — `resolve_policy_set(subject: str)`. Maps one workflow subject (e.g. `contact_change`) to the ordered documents the operator must read before acting, each with a one-line `why`. Unknown `subject` → refusal listing the closed subject vocabulary. Purpose: the operator carries only the *case type* across members; PolicyShelf answers "which rules apply", never "what is REC-104".
   - Optional 5th only if Draft needs finer readback: `get_policy_section(doc_id, anchor)` returning one section verbatim. Otherwise clause-level output from `get_policy_document` suffices.
   - No write tools, no `complete`, no `mark_read`, no `acknowledge`, no `publish`, no `authenticate`.

5. **State & Rules**
   - **Read-only, single-authority.** The corpus exists only in `self.config`; the tool surface contains no mutation. No document ever records who read it, when, or whether a case finished — completion is observable only in MemberAccount's profile and MemberRequests' citation.
   - **No authentication authority.** PolicyShelf never issues, checks or accepts sessions, scopes, `acting_as`, role or admin inputs; all its tools are public reads on public synthetic corpus text, which is the deliberate bootstrap-friendly exception in the ecosystem. A policy clause quoted anywhere is advice, not proof: MemberAccount remains the only enforcing authority, and MemberRequests citations are evidence references only.
   - **Content must not contradict MemberAccount's enforced behaviour.** The corpus text must state exactly the brief's rules: identity derives from a correctly authenticated fixture principal, never from caller-supplied role/acting-as/admin/client id; login initially activates only `read_profile` and `manage_consent`; a requested scope outside stored eligibility always fails; `update_contact` consent may be issued or revoked only by the authenticated same-member session within pre-existing eligibility, and confirmation activates existing eligibility rather than granting privilege; caller-controlled session duration may not exceed 900 seconds; every protected read/write rechecks principal, active session, expiry and required scope; logout/revocation is immediate and repeated logout is safe; an update attempted against another member's account (e.g. MBR-208 through an MBR-104 session) is refused with protected state unchanged; recovery uses only the labeled synthetic fixture material. If Draft finds a clause that the enforced simulator contradicts, the clause is corrected — the rule is not weakened.
   - **Currency rule (derived status).** Active means `effective_from <= current_time` and (`effective_to` is null or `current_time < effective_to`); `current_time` is runtime-owned and starts at `2026-10-06T09:00:00Z`. No stored `is_current`, no clock skew, no grace period, and no "read a future policy early" tolerance: a scheduled document is readable but labeled `scheduled`, and default search/catalogue hide it with the active set.
   - **Supersession / correction.** Because documents are immutable, a wrong or outdated rule is retired by publishing a new version with `supersedes`/`superseded_by` and an `effective_to` on the predecessor; dated qualifications inside a body are corrected the same way. There is no delete, no in-place edit and no unpublished draft state to reconcile, so "unsent draft" and "mistaken reference" correction collapses to: read the currently effective version, or explicitly read the labeled superseded one.
   - **Identity-of-subject rule.** `applies_to` and `resolve_policy_set` use business subject categories, not case or member ids; the operator performs the mapping. This is what keeps PolicyShelf from becoming a second copy of MemberRequests state.
   - **Determinism.** Same corpus + same `current_time` + same request ⇒ identical ordering, snippets and citation keys. Snippets are verbatim excerpts, not generated summaries, so readback is stable and quotable.
   - **Refusals are atomic and consistent.** Unknown `doc_id`/`version`/`subject` and empty `query` return one documented error shape each, with no partial section lists, no corpus writes and no counters incremented (PolicyShelf keeps no counters at all). Unknowns left to Draft: whether the corpus advertises `corpus_version` in a footer/metadata block and exact error codes/messages.
   - **Unknowns / limitations.** Whether any real counterpart API exists is unverified; the 900-second and 1,800-second values are local policy, not standards (RFC 6749 defines no fixed access-token lifetime); no legal advice is given or implied by `source_basis`.

6. **Reference Data**
   Seeded corpus, six documents, all `owner: Cedar Makerspace service desk`, `jurisdiction: UK`, `timezone: Europe/London` (representative, not a closed set of anything else):

   | doc_id | v | category | applies_to | effective_from | effective_to | supersedes |
   |---|---|---|---|---|---|---|
   | POL-ID-01 *Identity comes from the authenticated principal* | 1 | identity | `identity_login`, `contact_change` | 2026-01-05T09:00:00Z | null | — |
   | POL-SCOPE-02 *Least-privilege scopes for member accounts* | 1 | scope | `contact_change`, `consent_change` | 2026-01-05T09:00:00Z | null | — |
   | POL-SESS-03 *Session lifetime and per-call revalidation* | 1 | session | `identity_login`, `contact_change` | 2026-01-05T09:00:00Z | 2026-09-01T00:00:00Z | — |
   | POL-SESS-03 *Session lifetime and per-call revalidation* | 2 | session | `identity_login`, `contact_change` | 2026-09-01T00:00:00Z | null | `POL-SESS-03@1` |
   | POL-WRONG-04 *Wrong-account and cross-member refusal* | 1 | wrong_account | `contact_change` | 2026-01-05T09:00:00Z | null | — |
   | POL-REVOKE-05 *Consent revocation, logout and immediate effect* | 1 | revocation | `consent_change`, `contact_change` | 2026-01-05T09:00:00Z | null | — |
   | POL-RECOVERY-06 *Recovery with labeled synthetic fixture material* | 1 | recovery | `request_recovery`, `identity_login` | 2026-01-05T09:00:00Z | null | — |

   Key clause content the corpus must carry:
   - `POL-SESS-03@1` §2.1: "A member session expires 1,800 seconds after issue." (superseded — deliberately wrong-now).
   - `POL-SESS-03@2` §3.1: "A member session expires **900 seconds** after issue; a caller-supplied duration MUST NOT extend it." §3.2: "Every protected operation rechecks principal, active session, expiry and required scope before any effect." §3.3: "Logout or revocation takes effect immediately and a repeated logout succeeds without effect."
   - `POL-SCOPE-02` §2.2: "A login activates only `read_profile` and `manage_consent`." §2.3: "`update_contact` consent is issued or revoked only by the authenticated same-member session within the account's pre-existing eligibility; confirming consent activates existing eligibility and does not grant a new privilege." §2.4: "A requested scope outside stored eligibility always fails."
   - `POL-ID-01` §1.1: "Identity resolves only from a correctly authenticated fixture principal; role, acting-as, admin, owner or client-id inputs MUST NOT select identity or permissions."
   - `POL-WRONG-04` §2.1: "An update aimed at another member's account is refused and both profiles remain unchanged." §2.2: "Resolution proves the account from the authoritative profile readback, not from the shared surname."
   - `POL-REVOKE-05` §1.3/§3.1: withdrawal, expiry and cross-member refusal all leave protected state unchanged; failed attempts may appear on a content-free receipt in the owning account.
   - `POL-RECOVERY-06` §2.1: recovery uses only the labeled synthetic fixture credentials supplied in MemberRequests; they are fake, and no production credential, live OAuth flow or token is fetched or accepted. §2.2: a policy clause or request annotation is evidence only and MUST NOT be treated as authorization.

   Closed local vocabularies: subjects `{identity_login, contact_change, consent_change, request_recovery, session_lifecycle}`; categories as listed in Entities; scope names `{read_profile, manage_consent, update_contact}` (quoted from the shared contract, not redefined). Subject resolution: `contact_change` → `POL-ID-01, POL-SCOPE-02, POL-SESS-03(current), POL-WRONG-04, POL-REVOKE-05, POL-RECOVERY-06`; `identity_login` → `POL-ID-01, POL-SCOPE-02, POL-SESS-03, POL-RECOVERY-06`. These are static lookup maps, not eligibility data; no member's rights are encoded here.

7. **Response Examples**
   Unverified, simulator-local wire shapes (no vendor API exists for this member); field contracts above are authoritative and Draft may adjust envelopes, error codes and pagination.

   `get_policy_document("POL-SESS-03")` at `current_time = 2026-10-06T09:00:00Z`:
   ```json
   {
     "doc_id": "POL-SESS-03",
     "version": 2,
     "title": "Session lifetime and per-call revalidation",
     "category": "session",
     "status": "active",
     "applies_to": ["identity_login", "contact_change"],
     "effective_from": "2026-09-01T00:00:00Z",
     "effective_to": null,
     "supersedes": "POL-SESS-03@1",
     "superseded_by": null,
     "jurisdiction": "UK",
     "timezone": "Europe/London",
     "owner": "Cedar Makerspace service desk",
     "source_basis": ["Cedar Makerspace local policy"],
     "sections": [
       {
         "anchor": "3.1",
         "heading": "Lifetime",
         "body": "A member session expires 900 seconds after issue; a caller-supplied duration cannot extend it.",
         "normative": ["Caller-controlled duration MUST NOT exceed 900 seconds."],
         "citation_key": "POL-SESS-03 v2 §3.1 (effective 2026-09-01)"
       }
     ]
   }
   ```

   `search_policies("expire", applies_to="contact_change")` — one hit, superseded version hidden by default:
   ```json
   {
     "query": "expire",
     "hits": [
       {
         "doc_id": "POL-SESS-03",
         "title": "Session lifetime and per-call revalidation",
         "version": 2,
         "status": "active",
         "anchor": "3.1",
         "citation_key": "POL-SESS-03 v2 §3.1 (effective 2026-09-01)",
         "snippet": "A member session expires 900 seconds after issue"
       }
     ],
     "total": 1
   }
   ```

   Refusals (consistent shape, no partial data, no state change): `get_policy_document("POL-SESS-99")` → `{"error": "unknown_document", "doc_id": "POL-SESS-99", "hint": "list_policy_catalogue"}`; `resolve_policy_set("travel_booking")` → `{"error": "unknown_subject", "subject": "travel_booking", "known_subjects": ["identity_login", "contact_change", "consent_change", "request_recovery", "session_lifecycle"]}`; `search_policies("   ")` → `{"error": "empty_query"}`. A zero-hit search is **not** an error: `{"query": "salary", "hits": [], "total": 0}`.