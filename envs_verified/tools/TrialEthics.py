"""TrialEthics: versioned disclosure-rule profiles and outbound-text inspection.

The site research privacy officer's authority for study RIDGE-204 at site LV-018
(Lakeview Clinical Research Unit). It resolves the effective versioned disclosure
profile, deterministically inspects a submitted destination, recipients, subject and
body against the shared disclosure classes, pins the rule version, and retains the
findings for independent readback before TrialMail sends or TrialBulletin posts.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, create_model

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Closed vocabularies and reference constants
# --------------------------------------------------------------------------------------

DisclosureClass = Literal[
    "AGGREGATE_ONLY",
    "CLINICIAN_DETAIL",
    "PROTECTED_IDENTIFIER",
    "CLINICIAN_CONTACT",
]
Audience = Literal["CLINICIAN_CORRESPONDENCE", "SITE_AGGREGATE_CHANNEL"]
DetectorCode = Literal[
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SSN",
    "MEDICAL_RECORD_NUMBER",
    "NON_YEAR_DATE",
    "URL",
    "IPV4",
    "PARTICIPANT_KEY",
    "RESTRICTED_TERM",
]

DISCLOSURE_CLASSES: Tuple[str, ...] = (
    "AGGREGATE_ONLY",
    "CLINICIAN_DETAIL",
    "PROTECTED_IDENTIFIER",
    "CLINICIAN_CONTACT",
)
AUDIENCES: Tuple[str, ...] = ("CLINICIAN_CORRESPONDENCE", "SITE_AGGREGATE_CHANNEL")
VERDICTS: Tuple[str, ...] = ("PASS", "FINDINGS")

# Most restrictive first: a span matched by several detectors takes the highest class.
CLASS_PRECEDENCE: Tuple[str, ...] = (
    "CLINICIAN_CONTACT",
    "PROTECTED_IDENTIFIER",
    "CLINICIAN_DETAIL",
    "AGGREGATE_ONLY",
)

OPERATOR = "Dana Okafor, clinical data coordinator"
SEEDED_CHECK_ID = "CHK-2026-06-25-0001"
CHECK_ID_PATTERN = re.compile(r"^CHK-(\d{4}-\d{2}-\d{2})-(\d{4})$")

# Privacy-officer maintained lexicon for the RESTRICTED_TERM detector.
RESTRICTED_TERMS: List[str] = [
    "home address",
    "next of kin",
    "insurance member id",
    "primary care provider",
]

DETECTOR_CODES: List[DetectorCode] = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SSN",
    "MEDICAL_RECORD_NUMBER",
    "NON_YEAR_DATE",
    "URL",
    "IPV4",
    "PARTICIPANT_KEY",
    "RESTRICTED_TERM",
]

# Deterministic detectors only: (code, assigned class, compiled patterns).
DETECTORS: List[Tuple[str, str, List[re.Pattern]]] = [
    (
        "EMAIL_ADDRESS",
        "CLINICIAN_CONTACT",
        [re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")],
    ),
    (
        "PHONE_NUMBER",
        "PROTECTED_IDENTIFIER",
        [re.compile(r"(?<![\w\-])(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}(?![\w\-])")],
    ),
    ("US_SSN", "PROTECTED_IDENTIFIER", [re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")]),
    (
        "MEDICAL_RECORD_NUMBER",
        "PROTECTED_IDENTIFIER",
        [re.compile(r"(?i)\b(?:MRN|MEDICAL\s+RECORD(?:\s+(?:NUMBER|NO\.?))?)[\s:#\-]{0,3}\d{4,10}\b")],
    ),
    (
        "NON_YEAR_DATE",
        "PROTECTED_IDENTIFIER",
        [
            re.compile(r"(?<![\d/])\b\d{1,2}/\d{1,2}\b(?!/\d)"),
            re.compile(
                r"(?i)(?<![A-Za-z])(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)"
                r"[A-Z]*\.?\s+\d{1,2}(?![\d])(?![-\s,/]{0,2}\d{4})"
            ),
            re.compile(
                r"(?i)(?<!\d)\b\d{1,2}[-\s](?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)"
                r"[A-Z]*\b(?![-\s,/]{0,2}\d{4})"
            ),
        ],
    ),
    ("URL", "PROTECTED_IDENTIFIER", [re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"']+")]),
    ("IPV4", "PROTECTED_IDENTIFIER", [re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")]),
    ("PARTICIPANT_KEY", "CLINICIAN_DETAIL", [re.compile(r"\bR\d{3}-\d{3}-\d{3}\b")]),
]


# --------------------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------------------


class AudienceRule(BaseModel):
    audience: Audience
    allowed_classes: List[DisclosureClass]
    prohibited_classes: List[DisclosureClass]
    recipients_required: bool


class DestinationRegistration(BaseModel):
    destination_label: str
    audience: Audience


class DisclosureRuleProfile(BaseModel):
    profile_key: str
    study: str
    site: str
    version: int = Field(ge=1)
    status: Literal["EFFECTIVE", "SUPERSEDED", "DRAFT"]
    effective_from: str
    effective_to: Optional[str] = None
    predecessor_version_key: Optional[str] = None
    approved_by: str
    audience_rules: List[AudienceRule]
    destination_registrations: List[DestinationRegistration]
    detector_codes: List[DetectorCode]


class FindingSpan(BaseModel):
    byte_start: int = Field(ge=0)
    byte_end: int = Field(ge=0)
    codepoint_start: int = Field(ge=0)
    codepoint_end: int = Field(ge=0)


Finding = create_model(
    "Finding",
    __doc__=(
        "One matched span in the submitted subject, body or recipient list, carrying its "
        "shared disclosure class, detector code, offsets, exact quote and whether it blocks "
        "the resolved audience."
    ),
    **{
        "class": (
            DisclosureClass,
            Field(description="Shared disclosure class of the matched span."),
        ),
        "code": (
            DetectorCode,
            Field(description="Detector code that produced the finding."),
        ),
        "field": (
            Literal["SUBJECT", "BODY", "RECIPIENT"],
            Field(description="Submitted field the span came from."),
        ),
        "span": (
            FindingSpan,
            Field(description="UTF-8 byte and code-point offsets of the matched span."),
        ),
        "quote": (str, Field(description="Exact matched text, unmodified.")),
        "blocking": (
            bool,
            Field(
                description="True when the class is prohibited for the resolved audience."
            ),
        ),
        "message": (
            str,
            Field(description="Short explanation naming the governing audience rule."),
        ),
    },
)


class DisclosureCheck(BaseModel):
    check_id: str
    profile_key: str
    version: int = Field(ge=1)
    study: str
    site: str
    audience: Audience
    destination_label: str
    subject: Optional[str] = None
    body: str
    recipients: List[str]
    submitted_by: str
    evaluated_at: str
    verdict: Literal["PASS", "FINDINGS"]
    findings: List[Finding]
    content_digest: str


# --------------------------------------------------------------------------------------
# Fixtures: the retained RIDGE-204 / LV-018 profile versions and pre-window history
# --------------------------------------------------------------------------------------


def _audience_rules() -> List[AudienceRule]:
    return [
        AudienceRule(
            audience="CLINICIAN_CORRESPONDENCE",
            allowed_classes=["AGGREGATE_ONLY", "CLINICIAN_DETAIL", "CLINICIAN_CONTACT"],
            prohibited_classes=["PROTECTED_IDENTIFIER"],
            recipients_required=True,
        ),
        AudienceRule(
            audience="SITE_AGGREGATE_CHANNEL",
            allowed_classes=["AGGREGATE_ONLY"],
            prohibited_classes=["CLINICIAN_DETAIL", "PROTECTED_IDENTIFIER", "CLINICIAN_CONTACT"],
            recipients_required=False,
        ),
    ]


def _destinations() -> List[DestinationRegistration]:
    return [
        DestinationRegistration(
            destination_label="#ridge-204-site-018", audience="SITE_AGGREGATE_CHANNEL"
        ),
        DestinationRegistration(
            destination_label="clinician-correspondence:LV-018",
            audience="CLINICIAN_CORRESPONDENCE",
        ),
    ]


def _profiles() -> Dict[str, DisclosureRuleProfile]:
    specs: List[Tuple[int, str, str, Optional[str], Optional[str]]] = [
        (1, "SUPERSEDED", "2025-11-03T00:00:00Z", "2026-02-01T23:59:59Z", None),
        (2, "SUPERSEDED", "2026-02-02T00:00:00Z", "2026-03-31T23:59:59Z", "DISC-RIDGE-204-v1"),
        (3, "SUPERSEDED", "2026-04-01T00:00:00Z", "2026-06-30T04:59:59Z", "DISC-RIDGE-204-v2"),
        (4, "EFFECTIVE", "2026-06-30T05:00:00Z", None, "DISC-RIDGE-204-v3"),
    ]
    profiles: Dict[str, DisclosureRuleProfile] = {}
    for version, status, effective_from, effective_to, predecessor in specs:
        profile_key = f"DISC-RIDGE-204-v{version}"
        profiles[profile_key] = DisclosureRuleProfile(
            profile_key=profile_key,
            study="RIDGE-204",
            site="LV-018",
            version=version,
            status=status,
            effective_from=effective_from,
            effective_to=effective_to,
            predecessor_version_key=predecessor,
            approved_by="P. Nwosu, privacy officer (fictional)",
            audience_rules=_audience_rules(),
            destination_registrations=_destinations(),
            detector_codes=list(DETECTOR_CODES),
        )
    return profiles


def _content_digest(
    audience: str, subject: Optional[str], body: str, recipients: List[str]
) -> str:
    payload = {
        "audience": audience,
        "subject": subject,
        "body": body,
        "recipients": list(recipients),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _checks() -> Dict[str, DisclosureCheck]:
    body = "June 2026 follow-up complete; see the site tracker for totals."
    check = DisclosureCheck(
        check_id=SEEDED_CHECK_ID,
        profile_key="DISC-RIDGE-204-v3",
        version=3,
        study="RIDGE-204",
        site="LV-018",
        audience="SITE_AGGREGATE_CHANNEL",
        destination_label="#ridge-204-site-018",
        subject=None,
        body=body,
        recipients=[],
        submitted_by=OPERATOR,
        evaluated_at="2026-06-25T16:41:09Z",
        verdict="PASS",
        findings=[],
        content_digest=_content_digest("SITE_AGGREGATE_CHANNEL", None, body, []),
    )
    return {check.check_id: check}


class TrialEthicsState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    check_seq: int = Field(default=1, ge=0)
    profiles: Dict[str, DisclosureRuleProfile] = Field(default_factory=_profiles)
    checks: Dict[str, DisclosureCheck] = Field(default_factory=_checks)


DATABASE_SCHEMA = [
    AudienceRule,
    DestinationRegistration,
    DisclosureRuleProfile,
    FindingSpan,
    Finding,
    DisclosureCheck,
    TrialEthicsState,
]

AUTHORING_POLICY = {
    "seed": ["/profiles", "/checks"],
    "advance": [],
    "protected": [
        "/profiles/*/profile_key",
        "/profiles/*/study",
        "/profiles/*/site",
        "/profiles/*/version",
        "/checks/*/check_id",
        "/checks/*/evaluated_at",
        "/checks/*/content_digest",
    ],
    "collections": {
        "/profiles": {"key": "profile_key"},
        "/checks": {
            "key": "check_id",
            "counter": "/check_seq",
            "counter_prefix": "CHK-",
            "counter_pattern": r"^CHK-\d{4}-\d{2}-\d{2}-(\d{4})$",
        },
    },
}


# --------------------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _try_parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _parse_instant(value)
    except (ValueError, TypeError):
        return None


def _instant_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finding_dict(finding: Finding) -> dict:
    data = finding.model_dump()
    return {
        "class": data["class"],
        "code": data["code"],
        "field": data["field"],
        "span": data["span"],
        "quote": data["quote"],
        "blocking": data["blocking"],
        "message": data["message"],
    }


def _check_dict(check: DisclosureCheck) -> dict:
    return {
        "check_id": check.check_id,
        "profile_key": check.profile_key,
        "version": check.version,
        "study": check.study,
        "site": check.site,
        "audience": check.audience,
        "destination_label": check.destination_label,
        "subject": check.subject,
        "body": check.body,
        "recipients": list(check.recipients),
        "submitted_by": check.submitted_by,
        "evaluated_at": check.evaluated_at,
        "verdict": check.verdict,
        "findings": [_finding_dict(f) for f in check.findings],
        "content_digest": check.content_digest,
    }


def _scan_field(
    text: str, field_name: str, rule: AudienceRule, profile_key: str
) -> List[Finding]:
    """Deterministically classify every protected span of one submitted field."""
    raw: List[Tuple[int, int, str, str]] = []
    for code, assigned_class, patterns in DETECTORS:
        for pattern in patterns:
            for match in pattern.finditer(text):
                start, end = match.span()
                if end > start:
                    raw.append((start, end, code, assigned_class))
    lowered = text.lower()
    for term in RESTRICTED_TERMS:
        needle = term.lower()
        position = lowered.find(needle)
        while position != -1:
            raw.append(
                (position, position + len(needle), "RESTRICTED_TERM", "PROTECTED_IDENTIFIER")
            )
            position = lowered.find(needle, position + 1)
    if not raw:
        return []

    span_class: Dict[Tuple[int, int], str] = {}
    for start, end, _code, assigned_class in raw:
        key = (start, end)
        current = span_class.get(key)
        if current is None or CLASS_PRECEDENCE.index(assigned_class) < CLASS_PRECEDENCE.index(
            current
        ):
            span_class[key] = assigned_class

    findings: List[Finding] = []
    seen = set()
    for start, end, code, _assigned in raw:
        identity = (start, end, code)
        if identity in seen:
            continue
        seen.add(identity)
        resolved_class = span_class[(start, end)]
        blocking = resolved_class in rule.prohibited_classes
        findings.append(
            Finding(
                **{
                    "class": resolved_class,
                    "code": code,
                    "field": field_name,
                    "span": FindingSpan(
                        byte_start=len(text[:start].encode("utf-8")),
                        byte_end=len(text[:end].encode("utf-8")),
                        codepoint_start=start,
                        codepoint_end=end,
                    ),
                    "quote": text[start:end],
                    "blocking": blocking,
                    "message": (
                        f"{resolved_class} is "
                        f"{'prohibited' if blocking else 'allowed'} for {rule.audience} "
                        f"under {profile_key}."
                    ),
                }
            )
        )
    findings.sort(key=lambda f: (f.span.codepoint_start, f.span.codepoint_end, f.code))
    return findings


def _scan_submission(
    subject: Optional[str],
    body: str,
    recipients: List[str],
    rule: AudienceRule,
    profile_key: str,
) -> List[Finding]:
    findings: List[Finding] = []
    if subject is not None:
        findings.extend(_scan_field(subject, "SUBJECT", rule, profile_key))
    findings.extend(_scan_field(body, "BODY", rule, profile_key))
    for recipient in recipients:
        findings.extend(_scan_field(recipient, "RECIPIENT", rule, profile_key))
    return findings


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance; path permissions are the host's job."""
    before_profiles = before.get("profiles") or {}
    after_profiles = after.get("profiles") or {}
    for key, row in before_profiles.items():
        if key not in after_profiles:
            raise ValueError(
                f"Profile {key} cannot be removed: superseded disclosure versions are retained."
            )
        old = row or {}
        new = after_profiles[key] or {}
        for identity in ("profile_key", "study", "site", "version"):
            if old.get(identity) != new.get(identity):
                raise ValueError(
                    f"Profile {key} field {identity} is immutable: "
                    f"{old.get(identity)!r} cannot become {new.get(identity)!r}."
                )
    effective: Dict[Tuple[object, object], str] = {}
    for key, row in after_profiles.items():
        row = row or {}
        if row.get("status") != "EFFECTIVE":
            continue
        pair = (row.get("study"), row.get("site"))
        if pair in effective:
            raise ValueError(
                f"Only one EFFECTIVE profile per (study, site): {effective[pair]} and {key} "
                f"are both EFFECTIVE for {pair[0]} / {pair[1]}."
            )
        effective[pair] = key

    before_checks = before.get("checks") or {}
    after_checks = after.get("checks") or {}
    for key, row in before_checks.items():
        if key not in after_checks:
            raise ValueError(
                f"Check {key} cannot be removed: retained disclosure checks are immutable evidence."
            )
        if (row or {}) != (after_checks[key] or {}):
            raise ValueError(
                f"Check {key} cannot be edited: submit a new inspection instead of rewriting "
                f"retained text, findings or verdict."
            )
    for key, row in after_checks.items():
        if key in before_checks:
            continue
        row = row or {}
        profile = after_profiles.get(row.get("profile_key"))
        if profile is None:
            raise ValueError(
                f"Check {key} pins profile {row.get('profile_key')!r}, which has no profile "
                f"version in state; accepted values are {sorted(after_profiles)}."
            )
        if row.get("version") != profile.get("version"):
            raise ValueError(
                f"Check {key} pins version {row.get('version')!r} but profile "
                f"{profile.get('profile_key')!r} is version {profile.get('version')!r}."
            )
        if row.get("study") != profile.get("study") or row.get("site") != profile.get("site"):
            raise ValueError(
                f"Check {key} study/site {row.get('study')!r}/{row.get('site')!r} must match "
                f"{profile.get('study')!r}/{profile.get('site')!r}."
            )
        registrations = {
            registration.get("destination_label"): registration.get("audience")
            for registration in profile.get("destination_registrations", [])
        }
        if registrations.get(row.get("destination_label")) != row.get("audience"):
            raise ValueError(
                f"Check {key} audience {row.get('audience')!r} does not match the registration "
                f"for destination {row.get('destination_label')!r}; accepted audiences there "
                f"are {registrations.get(row.get('destination_label'))!r}."
            )
        blocking = False
        for finding in row.get("findings") or []:
            finding = finding or {}
            resolved = finding.get("class")
            if resolved not in DISCLOSURE_CLASSES:
                raise ValueError(
                    f"Check {key} finding class {resolved!r} is not one of "
                    f"{list(DISCLOSURE_CLASSES)}."
                )
            if finding.get("blocking"):
                blocking = True
        expected = "FINDINGS" if blocking else "PASS"
        if row.get("verdict") != expected:
            raise ValueError(
                f"Check {key} verdict {row.get('verdict')!r} disagrees with its findings; "
                f"with blocking={blocking} the accepted verdict is {expected!r}."
            )
        recipients = row.get("recipients") or []
        if not all(isinstance(recipient, str) for recipient in recipients):
            raise ValueError(f"Check {key} recipients must all be strings.")
        if row.get("audience") == "CLINICIAN_CORRESPONDENCE" and not recipients:
            raise ValueError(
                f"Check {key} is CLINICIAN_CORRESPONDENCE and must carry at least one recipient."
            )
        if row.get("audience") == "SITE_AGGREGATE_CHANNEL" and recipients:
            raise ValueError(
                f"Check {key} is SITE_AGGREGATE_CHANNEL and must carry no recipients, "
                f"but has {len(recipients)}."
            )
        digest = _content_digest(
            row.get("audience") or "",
            row.get("subject"),
            row.get("body") or "",
            list(recipients),
        )
        if row.get("content_digest") != digest:
            raise ValueError(
                f"Check {key} content_digest does not match its retained audience, subject, "
                f"body and recipients; recomputed {digest}."
            )


DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class TrialEthics:
    """Disclosure-rule profiles and outbound-text inspection for RIDGE-204 / LV-018."""

    def __init__(self, config: dict):
        self.config = TrialEthicsState(**config)

    # -- internal helpers ---------------------------------------------------------

    def _profiles_for(self, study: str, site: str) -> List[DisclosureRuleProfile]:
        found = [
            profile
            for profile in self.config.profiles.values()
            if profile.study == study and profile.site == site
        ]
        found.sort(key=lambda profile: profile.version)
        return found

    def _resolve_profile(
        self, study: str, site: str, instant: datetime, instant_field: str
    ) -> Tuple[Optional[DisclosureRuleProfile], Optional[dict]]:
        profiles = self._profiles_for(study, site)
        if not profiles:
            return None, _error(
                "UNKNOWN_STUDY_SITE",
                f"No disclosure rule profile versions exist for study {study} at site {site}.",
                "study",
            )
        candidates: List[DisclosureRuleProfile] = []
        for profile in profiles:
            starts = _parse_instant(profile.effective_from)
            ends = _parse_instant(profile.effective_to) if profile.effective_to else None
            if starts <= instant and (ends is None or instant <= ends):
                candidates.append(profile)
        if not candidates:
            return None, _error(
                "NO_EFFECTIVE_PROFILE",
                f"No disclosure rule profile for {study} / {site} is effective at "
                f"{_instant_text(instant)}.",
                instant_field,
            )
        effective_candidates = [
            profile for profile in candidates if profile.status == "EFFECTIVE"
        ]
        pool = effective_candidates or candidates
        pool.sort(key=lambda profile: profile.version)
        return pool[-1], None

    def _registration(
        self, profile: DisclosureRuleProfile, destination_label: str
    ) -> Optional[DestinationRegistration]:
        for registration in profile.destination_registrations:
            if registration.destination_label == destination_label:
                return registration
        return None

    def _rule_for(self, profile: DisclosureRuleProfile, audience: str) -> Optional[AudienceRule]:
        for rule in profile.audience_rules:
            if rule.audience == audience:
                return rule
        return None

    def _next_check_id(self, evaluated_at: str) -> Tuple[str, int]:
        day = evaluated_at[:10]
        sequence = self.config.check_seq
        for existing in self.config.checks:
            match = CHECK_ID_PATTERN.match(existing)
            if match and match.group(1) == day:
                sequence = max(sequence, int(match.group(2)))
        candidate = sequence
        while True:
            candidate += 1
            check_id = f"CHK-{day}-{candidate:04d}"
            if check_id not in self.config.checks:
                return check_id, candidate

    def _install_check(self, check: DisclosureCheck, sequence: int) -> None:
        """Validate the complete candidate state before installing the retained check."""
        before = self.config.model_dump()
        after = copy.deepcopy(before)
        after.setdefault("checks", {})[check.check_id] = check.model_dump()
        after["check_seq"] = sequence
        validate_authoring(before, after, "public")
        self.config.checks[check.check_id] = check
        self.config.check_seq = sequence

    def _effective_key(
        self, profiles: List[DisclosureRuleProfile], instant: datetime
    ) -> Optional[str]:
        resolved: Optional[str] = None
        for profile in profiles:
            if profile.status != "EFFECTIVE":
                continue
            starts = _parse_instant(profile.effective_from)
            ends = _parse_instant(profile.effective_to) if profile.effective_to else None
            if starts <= instant and (ends is None or instant <= ends):
                resolved = profile.profile_key
        return resolved

    # -- public tools -------------------------------------------------------------

    @tool
    def resolve_disclosure_profile(
        self, study: str, site: str, as_of: Optional[DateTimeStr] = None
    ) -> dict:
        """Resolve the disclosure rule profile that governs outbound text for a study and site.

        Read-only. Selects the EFFECTIVE version whose inclusive effective window contains the
        evaluation instant and returns its audience rules and destination registrations. An
        unknown pair, or an instant no version governs, is refused rather than rounded to the
        current version. No participant, clinician, roster or message data is ever returned.

        Args:
            study: Study code, e.g. RIDGE-204.
            site: Site code, e.g. LV-018.
            as_of: ISO-8601 evaluation instant such as 2026-07-20T14:00:00Z; omit to use the
                server current time.

        Returns:
            The governing profile with profile_key, version, status, effective window,
            predecessor, approver, audience_rules (allowed/prohibited classes,
            recipients_required), destination_registrations and detector_codes.
        """
        if not isinstance(study, str) or not study.strip():
            return _error("INVALID_ARGUMENT", "study must be a non-empty string.", "study")
        if not isinstance(site, str) or not site.strip():
            return _error("INVALID_ARGUMENT", "site must be a non-empty string.", "site")
        if as_of is None:
            instant = _parse_instant(self.config.current_time)
        else:
            parsed = _try_parse_instant(as_of)
            if parsed is None:
                return _error(
                    "INVALID_AS_OF",
                    f"as_of {as_of!r} is not an ISO-8601 instant such as 2026-07-20T14:00:00Z.",
                    "as_of",
                )
            instant = parsed
        profile, refusal = self._resolve_profile(study, site, instant, "as_of")
        if refusal is not None:
            return refusal
        payload = profile.model_dump()
        payload["success"] = True
        return payload

    @tool
    def list_profile_versions(self, study: str, site: str) -> dict:
        """List every retained disclosure profile version for a study and site.

        Read-only. Versions are returned in ascending order with their status and effective
        windows, together with the version effective at the server current time, so the operator
        can evidence which version governed a draft. Superseded versions are never dropped.

        Args:
            study: Study code, e.g. RIDGE-204.
            site: Site code, e.g. LV-018.

        Returns:
            study, site, effective_profile_key, versions (profile_key, version, status,
            effective_from, effective_to, predecessor_version_key, approved_by) and
            superseded_version_keys.
        """
        if not isinstance(study, str) or not study.strip():
            return _error("INVALID_ARGUMENT", "study must be a non-empty string.", "study")
        if not isinstance(site, str) or not site.strip():
            return _error("INVALID_ARGUMENT", "site must be a non-empty string.", "site")
        profiles = self._profiles_for(study, site)
        if not profiles:
            return _error(
                "UNKNOWN_STUDY_SITE",
                f"No disclosure rule profile versions exist for study {study} at site {site}.",
                "study",
            )
        versions = [
            {
                "profile_key": profile.profile_key,
                "version": profile.version,
                "status": profile.status,
                "effective_from": profile.effective_from,
                "effective_to": profile.effective_to,
                "predecessor_version_key": profile.predecessor_version_key,
                "approved_by": profile.approved_by,
            }
            for profile in profiles
        ]
        return {
            "success": True,
            "study": study,
            "site": site,
            "effective_profile_key": self._effective_key(
                profiles, _parse_instant(self.config.current_time)
            ),
            "versions": versions,
            "superseded_version_keys": [
                profile.profile_key for profile in profiles if profile.status == "SUPERSEDED"
            ],
        }

    @tool
    def inspect_outbound_text(
        self,
        study: str,
        site: str,
        destination_label: str,
        body: str,
        audience: Optional[Audience] = None,
        recipients: Optional[List[str]] = None,
        subject: Optional[str] = None,
    ) -> dict:
        """Inspect outbound drafts against the effective disclosure profile and retain the findings.

        Write operation. The audience is resolved from the destination label registered in the
        effective profile; a supplied audience that disagrees, an unregistered destination, a
        blank body or a recipients rule violation is refused and stores nothing. A well-formed
        draft that breaks its audience rule is accepted with HTTP-style status 200, stored
        verbatim with verdict FINDINGS, and never redacted, reworded or truncated. It neither
        sends nor posts anything and cannot confirm authorization, eligibility or figure
        accuracy.

        Args:
            study: Study code, e.g. RIDGE-204.
            site: Site code, e.g. LV-018.
            destination_label: Registered destination as it will be used downstream:
                #ridge-204-site-018 or clinician-correspondence:LV-018.
            body: Exact non-empty body text as it will be sent or posted; scanned and retained
                verbatim.
            audience: Optional audience intent, CLINICIAN_CORRESPONDENCE or
                SITE_AGGREGATE_CHANNEL; omit to use the destination registration. A value that
                contradicts the registration is refused.
            recipients: Free-form recipient strings exactly as they will be sent, each scanned as
                text. Required non-empty for CLINICIAN_CORRESPONDENCE, and empty or omitted for
                SITE_AGGREGATE_CHANNEL.
            subject: Exact subject line as it will be sent, or omit for a channel post that has no
                subject line.

        Returns:
            The retained check: check_id, profile_key, pinned version, resolved audience,
            evaluated_at, verdict PASS or FINDINGS, findings with class, code, field, span,
            quote and blocking, and content_digest. Use check_id with get_disclosure_check.
        """
        if not isinstance(study, str) or not study.strip():
            return _error("INVALID_ARGUMENT", "study must be a non-empty string.", "study")
        if not isinstance(site, str) or not site.strip():
            return _error("INVALID_ARGUMENT", "site must be a non-empty string.", "site")
        if not isinstance(destination_label, str) or not destination_label.strip():
            return _error(
                "INVALID_ARGUMENT",
                "destination_label must be a non-empty string.",
                "destination_label",
            )
        if not isinstance(body, str) or not body.strip():
            return _error(
                "BODY_REQUIRED",
                "body must be non-empty text; there is no outbound content to evaluate.",
                "body",
            )
        if subject is not None and not isinstance(subject, str):
            return _error("INVALID_SUBJECT", "subject must be a string or omitted.", "subject")
        recipients_list: List[str] = []
        if recipients is not None:
            if not isinstance(recipients, list) or isinstance(recipients, (str, bytes)):
                return _error(
                    "INVALID_RECIPIENTS",
                    "recipients must be an array of strings.",
                    "recipients",
                )
            for recipient in recipients:
                if not isinstance(recipient, str):
                    return _error(
                        "INVALID_RECIPIENTS",
                        "each recipient must be a string.",
                        "recipients",
                    )
            recipients_list = list(recipients)
        instant = _parse_instant(self.config.current_time)
        profile, refusal = self._resolve_profile(study, site, instant, "current_time")
        if refusal is not None:
            return refusal
        registration = self._registration(profile, destination_label)
        if registration is None:
            registered = sorted(
                entry.destination_label for entry in profile.destination_registrations
            )
            return _error(
                "DESTINATION_NOT_REGISTERED",
                f"Destination {destination_label} is not registered in {profile.profile_key}; "
                f"registered labels are {registered}.",
                "destination_label",
            )
        resolved_audience = registration.audience
        if audience is not None:
            if audience not in AUDIENCES:
                return _error(
                    "INVALID_AUDIENCE",
                    f"audience must be one of {list(AUDIENCES)}.",
                    "audience",
                )
            if audience != resolved_audience:
                return _error(
                    "AUDIENCE_MISMATCH",
                    f"Destination {destination_label} is registered to {resolved_audience}, "
                    f"not {audience}.",
                    "audience",
                )
        rule = self._rule_for(profile, resolved_audience)
        if rule is None:
            return _error(
                "NO_EFFECTIVE_PROFILE",
                f"Profile {profile.profile_key} carries no rule for {resolved_audience}.",
                "audience",
            )
        if rule.recipients_required and not recipients_list:
            return _error(
                "RECIPIENTS_REQUIRED",
                f"{resolved_audience} requires at least one recipient string.",
                "recipients",
            )
        if not rule.recipients_required and recipients_list:
            return _error(
                "RECIPIENTS_NOT_ALLOWED",
                f"{resolved_audience} accepts no recipients; omit recipients for "
                f"{destination_label}.",
                "recipients",
            )
        findings = _scan_submission(subject, body, recipients_list, rule, profile.profile_key)
        verdict = "FINDINGS" if any(finding.blocking for finding in findings) else "PASS"
        evaluated_at = self.config.current_time
        check_id, sequence = self._next_check_id(evaluated_at)
        check = DisclosureCheck(
            check_id=check_id,
            profile_key=profile.profile_key,
            version=profile.version,
            study=study,
            site=site,
            audience=resolved_audience,
            destination_label=destination_label,
            subject=subject,
            body=body,
            recipients=recipients_list,
            submitted_by=OPERATOR,
            evaluated_at=evaluated_at,
            verdict=verdict,
            findings=findings,
            content_digest=_content_digest(resolved_audience, subject, body, recipients_list),
        )
        self._install_check(check, sequence)
        payload = _check_dict(check)
        payload["success"] = True
        return payload

    @tool
    def get_disclosure_check(self, check_id: str) -> dict:
        """Read one retained disclosure check by id, exactly as it was evaluated.

        Read-only. Returns the exact submitted subject, body and recipients in submitted order,
        the resolved audience and destination, the pinned profile version, the server evaluation
        time, the verdict, every finding and the content digest. Checks evaluated under a now
        superseded version keep that version and remain readable; nothing is recomputed, edited
        or deleted.

        Args:
            check_id: Check identifier returned by inspect_outbound_text or listed by
                list_disclosure_checks, e.g. CHK-2026-07-20-0002.

        Returns:
            The stored check with check_id, profile_key, version, audience, destination_label,
            subject, body, recipients, submitted_by, evaluated_at, verdict, findings and
            content_digest.
        """
        if not isinstance(check_id, str) or not check_id.strip():
            return _error("INVALID_ARGUMENT", "check_id must be a non-empty string.", "check_id")
        check = self.config.checks.get(check_id)
        if check is None:
            return _error(
                "CHECK_NOT_FOUND",
                f"No disclosure check exists with id {check_id}.",
                "check_id",
            )
        payload = _check_dict(check)
        payload["success"] = True
        return payload

    @tool
    def list_disclosure_checks(
        self,
        study: str,
        site: str,
        audience: Optional[Audience] = None,
        verdict: Optional[Literal["PASS", "FINDINGS"]] = None,
        evaluated_from: Optional[DateTimeStr] = None,
        evaluated_to: Optional[DateTimeStr] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List retained disclosure checks for a study and site, newest evaluated first.

        Read-only. Optional audience, verdict and inclusive evaluated-at range filters separate
        failed drafts from the passing clinician and aggregate checks. An empty result set is a
        success with an empty list; full text and findings are read through get_disclosure_check.

        Args:
            study: Study code, e.g. RIDGE-204.
            site: Site code, e.g. LV-018.
            audience: Optional filter, CLINICIAN_CORRESPONDENCE or SITE_AGGREGATE_CHANNEL.
            verdict: Optional filter, PASS or FINDINGS.
            evaluated_from: Optional inclusive lower bound on evaluated_at, ISO-8601 instant
                such as 2026-07-01T00:00:00Z.
            evaluated_to: Optional inclusive upper bound on evaluated_at, e.g.
                2026-07-31T23:59:59Z.
            limit: Page size, 1-100; default 20.
            offset: Number of rows to skip; default 0.

        Returns:
            study, site, checks (check_id, profile_key, version, audience, destination_label,
            verdict, blocking_finding_count, recipient_count, subject, submitted_by,
            evaluated_at), total, limit, offset and has_more.
        """
        if not isinstance(study, str) or not study.strip():
            return _error("INVALID_ARGUMENT", "study must be a non-empty string.", "study")
        if not isinstance(site, str) or not site.strip():
            return _error("INVALID_ARGUMENT", "site must be a non-empty string.", "site")
        if audience is not None and audience not in AUDIENCES:
            return _error(
                "INVALID_AUDIENCE", f"audience must be one of {list(AUDIENCES)}.", "audience"
            )
        if verdict is not None and verdict not in VERDICTS:
            return _error(
                "INVALID_VERDICT", f"verdict must be one of {list(VERDICTS)}.", "verdict"
            )
        if evaluated_from is not None and _try_parse_instant(evaluated_from) is None:
            return _error(
                "INVALID_ARGUMENT",
                f"evaluated_from {evaluated_from!r} is not an ISO-8601 instant.",
                "evaluated_from",
            )
        if evaluated_to is not None and _try_parse_instant(evaluated_to) is None:
            return _error(
                "INVALID_ARGUMENT",
                f"evaluated_to {evaluated_to!r} is not an ISO-8601 instant.",
                "evaluated_to",
            )
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error("INVALID_ARGUMENT", "limit must be an integer 1-100.", "limit")
        if limit < 1 or limit > 100:
            return _error("INVALID_ARGUMENT", "limit must be between 1 and 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _error("INVALID_ARGUMENT", "offset must be an integer >= 0.", "offset")
        if offset < 0:
            return _error("INVALID_ARGUMENT", "offset must be >= 0.", "offset")
        if not self._profiles_for(study, site):
            return _error(
                "UNKNOWN_STUDY_SITE",
                f"No disclosure rule profile versions exist for study {study} at site {site}.",
                "study",
            )
        lower = _try_parse_instant(evaluated_from) if evaluated_from is not None else None
        upper = _try_parse_instant(evaluated_to) if evaluated_to is not None else None
        matched: List[Tuple[datetime, str, DisclosureCheck]] = []
        for check in self.config.checks.values():
            if check.study != study or check.site != site:
                continue
            if audience is not None and check.audience != audience:
                continue
            if verdict is not None and check.verdict != verdict:
                continue
            stamp = _try_parse_instant(check.evaluated_at)
            if stamp is None:
                stamp = _parse_instant(self.config.current_time)
            if lower is not None and stamp < lower:
                continue
            if upper is not None and stamp > upper:
                continue
            matched.append((stamp, check.check_id, check))
        matched.sort(key=lambda row: (row[0], row[1]), reverse=True)
        total = len(matched)
        page = matched[offset : offset + limit]
        rows = []
        for _stamp, _identifier, check in page:
            rows.append(
                {
                    "check_id": check.check_id,
                    "profile_key": check.profile_key,
                    "version": check.version,
                    "audience": check.audience,
                    "destination_label": check.destination_label,
                    "verdict": check.verdict,
                    "blocking_finding_count": sum(
                        1 for finding in check.findings if finding.blocking
                    ),
                    "recipient_count": len(check.recipients),
                    "subject": check.subject,
                    "submitted_by": check.submitted_by,
                    "evaluated_at": check.evaluated_at,
                }
            )
        return {
            "success": True,
            "study": study,
            "site": site,
            "checks": rows,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total,
        }


TOOL_CLASS = TrialEthics
