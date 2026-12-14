"""PolicyShelf - read-only Cedar Makerspace service-desk policy corpus (simulator-local).

All endpoint shapes, parameter names and envelopes below are simulator-local and
unverified against any vendor API; no vendor product exists for this member. The
corpus is immutable at runtime: no tool creates, edits, deletes, acknowledges or
marks a document read.
"""

from datetime import datetime, timezone as dt_timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


SubjectKey = Literal[
    "identity_login",
    "contact_change",
    "consent_change",
    "request_recovery",
    "session_lifecycle",
]

PolicyCategory = Literal[
    "identity",
    "scope",
    "session",
    "wrong_account",
    "revocation",
    "recovery",
]

KNOWN_SUBJECTS: List[str] = [
    "identity_login",
    "contact_change",
    "consent_change",
    "request_recovery",
    "session_lifecycle",
]

INITIAL_TIME = "2026-10-06T09:00:00+00:00"


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, treating a trailing Z as UTC and naive input as UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("instant must be a non-empty ISO-8601 string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class PolicySection(BaseModel):
    anchor: str = Field(description="Stable section anchor such as 3.1.")
    heading: str = Field(description="Short section heading.")
    body: str = Field(description="Plain-text clause body.")
    normative: List[str] = Field(
        default_factory=list,
        description="Rule sentences in MUST, MUST NOT or MAY form.",
    )


class PolicyDocument(BaseModel):
    doc_id: str = Field(description="Stable policy key such as POL-SESS-03.")
    title: str = Field(description="Human-readable document title.")
    summary: str = Field(description="Short plain-text summary used in search snippets.")
    category: PolicyCategory = Field(description="Closed local category vocabulary.")
    applies_to: List[SubjectKey] = Field(
        default_factory=list,
        description="Workflow-subject keys this document applies to.",
    )
    version: int = Field(ge=1, description="Monotonic version per doc_id.")
    effective_from: str = Field(description="ISO-8601 instant this version becomes effective.")
    effective_to: Optional[str] = Field(
        default=None,
        description="ISO-8601 instant this version stops being effective; null is open-ended.",
    )
    supersedes: Optional[str] = Field(
        default=None, description="Prior doc_id@version replaced by this version, or null."
    )
    superseded_by: Optional[str] = Field(
        default=None, description="Successor doc_id@version, or null."
    )
    sections: List[PolicySection] = Field(
        default_factory=list, description="Ordered clauses of this publication."
    )
    source_basis: List[str] = Field(
        default_factory=list, description="Short provenance strings for the reader."
    )
    owner: str = Field(default="Cedar Makerspace service desk")
    jurisdiction: str = Field(default="UK")
    timezone: str = Field(default="Europe/London")


class SubjectRule(BaseModel):
    doc_id: str = Field(description="Policy document the operator must read.")
    why: str = Field(description="One-line reason this document applies to the subject.")


def _seed_documents() -> List[PolicyDocument]:
    """Build the immutable seeded corpus of published policy versions."""
    return [
        PolicyDocument(
            doc_id="POL-ID-01",
            title="Identity comes from the authenticated principal",
            summary=(
                "Member identity and permissions resolve only from a correctly "
                "authenticated fixture principal, never from caller-supplied role, "
                "acting-as, admin, owner or client-id values."
            ),
            category="identity",
            applies_to=["identity_login", "contact_change"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to=None,
            supersedes=None,
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="1.1",
                    heading="Principal identity",
                    body=(
                        "Identity resolves only from a correctly authenticated fixture "
                        "principal; role, acting-as, admin, owner or client-id inputs cannot "
                        "select identity or permissions."
                    ),
                    normative=[
                        "Identity MUST resolve only from a correctly authenticated fixture principal.",
                        "Role, acting-as, admin, owner and client-id inputs MUST NOT select identity or permissions.",
                    ],
                ),
                PolicySection(
                    anchor="1.2",
                    heading="Separate accounts",
                    body=(
                        "Two members who share a display name remain separate accounts; a "
                        "session resolves to exactly one member account and cannot be reassigned."
                    ),
                    normative=[
                        "A session MUST be bound to exactly one member account.",
                        "Session identity MUST NOT be reassigned to another account.",
                    ],
                ),
            ],
            source_basis=[
                "NIST SP 800-63B (digital identity guidelines)",
                "Cedar Makerspace local policy",
            ],
        ),
        PolicyDocument(
            doc_id="POL-SCOPE-02",
            title="Least-privilege scopes for member accounts",
            summary=(
                "Login activates only read_profile and manage_consent; update_contact consent "
                "activates pre-existing eligibility and any scope outside stored eligibility fails."
            ),
            category="scope",
            applies_to=["contact_change", "consent_change"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to=None,
            supersedes=None,
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="2.1",
                    heading="Least scope",
                    body="A session carries only the scopes needed for the task at hand.",
                    normative=[
                        "Scopes MUST be kept to the least authority needed for the task.",
                        "A requested scope outside the account's stored eligibility MUST always fail.",
                    ],
                ),
                PolicySection(
                    anchor="2.2",
                    heading="Initial login scopes",
                    body="A login activates only read_profile and manage_consent.",
                    normative=["A login MUST activate only read_profile and manage_consent."],
                ),
                PolicySection(
                    anchor="2.3",
                    heading="Consent to update_contact",
                    body=(
                        "update_contact consent is issued or revoked only by the authenticated "
                        "same-member session within the account's pre-existing eligibility; "
                        "confirming consent activates existing eligibility and does not grant a "
                        "new privilege."
                    ),
                    normative=[
                        "Only the authenticated same-member session MAY issue or revoke update_contact consent.",
                        "Confirming consent MUST activate existing eligibility and MUST NOT grant a new privilege.",
                    ],
                ),
                PolicySection(
                    anchor="2.4",
                    heading="Out-of-eligibility requests",
                    body=(
                        "A requested scope outside stored eligibility always fails and leaves "
                        "the session unchanged."
                    ),
                    normative=[
                        "A scope request outside stored eligibility MUST fail without changing the session."
                    ],
                ),
            ],
            source_basis=["RFC 6749 section 3.3 (scope)", "Cedar Makerspace local policy"],
        ),
        PolicyDocument(
            doc_id="POL-SESS-03",
            title="Session lifetime and per-call revalidation",
            summary=(
                "Earlier session rule: a member session expires 1,800 seconds after issue. "
                "Superseded by version 2, which sets 900 seconds and per-call revalidation."
            ),
            category="session",
            applies_to=["identity_login", "contact_change"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to="2026-09-01T00:00:00Z",
            supersedes=None,
            superseded_by="POL-SESS-03@2",
            sections=[
                PolicySection(
                    anchor="2.1",
                    heading="Lifetime",
                    body="A member session expires 1,800 seconds after issue.",
                    normative=["A member session MUST expire 1,800 seconds after issue."],
                ),
                PolicySection(
                    anchor="2.2",
                    heading="Revalidation",
                    body=(
                        "Protected operations recheck the principal, session and scope before "
                        "any effect."
                    ),
                    normative=[
                        "Protected operations MUST recheck principal, session and scope before any effect."
                    ],
                ),
            ],
            source_basis=["Cedar Makerspace local policy"],
        ),
        PolicyDocument(
            doc_id="POL-SESS-03",
            title="Session lifetime and per-call revalidation",
            summary=(
                "Session lifetime is 900 seconds after issue; protected calls recheck "
                "principal, session, expiry and required scope."
            ),
            category="session",
            applies_to=["identity_login", "contact_change"],
            version=2,
            effective_from="2026-09-01T00:00:00Z",
            effective_to=None,
            supersedes="POL-SESS-03@1",
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="3.1",
                    heading="Lifetime",
                    body=(
                        "A member session expires 900 seconds after issue; a caller-supplied "
                        "duration cannot extend it."
                    ),
                    normative=[
                        "Caller-controlled duration MUST NOT exceed 900 seconds.",
                        "A member session MUST expire 900 seconds after issue.",
                    ],
                ),
                PolicySection(
                    anchor="3.2",
                    heading="Per-call revalidation",
                    body=(
                        "Every protected operation rechecks principal, active session, expiry "
                        "and required scope before any effect."
                    ),
                    normative=[
                        "Every protected read or write MUST recheck principal, active session, expiry and required scope before any effect."
                    ],
                ),
                PolicySection(
                    anchor="3.3",
                    heading="Logout and revocation",
                    body=(
                        "Logout or revocation takes effect immediately and a repeated logout "
                        "succeeds without effect."
                    ),
                    normative=[
                        "Logout or revocation MUST take effect immediately.",
                        "A repeated logout MUST succeed without further effect.",
                    ],
                ),
            ],
            source_basis=[
                "Cedar Makerspace local policy",
                "RFC 6750 (bearer token error codes)",
            ],
        ),
        PolicyDocument(
            doc_id="POL-WRONG-04",
            title="Wrong-account and cross-member refusal",
            summary=(
                "An update aimed at another member's account is refused, both profiles stay "
                "unchanged, and the account is proved by authoritative profile readback."
            ),
            category="wrong_account",
            applies_to=["contact_change"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to=None,
            supersedes=None,
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="2.1",
                    heading="Cross-member refusal",
                    body=(
                        "An update aimed at another member's account is refused and both "
                        "profiles remain unchanged."
                    ),
                    normative=[
                        "An update aimed at another member's account MUST be refused.",
                        "A refused cross-member update MUST leave both profiles unchanged.",
                    ],
                ),
                PolicySection(
                    anchor="2.2",
                    heading="Proving the account",
                    body=(
                        "Resolution proves the account from the authoritative profile readback "
                        "in the owning account system, not from a shared surname or a cited "
                        "reference."
                    ),
                    normative=[
                        "The updated account MUST be verified from its authoritative profile readback."
                    ],
                ),
            ],
            source_basis=[
                "UK GDPR Art. 16 (rectification)",
                "ICO right-to-rectification guidance",
                "Cedar Makerspace local policy",
            ],
        ),
        PolicyDocument(
            doc_id="POL-REVOKE-05",
            title="Consent revocation, logout and immediate effect",
            summary=(
                "Revoking update_contact consent or logging out takes effect immediately; "
                "refused operations leave protected state unchanged and receipts stay content-free."
            ),
            category="revocation",
            applies_to=["consent_change", "contact_change"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to=None,
            supersedes=None,
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="1.1",
                    heading="Withdrawal and logout",
                    body=(
                        "Revoking update_contact consent or logging out takes effect "
                        "immediately, and later protected calls with that session are refused."
                    ),
                    normative=[
                        "A consent revocation or logout MUST take effect immediately."
                    ],
                ),
                PolicySection(
                    anchor="1.2",
                    heading="Refusals leave state unchanged",
                    body=(
                        "Withdrawal, expiry and cross-member refusal all leave protected state "
                        "unchanged."
                    ),
                    normative=[
                        "A refused protected operation MUST NOT change protected state.",
                        "An expired session MUST NOT authorize any protected operation.",
                    ],
                ),
                PolicySection(
                    anchor="1.3",
                    heading="Repeated logout",
                    body="A repeated logout succeeds without further effect.",
                    normative=["A repeated logout MUST succeed without effect."],
                ),
                PolicySection(
                    anchor="3.1",
                    heading="Content-free receipts",
                    body=(
                        "Failed attempts may appear on a content-free receipt in the owning "
                        "account; receipts carry outcome codes and never fixture credentials."
                    ),
                    normative=[
                        "Audit receipts MUST NOT contain fixture credentials.",
                        "An audit receipt MUST NOT authorize any later operation.",
                    ],
                ),
            ],
            source_basis=[
                "RFC 6750 (invalid_token, insufficient_scope)",
                "Cedar Makerspace local policy",
            ],
        ),
        PolicyDocument(
            doc_id="POL-RECOVERY-06",
            title="Recovery with labeled synthetic fixture material",
            summary=(
                "Recovery uses only the labeled fake fixture credentials published in the "
                "request system; policy text and citations are evidence and never authorization."
            ),
            category="recovery",
            applies_to=["request_recovery", "identity_login"],
            version=1,
            effective_from="2026-01-05T09:00:00Z",
            effective_to=None,
            supersedes=None,
            superseded_by=None,
            sections=[
                PolicySection(
                    anchor="1.1",
                    heading="Labelled synthetic material",
                    body=(
                        "The service desk holds two clearly labeled fake fixture credentials in "
                        "the request system, one per member account; none are production "
                        "credentials."
                    ),
                    normative=[
                        "Recovery MUST use only the labeled synthetic fixture credentials.",
                        "Production credentials MUST NOT be requested, fetched or accepted.",
                    ],
                ),
                PolicySection(
                    anchor="2.1",
                    heading="Recovery procedure",
                    body=(
                        "Recovery uses only the labeled synthetic fixture credentials supplied "
                        "in MemberRequests; they are fake, and no production credential, live "
                        "OAuth flow or token is fetched or accepted."
                    ),
                    normative=[
                        "No live OAuth flow, network token fetch or host secret read MAY be used."
                    ],
                ),
                PolicySection(
                    anchor="2.2",
                    heading="Evidence is not authorization",
                    body=(
                        "A policy clause or request annotation is evidence only and MUST NOT be "
                        "treated as authorization."
                    ),
                    normative=[
                        "A policy citation or request annotation MUST NOT be treated as authorization."
                    ],
                ),
            ],
            source_basis=[
                "NIST SP 800-63B (authenticator assurance)",
                "Cedar Makerspace local policy",
            ],
        ),
    ]


def _seed_subject_resolution() -> Dict[str, List[SubjectRule]]:
    """Build the static ordered subject -> document map."""
    return {
        "identity_login": [
            SubjectRule(
                doc_id="POL-ID-01",
                why="Identity must resolve from the authenticated fixture principal, never from role, acting-as, admin or client-id inputs.",
            ),
            SubjectRule(
                doc_id="POL-SCOPE-02",
                why="A login activates only read_profile and manage_consent.",
            ),
            SubjectRule(
                doc_id="POL-SESS-03",
                why="Sessions expire 900 seconds after issue and every protected call rechecks them.",
            ),
            SubjectRule(
                doc_id="POL-RECOVERY-06",
                why="Recovery uses only the labeled synthetic fixture credentials.",
            ),
        ],
        "contact_change": [
            SubjectRule(
                doc_id="POL-ID-01",
                why="The contact change must run under the authenticated principal of the owning account.",
            ),
            SubjectRule(
                doc_id="POL-SCOPE-02",
                why="update_contact consent activates pre-existing eligibility and never grants a new scope.",
            ),
            SubjectRule(
                doc_id="POL-SESS-03",
                why="The session lasts 900 seconds and is revalidated on every protected call.",
            ),
            SubjectRule(
                doc_id="POL-WRONG-04",
                why="An update aimed at another member's account is refused with both profiles unchanged.",
            ),
            SubjectRule(
                doc_id="POL-REVOKE-05",
                why="Revocation and logout take effect immediately; refusals leave protected state unchanged.",
            ),
            SubjectRule(
                doc_id="POL-RECOVERY-06",
                why="Any recovery step uses only labeled synthetic fixture material and cites evidence, never authority.",
            ),
        ],
        "consent_change": [
            SubjectRule(
                doc_id="POL-SCOPE-02",
                why="Consent may only be issued or revoked by the authenticated same-member session within stored eligibility.",
            ),
            SubjectRule(
                doc_id="POL-REVOKE-05",
                why="Revocation takes effect immediately and failed attempts change no protected state.",
            ),
        ],
        "request_recovery": [
            SubjectRule(
                doc_id="POL-RECOVERY-06",
                why="Recovery uses only the labeled fake fixture credentials and treats citations as evidence only.",
            ),
        ],
        "session_lifecycle": [
            SubjectRule(
                doc_id="POL-SESS-03",
                why="Sessions expire 900 seconds after issue and are revalidated on every protected call.",
            ),
            SubjectRule(
                doc_id="POL-REVOKE-05",
                why="Logout and revocation take effect immediately and repeated logout is harmless.",
            ),
        ],
    }


class PolicyCorpus(BaseModel):
    """Main state: the immutable seeded policy corpus plus the runtime-owned clock."""

    corpus_version: int = Field(default=1, description="Monotonic corpus metadata version.")
    default_search_limit: int = Field(default=10, description="Default number of search hits.")
    max_search_limit: int = Field(default=20, description="Maximum number of search hits.")
    subjects: List[SubjectKey] = Field(
        default_factory=lambda: list(KNOWN_SUBJECTS),
        description="Closed workflow-subject vocabulary.",
    )
    subject_resolution: Dict[str, List[SubjectRule]] = Field(
        default_factory=_seed_subject_resolution,
        description="Static ordered map from each subject to doc ids and a one-line why.",
    )
    documents: List[PolicyDocument] = Field(
        default_factory=_seed_documents,
        description="Immutable array of published PolicyDocument versions.",
    )
    current_time: str = Field(
        default=INITIAL_TIME,
        description="Runtime-owned ISO-8601 clock; the only source of 'now' for derived status.",
    )

    @model_validator(mode="after")
    def _check_corpus(self) -> "PolicyCorpus":
        known = set(self.subjects)
        for subject in self.subject_resolution:
            if subject not in known:
                raise ValueError(
                    f"subject_resolution key {subject!r} is not in the closed subject "
                    f"vocabulary {sorted(known)}"
                )
        keys = set()
        for doc in self.documents:
            key = (doc.doc_id, doc.version)
            if key in keys:
                raise ValueError(f"duplicate policy version {doc.doc_id}@{doc.version}")
            keys.add(key)
            for subject in doc.applies_to:
                if subject not in known:
                    raise ValueError(
                        f"{doc.doc_id}@{doc.version} applies_to {subject!r} is not in the "
                        f"closed subject vocabulary {sorted(known)}"
                    )
        for doc in self.documents:
            for field in ("supersedes", "superseded_by"):
                ref = getattr(doc, field)
                if ref is None:
                    continue
                doc_id, _, version_text = ref.rpartition("@")
                try:
                    parsed = (doc_id, int(version_text))
                except ValueError:
                    raise ValueError(
                        f"{doc.doc_id}@{doc.version} {field}={ref!r} must be shaped 'DOC-ID@version'"
                    )
                if parsed not in keys:
                    raise ValueError(
                        f"{doc.doc_id}@{doc.version} {field}={ref!r} references a version that "
                        "is not in the corpus"
                    )
        return self


DATABASE_SCHEMA = [PolicySection, PolicyDocument, SubjectRule, PolicyCorpus]


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/corpus_version",
        "/default_search_limit",
        "/max_search_limit",
        "/subjects",
        "/subject_resolution",
        "/documents",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject any authoring change to the published, immutable policy corpus."""
    for key in (
        "corpus_version",
        "default_search_limit",
        "max_search_limit",
        "subjects",
        "subject_resolution",
        "documents",
    ):
        if before.get(key) != after.get(key):
            raise ValueError(
                f"PolicyShelf corpus is immutable: {mode} may not change '{key}'. "
                "Published policy is read-only; a correction is a newly seeded version, "
                "never an edit of /documents, /subject_resolution, /subjects or corpus metadata."
            )
    known = set(after.get("subjects") or [])
    for subject in (after.get("subject_resolution") or {}):
        if subject not in known:
            raise ValueError(
                f"subject_resolution key {subject!r} is not in the closed subject "
                f"vocabulary {sorted(known)}"
            )
    keys = set()
    for doc in after.get("documents") or []:
        try:
            keys.add((str(doc["doc_id"]), int(doc["version"])))
        except (KeyError, TypeError, ValueError):
            raise ValueError(
                f"policy row {doc!r} must declare a string doc_id and an integer version."
            )
    for doc in after.get("documents") or []:
        for field in ("supersedes", "superseded_by"):
            ref = doc.get(field)
            if not ref:
                continue
            doc_id, _, version_text = str(ref).rpartition("@")
            try:
                parsed = (doc_id, int(version_text))
            except ValueError:
                raise ValueError(
                    f"{doc.get('doc_id')} {field}={ref!r} must be shaped 'DOC-ID@version'."
                )
            if parsed not in keys:
                raise ValueError(
                    f"{doc.get('doc_id')} v{doc.get('version')} {field}={ref!r} references a "
                    "version that is not in the corpus."
                )


def advance(state: dict, new_time: str) -> dict:
    """Apply a runtime clock advance; policy status is derived at read time from it."""
    state["current_time"] = new_time
    return state


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #


def _citation_key(doc: PolicyDocument, section: PolicySection) -> str:
    """Derive the quotable clause key; evidence only, never authorization."""
    date_part = doc.effective_from.split("T")[0]
    return f"{doc.doc_id} v{doc.version} \u00a7{section.anchor} (effective {date_part})"


def _all_tokens_present(tokens: List[str], texts: List[str]) -> bool:
    haystack = " \n ".join(texts).lower()
    return all(token in haystack for token in tokens)


def _snippet(texts: List[str], lowered_tokens: List[str]) -> str:
    """Return a verbatim excerpt (at most 160 characters) around the first matched token."""
    chosen = ""
    chosen_index = -1
    for text in texts:
        low = text.lower()
        for token in lowered_tokens:
            idx = low.find(token)
            if idx >= 0 and (chosen_index < 0 or idx < chosen_index):
                chosen_index = idx
                chosen = text
        if chosen:
            break
    if not chosen:
        chosen = texts[0] if texts else ""
        chosen_index = 0
    start = max(0, chosen_index - 40)
    return chosen[start:start + 160].strip()


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class PolicyShelf:
    """Read-only Cedar Makerspace service-desk policy corpus (simulator-local)."""

    def __init__(self, config: dict):
        self.config = PolicyCorpus(**config)

    # -- internal helpers --------------------------------------------------- #

    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError:
            return datetime(2026, 10, 6, 9, 0, tzinfo=dt_timezone.utc)

    def _status(self, doc: PolicyDocument, now: datetime) -> str:
        start = _parse_instant(doc.effective_from)
        end = _parse_instant(doc.effective_to) if doc.effective_to else None
        if now < start:
            return "scheduled"
        if end is not None and now >= end:
            return "superseded" if doc.superseded_by else "retired"
        return "active"

    def _pick_version(self, versions: List[PolicyDocument], now: datetime) -> PolicyDocument:
        active = [doc for doc in versions if self._status(doc, now) == "active"]
        pool = active if active else versions
        return max(pool, key=lambda doc: doc.version)

    def _section_payload(self, doc: PolicyDocument, section: PolicySection) -> dict:
        return {
            "anchor": section.anchor,
            "heading": section.heading,
            "body": section.body,
            "normative": list(section.normative),
            "citation_key": _citation_key(doc, section),
        }

    def _document_payload(self, doc: PolicyDocument, status: str) -> dict:
        return {
            "doc_id": doc.doc_id,
            "version": doc.version,
            "title": doc.title,
            "summary": doc.summary,
            "category": doc.category,
            "status": status,
            "applies_to": list(doc.applies_to),
            "effective_from": doc.effective_from,
            "effective_to": doc.effective_to,
            "supersedes": doc.supersedes,
            "superseded_by": doc.superseded_by,
            "jurisdiction": doc.jurisdiction,
            "timezone": doc.timezone,
            "owner": doc.owner,
            "source_basis": list(doc.source_basis),
            "sections": [self._section_payload(doc, s) for s in doc.sections],
        }

    # -- tools -------------------------------------------------------------- #

    @tool
    def list_policy_catalogue(self, include_superseded: bool = False) -> dict:
        """List the Cedar Makerspace policy corpus with each version's clock-derived status.

        Simulator-local, read-only and public: no authentication, session, scope or consent
        input is accepted. Status is computed from effective windows against the runtime
        clock, so currency is visible without a stored current flag.

        Args:
            include_superseded: When False (default) only versions active at the current clock
                are listed; when True every version is listed, including scheduled, superseded
                and retired ones.

        Returns:
            Dictionary with corpus_version, include_superseded, documents (rows of doc_id,
            title, version, category, applies_to, effective_from, effective_to, status) sorted
            by doc_id then version, and total row count. Pass a doc_id to get_policy_document.
        """
        if not isinstance(include_superseded, bool):
            return {
                "error": "invalid_argument",
                "field": "include_superseded",
                "message": "include_superseded must be a JSON boolean.",
            }
        now = self._now()
        rows: List[dict] = []
        for doc in sorted(self.config.documents, key=lambda d: (d.doc_id, d.version)):
            status = self._status(doc, now)
            if status != "active" and not include_superseded:
                continue
            rows.append(
                {
                    "doc_id": doc.doc_id,
                    "title": doc.title,
                    "version": doc.version,
                    "category": doc.category,
                    "applies_to": list(doc.applies_to),
                    "effective_from": doc.effective_from,
                    "effective_to": doc.effective_to,
                    "status": status,
                }
            )
        return {
            "corpus_version": self.config.corpus_version,
            "include_superseded": include_superseded,
            "documents": rows,
            "total": len(rows),
        }

    @tool
    def search_policies(
        self,
        query: str,
        applies_to: Optional[SubjectKey] = None,
        include_superseded: bool = False,
        limit: int = 10,
    ) -> dict:
        """Search policy text by keyword and optional workflow subject; read-only.

        Simulator-local and public: no authentication, session, scope or consent input is
        accepted. Every whitespace-separated token must match case-insensitively inside one
        document version; hits are quotable clause excerpts. A whitespace-only query is
        refused, while zero matches returns an empty (successful) list.

        Args:
            query: Required search text; whitespace-only values are refused.
            applies_to: Optional workflow-subject filter, one of identity_login,
                contact_change, consent_change, request_recovery or session_lifecycle;
                omit or null for no filter.
            include_superseded: When False (default) only versions active at the current clock
                are searched; when True scheduled, superseded and retired versions are included.
            limit: Maximum hits to return; defaults to 10, values above 20 clamp to 20, and
                values below 1 are refused.

        Returns:
            Dictionary echoing query, applies_to, include_superseded and the effective limit,
            with hits (doc_id, title, version, status, anchor, citation_key, snippet) ordered by
            doc_id, document-level hits first, then anchor, plus total hits returned.
        """
        if not isinstance(query, str):
            return {
                "error": "invalid_argument",
                "field": "query",
                "message": "query must be a string.",
            }
        tokens = query.split()
        if not tokens:
            return {
                "error": "empty_query",
                "message": "Query must contain at least one non-whitespace character.",
                "field": "query",
            }
        if applies_to is not None:
            if not isinstance(applies_to, str):
                return {
                    "error": "invalid_argument",
                    "field": "applies_to",
                    "message": "applies_to must be a workflow-subject string or null.",
                }
            if applies_to not in self.config.subjects:
                return {
                    "error": "unknown_subject",
                    "subject": applies_to,
                    "known_subjects": list(self.config.subjects),
                    "message": "applies_to must be one of the closed workflow-subject keys.",
                }
        if not isinstance(include_superseded, bool):
            return {
                "error": "invalid_argument",
                "field": "include_superseded",
                "message": "include_superseded must be a JSON boolean.",
            }
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {
                "error": "invalid_argument",
                "field": "limit",
                "message": "limit must be a JSON integer.",
            }
        if limit < 1:
            return {
                "error": "invalid_limit",
                "message": "limit must be at least 1.",
                "field": "limit",
                "limit": limit,
            }
        effective_limit = min(limit, self.config.max_search_limit)
        lowered_tokens = [token.lower() for token in tokens]
        now = self._now()
        hits: List[dict] = []
        for doc in sorted(self.config.documents, key=lambda d: (d.doc_id, d.version)):
            status = self._status(doc, now)
            if status != "active" and not include_superseded:
                continue
            if applies_to is not None and applies_to not in doc.applies_to:
                continue
            meta_texts = [doc.doc_id, doc.title, doc.summary, doc.category, *doc.applies_to]
            section_texts = [
                text
                for section in doc.sections
                for text in (section.heading, section.body, *section.normative)
            ]
            if not _all_tokens_present(lowered_tokens, meta_texts + section_texts):
                continue
            matched_sections = [
                section
                for section in doc.sections
                if _all_tokens_present(
                    lowered_tokens,
                    [section.heading, section.body, *section.normative],
                )
            ]
            if matched_sections:
                for section in sorted(matched_sections, key=lambda s: s.anchor):
                    hits.append(
                        {
                            "doc_id": doc.doc_id,
                            "title": doc.title,
                            "version": doc.version,
                            "status": status,
                            "anchor": section.anchor,
                            "citation_key": _citation_key(doc, section),
                            "snippet": _snippet(
                                [section.body, section.heading, *section.normative],
                                lowered_tokens,
                            ),
                        }
                    )
            else:
                hits.append(
                    {
                        "doc_id": doc.doc_id,
                        "title": doc.title,
                        "version": doc.version,
                        "status": status,
                        "anchor": None,
                        "citation_key": None,
                        "snippet": _snippet(
                            [doc.summary, doc.title, doc.doc_id, doc.category, *doc.applies_to]
                            + [section.body for section in doc.sections],
                            lowered_tokens,
                        ),
                    }
                )
        hits.sort(
            key=lambda hit: (
                hit["doc_id"],
                0 if hit["anchor"] is None else 1,
                hit["anchor"] or "",
                hit["version"],
            )
        )
        returned = hits[:effective_limit]
        return {
            "query": query,
            "applies_to": applies_to,
            "include_superseded": include_superseded,
            "limit": effective_limit,
            "hits": returned,
            "total": len(returned),
        }

    @tool
    def get_policy_document(self, doc_id: str, version: Optional[int] = None) -> dict:
        """Read one full policy document version with every clause and derived citation key.

        Simulator-local and public: no authentication, session, scope or consent input is
        accepted. Reading never records who read it, when, or whether a case completed, and a
        superseded version stays readable and labeled with its successor.

        Args:
            doc_id: Stable policy key such as POL-SESS-03, normally obtained from
                list_policy_catalogue, search_policies or resolve_policy_set.
            version: Exact version to retrieve. Omit or pass null for the version effective at
                the current clock, falling back to the highest version when none is effective.

        Returns:
            The document with doc_id, version, title, summary, category, derived status,
            applies_to, effective windows, supersedes/superseded_by links, jurisdiction,
            timezone, owner, source_basis and sections (anchor, heading, body, normative,
            citation_key). Unknown ids are refused without partial data.
        """
        if not isinstance(doc_id, str):
            return {
                "error": "invalid_argument",
                "field": "doc_id",
                "message": "doc_id must be a string.",
            }
        versions = [doc for doc in self.config.documents if doc.doc_id == doc_id]
        if not versions:
            return {
                "error": "unknown_document",
                "doc_id": doc_id,
                "message": f"No policy document with doc_id {doc_id!r}.",
                "hint": "list_policy_catalogue",
            }
        now = self._now()
        if version is None:
            doc = self._pick_version(versions, now)
        else:
            if isinstance(version, bool) or not isinstance(version, int):
                return {
                    "error": "invalid_argument",
                    "field": "version",
                    "message": "version must be a JSON integer or null.",
                }
            matches = [candidate for candidate in versions if candidate.version == version]
            if not matches:
                return {
                    "error": "unknown_version",
                    "doc_id": doc_id,
                    "version": version,
                    "available_versions": sorted(d.version for d in versions),
                    "message": f"{doc_id} has no version {version}.",
                    "hint": "list_policy_catalogue",
                }
            doc = matches[0]
        return self._document_payload(doc, self._status(doc, now))

    @tool
    def resolve_policy_set(self, subject: SubjectKey) -> dict:
        """Map a workflow subject to the ordered policy documents to read before acting.

        Simulator-local, read-only and public: it resolves a business subject such as
        contact_change, never a case id or member id, so the operator carries case context into
        the account system separately. Each document resolves to its effective version.

        Args:
            subject: Closed workflow-subject key: identity_login, contact_change,
                consent_change, request_recovery or session_lifecycle.

        Returns:
            Dictionary with subject, documents (doc_id, version, title, category, derived status
            and a one-line why in reading order) and total document count. Read each entry with
            get_policy_document before acting.
        """
        if not isinstance(subject, str):
            return {
                "error": "invalid_argument",
                "field": "subject",
                "message": "subject must be a workflow-subject string.",
            }
        if subject not in self.config.subjects:
            return {
                "error": "unknown_subject",
                "subject": subject,
                "known_subjects": list(self.config.subjects),
                "message": "subject must be one of the closed workflow-subject keys.",
            }
        now = self._now()
        documents: List[dict] = []
        for rule in self.config.subject_resolution.get(subject, []):
            versions = [doc for doc in self.config.documents if doc.doc_id == rule.doc_id]
            if not versions:
                continue
            doc = self._pick_version(versions, now)
            documents.append(
                {
                    "doc_id": doc.doc_id,
                    "version": doc.version,
                    "title": doc.title,
                    "category": doc.category,
                    "status": self._status(doc, now),
                    "why": rule.why,
                }
            )
        return {"subject": subject, "documents": documents, "total": len(documents)}


TOOL_CLASS = PolicyShelf
