"""AnswerLibrary environment.

Versioned published-answer library for Palmetto Process Supply support, operated by
the signed-in knowledge editor.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

SIGNED_IN_EDITOR = "editor.kb"
ANSWER_STATUSES = ("draft", "in_review", "approved", "published", "retired", "withdrawn")
HTML_BASE = "https://kb.palmettoprocess.example/answers/"
LOCALE = "en-us"


def _parse_instant(value: str):
    """Parse an ISO 8601 instant with a timezone; return None when malformed."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _page_args(page, per_page):
    """Validate paging arguments; return (page, per_page, error)."""
    page_no = 1 if page is None else page
    per_page_no = 20 if per_page is None else per_page
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
        return 0, 0, _err("invalid_page", "page must be an integer of at least 1.", "page")
    if (
        isinstance(per_page_no, bool)
        or not isinstance(per_page_no, int)
        or per_page_no < 1
        or per_page_no > 100
    ):
        return 0, 0, _err(
            "invalid_per_page", "per_page must be an integer between 1 and 100.", "per_page"
        )
    return page_no, per_page_no, None


def _snippet(body: str, terms: List[str]) -> str:
    """Build a short plain-text snippet around the first matched term."""
    text = re.sub(r"<[^>]+>", " ", body or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    lower = text.lower()
    pos = -1
    for term in terms:
        found = lower.find(term)
        if found >= 0 and (pos < 0 or found < pos):
            pos = found
    if pos < 0:
        return text[:160]
    start = max(0, pos - 40)
    end = min(len(text), start + 160)
    return ("\u2026" if start > 0 else "") + text[start:end] + (
        "\u2026" if end < len(text) else ""
    )

AUTHORING_POLICY = {
    "seed": [
        "/answers",
        "/answer_seq",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/products",
        "/symptom_tags",
        "/applicability_scope_types",
        "/answers/*/answer_ref",
    ],
    "collections": {
        "/answers": {"key": "answer_ref", "counter": "/answer_seq"},
    },
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"success": False, "error": code, "code": code, "message": message}
    if field:
        body["field"] = field
    return body


# --------------------------------------------------------------------------- #
# Reference data models
# --------------------------------------------------------------------------- #

ProductStatus = Literal["active", "discontinued"]

PRODUCT_SEED: List[dict] = [
    {"product_code": "TF-12", "name": "PTFE flange gasket kit",
     "category": "sealing", "status": "active"},
    {"product_code": "PX-40", "name": "Centrifugal pump seal kit",
     "category": "rotating equipment", "status": "active"},
    {"product_code": "HV-200", "name": "Hydraulic hose assembly",
     "category": "fluid power", "status": "active"},
    {"product_code": "VB-8", "name": "Ball valve, 2-inch",
     "category": "valves", "status": "active"},
    {"product_code": "CB-3", "name": "Conveyor belt splice kit",
     "category": "material handling", "status": "discontinued"},
    {"product_code": "FL-90", "name": "Filter cartridge",
     "category": "filtration", "status": "active"},
]

SYMPTOM_SEED: List[dict] = [
    {"code": "leak", "label": "Leak",
     "description": "Fluid or gas escaping at a joint or seal."},
    {"code": "premature_wear", "label": "Premature wear",
     "description": "Component worn out well before its expected service life."},
    {"code": "wrong_fit", "label": "Wrong fit",
     "description": "Replacement part does not seat or align as the drawing requires."},
    {"code": "seal_failure", "label": "Seal failure",
     "description": "A seal loses containment pressure during normal operation."},
    {"code": "corrosion", "label": "Corrosion",
     "description": "Chemical or galvanic attack on the wetted or exposed surface."},
    {"code": "noise_vibration", "label": "Noise or vibration",
     "description": "Abnormal sound or vibration from an installed assembly."},
    {"code": "installation_error", "label": "Installation error",
     "description": "Assembly or commissioning step performed out of sequence or torque."},
    {"code": "documentation_mismatch", "label": "Documentation mismatch",
     "description": "Published instructions disagree with the part or machine as shipped."},
]

SCOPE_TYPES = ["model", "serial_prefix", "batch_lot", "exclusion"]


class Product(BaseModel):
    product_code: str = Field(description="Stable catalog code, e.g. TF-12.")
    name: str = Field(description="Human-readable product name.")
    category: str = Field(description="Product family.")
    status: ProductStatus = Field(description="active or discontinued.")


class SymptomTag(BaseModel):
    code: str = Field(description="Stable symptom code.")
    label: str = Field(description="Human-readable symptom label.")
    description: str = Field(description="When the symptom tag applies.")


class Applicability(BaseModel):
    models: List[str] = Field(default_factory=list, description="Covered models.")
    serial_prefixes: List[str] = Field(default_factory=list, description="Covered serial prefixes.")
    batch_lots: List[str] = Field(default_factory=list, description="Covered batch lots.")
    exclusions: str = Field(default="", description="Human-readable limitation.")
    note: str = Field(default="", description="Short applicability note.")


ApprovalState = Literal["draft", "in_review", "approved", "returned"]
AnswerStatus = Literal["draft", "in_review", "approved", "published", "retired", "withdrawn"]


class AnswerVersion(BaseModel):
    answer_ref: str = Field(description="Owning answer reference.")
    version_number: int = Field(ge=1, description="1-based version number.")
    title: str = Field(description="Answer title.")
    body: str = Field(description="Explanation and steps.")
    product_code: str = Field(description="Catalog product code.")
    symptom_tag_codes: List[str] = Field(default_factory=list, description="Symptom codes.")
    applicability: Applicability = Field(
        default_factory=Applicability, description="Applicability scopes."
    )
    change_note: Optional[str] = Field(default=None, description="Why this version exists.")
    approval_state: ApprovalState = Field(default="draft", description="Editorial gate state.")
    approved_by: Optional[str] = Field(default=None, description="Approving editor.")
    approved_at: Optional[str] = Field(default=None, description="Approval instant (UTC).")
    review_note: Optional[str] = Field(default=None, description="Note recorded with approval.")
    return_reason: Optional[str] = Field(default=None, description="Last return reason.")
    published_at: Optional[str] = Field(default=None, description="Publication instant (UTC).")
    superseded_at: Optional[str] = Field(default=None, description="Supersession instant.")
    superseded_by_version: Optional[int] = Field(default=None, description="Replacement version.")
    retired_at: Optional[str] = Field(default=None, description="Retirement instant.")
    retirement_reason: Optional[str] = Field(default=None, description="Retirement reason.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Withdrawal reason.")
    reinstated_at: Optional[str] = Field(default=None, description="Reinstatement instant.")
    reinstatement_reason: Optional[str] = Field(default=None, description="Reinstatement reason.")
    author_id: str = Field(description="Author of this version.")
    created_at: str = Field(description="Creation instant (UTC).")
    updated_at: str = Field(description="Last change instant (UTC).")


class Answer(BaseModel):
    answer_ref: str = Field(description="Stable answer reference, e.g. KB-0117.")
    status: AnswerStatus = Field(default="draft", description="Live editorial state.")
    current_published_version: Optional[int] = Field(
        default=None, description="Currently published version number."
    )
    latest_version_number: int = Field(default=1, ge=1, description="Highest version number.")
    author_id: str = Field(description="Creating editor.")
    created_at: str = Field(description="Creation instant (UTC).")
    updated_at: str = Field(description="Last change instant (UTC).")
    versions: List[AnswerVersion] = Field(default_factory=list, description="Version chain.")


# --------------------------------------------------------------------------- #
# Opening fixtures (all stamped before 2026-07-20T14:00:00+00:00)
# --------------------------------------------------------------------------- #

def _v(**kwargs) -> AnswerVersion:
    return AnswerVersion(**kwargs)


_OPEN = "2026-07-20T14:00:00+00:00"

_ANSWERS_SEED: Dict[str, Answer] = {
    "KB-0117": Answer(
        answer_ref="KB-0117",
        status="published",
        current_published_version=3,
        latest_version_number=3,
        author_id=SIGNED_IN_EDITOR,
        created_at="2026-05-04T13:12:07Z",
        updated_at="2026-07-02T13:41:55Z",
        versions=[
            _v(
                answer_ref="KB-0117", version_number=1,
                title="Gasket kit leaks at the flange after replacement",
                body="<p>Check the flange face for scoring and reseat the gasket.</p>",
                product_code="TF-12", symptom_tag_codes=["leak"],
                applicability=Applicability(note="Covers 2024 production runs."),
                approval_state="approved", approved_by=SIGNED_IN_EDITOR,
                approved_at="2026-05-04T13:18:00Z",
                published_at="2026-05-04T13:20:00Z",
                superseded_at="2026-06-10T15:00:00Z", superseded_by_version=2,
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-05-04T13:12:07Z", updated_at="2026-06-10T15:00:00Z",
            ),
            _v(
                answer_ref="KB-0117", version_number=2,
                title="Gasket kit leaks at the flange after replacement",
                body="<p>Clean the flange face, replace the gasket and torque to 40 ft-lb.</p>",
                product_code="TF-12", symptom_tag_codes=["leak", "wrong_fit"],
                applicability=Applicability(
                    models=["TF-12A"],
                    note="Covers 2024 and early 2025 production runs.",
                ),
                change_note="Added wrong_fit symptom tag and model scope.",
                approval_state="approved", approved_by=SIGNED_IN_EDITOR,
                approved_at="2026-06-10T14:40:00Z",
                published_at="2026-06-10T15:00:00Z",
                superseded_at="2026-07-02T13:41:55Z", superseded_by_version=3,
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-06-10T14:20:00Z", updated_at="2026-07-02T13:41:55Z",
            ),
            _v(
                answer_ref="KB-0117", version_number=3,
                title="Gasket kit leaks at the flange after replacement",
                body="<p>Torque the flange bolts in a star pattern to 45 ft-lb and recheck after 24 hours.</p>",
                product_code="TF-12", symptom_tag_codes=["leak", "wrong_fit"],
                applicability=Applicability(
                    models=["TF-12A"],
                    serial_prefixes=["TF12-2025-"],
                    batch_lots=["LOT-24H"],
                    exclusions="not for steam service above 150 psi",
                    note="Covers 2025 production runs only.",
                ),
                change_note="Added serial prefix TF12-2025- and LOT-24H scope.",
                approval_state="approved", approved_by=SIGNED_IN_EDITOR,
                approved_at="2026-07-02T13:05:00Z",
                review_note="Torque figure verified against vendor bulletin.",
                published_at="2026-07-02T13:41:55Z",
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-06-28T15:02:00Z", updated_at="2026-07-02T13:41:55Z",
            ),
        ],
    ),
    "KB-0121": Answer(
        answer_ref="KB-0121",
        status="in_review",
        current_published_version=None,
        latest_version_number=1,
        author_id=SIGNED_IN_EDITOR,
        created_at="2026-07-16T19:30:00Z",
        updated_at="2026-07-17T13:15:00Z",
        versions=[
            _v(
                answer_ref="KB-0121", version_number=1,
                title="Pump seal kit weeps at start-up",
                body="<p>Confirm the seal faces are clean and the gland is evenly tightened.</p>",
                product_code="PX-40", symptom_tag_codes=["seal_failure", "premature_wear"],
                applicability=Applicability(note="Applies to PX-40 kits installed after 2024."),
                approval_state="in_review",
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-07-16T19:30:00Z", updated_at="2026-07-17T13:15:00Z",
            ),
        ],
    ),
    "KB-0098": Answer(
        answer_ref="KB-0098",
        status="retired",
        current_published_version=None,
        latest_version_number=2,
        author_id=SIGNED_IN_EDITOR,
        created_at="2026-02-02T16:00:00Z",
        updated_at="2026-06-30T18:00:00Z",
        versions=[
            _v(
                answer_ref="KB-0098", version_number=1,
                title="Conveyor belt splice kit pulling apart at the lacing",
                body="<p>Re-set the lacing and re-tension the belt.</p>",
                product_code="CB-3", symptom_tag_codes=["premature_wear"],
                applicability=Applicability(note="Covers 2023 CB-3 splice kits."),
                approval_state="approved", approved_by=SIGNED_IN_EDITOR,
                approved_at="2026-02-02T16:10:00Z",
                published_at="2026-02-02T16:20:00Z",
                superseded_at="2026-03-11T16:20:00Z", superseded_by_version=2,
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-02-02T16:00:00Z", updated_at="2026-03-11T16:20:00Z",
            ),
            _v(
                answer_ref="KB-0098", version_number=2,
                title="Conveyor belt splice kit pulling apart at the lacing",
                body="<p>Replace the splice bar and torque the fasteners evenly.</p>",
                product_code="CB-3", symptom_tag_codes=["premature_wear", "wrong_fit"],
                applicability=Applicability(note="Covers 2023 and 2024 CB-3 splice kits."),
                change_note="Added wrong_fit symptom tag and 2024 scope.",
                approval_state="approved", approved_by=SIGNED_IN_EDITOR,
                approved_at="2026-03-11T16:05:00Z",
                published_at="2026-03-11T16:20:00Z",
                retired_at="2026-06-30T18:00:00Z",
                retirement_reason="CB-3 splice kit discontinued; replaced by CB-4 guidance.",
                author_id=SIGNED_IN_EDITOR,
                created_at="2026-03-11T15:40:00Z", updated_at="2026-06-30T18:00:00Z",
            ),
        ],
    ),
}


class MainModel(BaseModel):
    current_time: str = Field(default=_OPEN, description="Environment clock (UTC ISO 8601).")
    answer_seq: int = Field(default=121, ge=0, description="Answer reference counter.")
    products: Dict[str, Product] = Field(default_factory=dict, description="Product catalog.")
    symptom_tags: Dict[str, SymptomTag] = Field(
        default_factory=dict, description="Closed symptom vocabulary."
    )
    applicability_scope_types: List[str] = Field(
        default_factory=lambda: list(SCOPE_TYPES), description="Applicability scope types."
    )
    answers: Dict[str, Answer] = Field(default_factory=dict, description="Answers by reference.")


DATABASE_SCHEMA = [Product, SymptomTag, Applicability, AnswerVersion, Answer, MainModel]


# --------------------------------------------------------------------------- #
# Authoring validation
# --------------------------------------------------------------------------- #

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits against domain invariants."""
    products = after.get("products", {}) or {}
    tags = after.get("symptom_tags", {}) or {}
    answers = after.get("answers", {}) or {}
    before_answers = before.get("answers", {}) or {}

    for code, prod in products.items():
        if prod.get("product_code") != code:
            raise ValueError(
                f"products[{code}].product_code must equal its key; "
                f"accepted values are the catalog codes."
            )
        if prod.get("status") not in ("active", "discontinued"):
            raise ValueError(
                f"products[{code}].status must be 'active' or 'discontinued'."
            )

    for code, tag in tags.items():
        if tag.get("code") != code:
            raise ValueError(f"symptom_tags[{code}].code must equal its key.")

    for ref, ans in answers.items():
        if ans.get("answer_ref") != ref:
            raise ValueError(f"answers[{ref}].answer_ref must equal its key.")
        if ans.get("status") not in ANSWER_STATUSES:
            raise ValueError(
                f"answers[{ref}].status must be one of {list(ANSWER_STATUSES)}."
            )
        versions = ans.get("versions", []) or []
        numbers = [v.get("version_number") for v in versions]
        if len(numbers) != len(set(numbers)):
            raise ValueError(f"answers[{ref}].versions has duplicate version_number values.")
        if numbers != sorted(numbers):
            raise ValueError(f"answers[{ref}].versions must be ordered by version_number.")
        for v in versions:
            if v.get("answer_ref") != ref:
                raise ValueError(
                    f"answers[{ref}].versions[{v.get('version_number')}].answer_ref must be {ref}."
                )
            if v.get("product_code") not in products:
                raise ValueError(
                    f"answers[{ref}].versions[{v.get('version_number')}].product_code "
                    f"{v.get('product_code')!r} is not in the product catalog."
                )
            for code in v.get("symptom_tag_codes", []) or []:
                if code not in tags:
                    raise ValueError(
                        f"answers[{ref}].versions[{v.get('version_number')}].symptom_tag_codes "
                        f"contains unknown code {code!r}."
                    )
        current = ans.get("current_published_version")
        if current is not None:
            published = [v for v in versions if v.get("published_at")]
            if not any(v.get("version_number") == current for v in published):
                raise ValueError(
                    f"answers[{ref}].current_published_version {current} is not a published version."
                )
            others = [v for v in published
                      if v.get("version_number") != current and not v.get("superseded_at")
                      and not v.get("retired_at") and not v.get("withdrawn_at")]
            if others:
                raise ValueError(
                    f"answers[{ref}] would have more than one live published version; "
                    f"only {current} may be current."
                )
        elif ans.get("status") == "published":
            raise ValueError(
                f"answers[{ref}].status 'published' requires current_published_version."
            )

    for ref, ans in before_answers.items():
        if ref not in answers:
            published = [v for v in ans.get("versions", []) if v.get("published_at")]
            if published:
                raise ValueError(
                    f"answers[{ref}] has published versions and cannot be removed from the library."
                )
            continue
        old_pub = {v.get("version_number") for v in ans.get("versions", []) if v.get("published_at")}
        new_versions = {v.get("version_number"): v for v in answers[ref].get("versions", [])}
        for number in old_pub:
            if number not in new_versions:
                raise ValueError(
                    f"answers[{ref}].versions[{number}] is published and cannot be deleted."
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class AnswerLibrary:
    def __init__(self, config: dict):
        if not config:
            config = {
                "current_time": _OPEN,
                "answer_seq": 121,
                "products": {p["product_code"]: p for p in PRODUCT_SEED},
                "symptom_tags": {t["code"]: t for t in SYMPTOM_SEED},
                "applicability_scope_types": list(SCOPE_TYPES),
                "answers": {k: v.model_dump() for k, v in _ANSWERS_SEED.items()},
            }
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------- #

    def _now(self) -> str:
        return self.config.current_time

    def _product(self, code: str) -> Optional[Product]:
        return self.config.products.get(code)

    def _version(self, answer: Answer, number: int) -> Optional[AnswerVersion]:
        for v in answer.versions:
            if v.version_number == number:
                return v
        return None

    def _latest(self, answer: Answer) -> AnswerVersion:
        return answer.versions[-1]

    def _open_version(self, answer: Answer) -> Optional[AnswerVersion]:
        for v in answer.versions:
            if v.published_at is None:
                return v
        return None

    def _latest_published(self, answer: Answer) -> Optional[AnswerVersion]:
        published = [v for v in answer.versions if v.published_at]
        if not published:
            return None
        return published[-1]

    def _serialize_version(self, v: AnswerVersion) -> dict:
        return v.model_dump()

    def _serialize_answer(self, a: Answer) -> dict:
        return {
            "answer_ref": a.answer_ref,
            "status": a.status,
            "current_published_version": a.current_published_version,
            "latest_version_number": a.latest_version_number,
            "author_id": a.author_id,
            "created_at": a.created_at,
            "updated_at": a.updated_at,
            "versions": [
                {
                    "version_number": v.version_number,
                    "approval_state": v.approval_state,
                    "change_note": v.change_note,
                    "published_at": v.published_at,
                    "superseded_at": v.superseded_at,
                    "superseded_by_version": v.superseded_by_version,
                    "retired_at": v.retired_at,
                    "withdrawn_at": v.withdrawn_at,
                    "reinstated_at": v.reinstated_at,
                }
                for v in sorted(a.versions, key=lambda x: -x.version_number)
            ],
        }

    def _validate_content(
        self,
        title: Optional[str],
        product_code: Optional[str],
        symptom_tag_codes: Optional[List[str]],
        body: Optional[str],
        applicability: Optional[dict],
    ) -> Optional[dict]:
        """Validate supplied content fields; return an error envelope or None."""
        if title is not None:
            if not isinstance(title, str) or not title.strip():
                return _err("invalid_title", "title must be a non-empty string.", "title")
        if product_code is not None:
            if not isinstance(product_code, str) or product_code not in self.config.products:
                return _err(
                    "unknown_product_code",
                    f"product_code {product_code!r} is not in the product catalog; "
                    f"use get_reference_data to list catalog codes.",
                    "product_code",
                )
        if symptom_tag_codes is not None:
            if not isinstance(symptom_tag_codes, list) or not symptom_tag_codes:
                return _err(
                    "invalid_symptom_tag_codes",
                    "symptom_tag_codes must be a non-empty list of catalog codes.",
                    "symptom_tag_codes",
                )
            for code in symptom_tag_codes:
                if not isinstance(code, str) or code not in self.config.symptom_tags:
                    return _err(
                        "unknown_symptom_tag_code",
                        f"symptom code {code!r} is not in the closed symptom catalog; "
                        f"use get_reference_data to list valid codes.",
                        "symptom_tag_codes",
                    )
        if body is not None:
            if not isinstance(body, str) or not body.strip():
                return _err("invalid_body", "body must be a non-empty string.", "body")
        if applicability is not None:
            if not isinstance(applicability, dict):
                return _err(
                    "invalid_applicability",
                    "applicability must be an object with models, serial_prefixes, "
                    "batch_lots, exclusions and note.",
                    "applicability",
                )
            for key in ("models", "serial_prefixes", "batch_lots"):
                value = applicability.get(key, [])
                if not isinstance(value, list) or any(
                    not isinstance(x, str) for x in value
                ):
                    return _err(
                        "invalid_applicability",
                        f"applicability.{key} must be an array of strings.",
                        f"applicability.{key}",
                    )
            for key in ("exclusions", "note"):
                value = applicability.get(key, "")
                if not isinstance(value, str):
                    return _err(
                        "invalid_applicability",
                        f"applicability.{key} must be a string.",
                        f"applicability.{key}",
                    )
        return None

    def _applicability_complete(self, v: AnswerVersion) -> bool:
        a = v.applicability
        return bool(a.models or a.serial_prefixes or a.batch_lots or a.exclusions.strip()
                    or a.note.strip())

    def _standing(self, answer: Answer, version: AnswerVersion) -> str:
        """Derive one version's citation standing from its stamps and the live pointer."""
        if (
            version.published_at is not None
            and answer.current_published_version == version.version_number
        ):
            return "published_current"
        if version.withdrawn_at and not version.reinstated_at:
            return "withdrawn"
        if version.retired_at and not version.reinstated_at:
            return "retired"
        if version.superseded_at:
            return "published_superseded"
        return "draft_not_citable"

    def _next_answer_ref(self, candidate: dict) -> str:
        taken = set(candidate.get("answers", {}).keys())
        counter = int(candidate.get("answer_seq", 0) or 0)
        while True:
            counter += 1
            ref = f"KB-{counter:04d}"
            if ref not in taken:
                candidate["answer_seq"] = counter
                return ref

    def _candidate(self) -> dict:
        return self.config.model_dump()

    def _install(self, candidate: dict) -> None:
        self.config = MainModel(**candidate)

    def _lookup(self, answer_ref, version_number):
        if not isinstance(answer_ref, str):
            return None, None, _err(
                "unknown_answer_ref",
                "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return None, None, _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return None, None, _err(
                "unknown_version_number",
                f"version_number {version_number!r} is not an integer version of "
                f"{answer_ref}; valid versions are 1..{answer.latest_version_number}.",
                "version_number",
            )
        version = self._version(answer, version_number)
        if version is None:
            return None, None, _err(
                "unknown_version_number",
                f"version_number {version_number} does not exist on {answer_ref}; "
                f"valid versions are 1..{answer.latest_version_number}.",
                "version_number",
            )
        return answer, version, None


    # -- read tools ------------------------------------------------------- #

    @tool
    def get_reference_data(self) -> dict:
        """Return the product catalog, symptom vocabulary and applicability scope types.

        Use it before drafting an answer to pick a valid `product_code` and symptom
        codes, and after a search to interpret a result's product and tags.

        Returns:
            dict: `products` (product_code, name, category, status), `symptom_tags`
            (code, label, description) and `applicability_scope_types`.
        """
        products = [
            {
                "product_code": p.product_code,
                "name": p.name,
                "category": p.category,
                "status": p.status,
            }
            for p in sorted(self.config.products.values(), key=lambda x: x.product_code)
        ]
        tags = [
            {"code": t.code, "label": t.label, "description": t.description}
            for t in sorted(self.config.symptom_tags.values(), key=lambda x: x.code)
        ]
        return {
            "products": products,
            "symptom_tags": tags,
            "applicability_scope_types": list(self.config.applicability_scope_types),
        }

    @tool
    def search_published_answers(
        self,
        query: str,
        product_code: Optional[str] = None,
        symptom_tag_codes: Optional[List[str]] = None,
        updated_after: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Search currently published, citable answers by free text, product and symptom.

        Case-insensitive; every whitespace-separated query term must appear in the
        published version's title, body, applicability note or product name. Only the
        single current published version of each answer can appear — drafts, in-review,
        returned, superseded, retired and withdrawn versions never do.

        Args:
            query: Free-text terms; all terms must match.
            product_code: Optional catalog code, e.g. TF-12, to narrow results.
            symptom_tag_codes: Optional symptom codes; a version carrying any one matches.
            updated_after: Optional ISO 8601 date-time; keeps versions published at or
                after that instant.
            page: 1-based page number, default 1.
            per_page: Results per page, 1-100, default 20.

        Returns:
            dict: `count`, `page`, `page_count`, `per_page`, `next_page`,
            `previous_page` and `results` rows carrying `answer_ref`, `version_number`,
            `title`, `snippet`, `html_url`, `product_code` and `published_at`.
        """
        if not isinstance(query, str):
            return _err("invalid_query", "query must be a string.", "query")
        if product_code is not None and product_code not in self.config.products:
            return _err(
                "unknown_product_code",
                f"product_code {product_code!r} is not in the product catalog; "
                f"use get_reference_data to list catalog codes.",
                "product_code",
            )
        if symptom_tag_codes is not None:
            if not isinstance(symptom_tag_codes, list) or any(
                not isinstance(c, str) for c in symptom_tag_codes
            ):
                return _err(
                    "invalid_symptom_tag_codes",
                    "symptom_tag_codes must be an array of catalog symptom codes.",
                    "symptom_tag_codes",
                )
            for code in symptom_tag_codes:
                if code not in self.config.symptom_tags:
                    return _err(
                        "unknown_symptom_tag_code",
                        f"symptom code {code!r} is not in the closed symptom catalog; "
                        f"use get_reference_data to list valid codes.",
                        "symptom_tag_codes",
                    )
        threshold = None
        if updated_after is not None:
            threshold = _parse_instant(updated_after)
            if threshold is None:
                return _err(
                    "invalid_updated_after",
                    "updated_after must be an ISO 8601 date-time with a timezone, "
                    "e.g. 2026-07-01T00:00:00Z.",
                    "updated_after",
                )
        page_no, per_page_no, page_err = _page_args(page, per_page)
        if page_err is not None:
            return page_err

        terms = [t.lower() for t in query.split()]
        rows = []
        for answer in self.config.answers.values():
            number = answer.current_published_version
            if number is None:
                continue
            version = self._version(answer, number)
            if version is None or version.published_at is None:
                continue
            if self._standing(answer, version) != "published_current":
                continue
            if product_code is not None and version.product_code != product_code:
                continue
            if symptom_tag_codes and not (
                set(version.symptom_tag_codes) & set(symptom_tag_codes)
            ):
                continue
            if threshold is not None:
                published = _parse_instant(version.published_at)
                if published is None or published < threshold:
                    continue
            product = self.config.products.get(version.product_code)
            product_name = product.name if product else ""
            haystack = " ".join(
                [
                    version.title,
                    version.body,
                    version.applicability.note,
                    product_name,
                ]
            ).lower()
            if any(term not in haystack for term in terms):
                continue
            rows.append((version, product_name))

        rows.sort(key=lambda item: (item[0].published_at or "", item[0].answer_ref),
                  reverse=True)
        total = len(rows)
        page_count = max(1, (total + per_page_no - 1) // per_page_no)
        start = (page_no - 1) * per_page_no
        window = rows[start:start + per_page_no]
        results = []
        for version, _name in window:
            results.append(
                {
                    "answer_ref": version.answer_ref,
                    "version_number": version.version_number,
                    "result_type": "article",
                    "locale": LOCALE,
                    "title": version.title,
                    "snippet": _snippet(version.body, terms),
                    "html_url": HTML_BASE + version.answer_ref
                    + "?version=" + str(version.version_number),
                    "product_code": version.product_code,
                    "label_names": list(version.symptom_tag_codes),
                    "published_at": version.published_at,
                }
            )
        return {
            "count": total,
            "page": page_no,
            "page_count": page_count,
            "per_page": per_page_no,
            "next_page": page_no + 1 if page_no < page_count else None,
            "previous_page": page_no - 1 if page_no > 1 else None,
            "results": results,
        }

    @tool
    def list_answers(
        self,
        status: Optional[
            Literal["draft", "in_review", "approved", "published", "retired", "withdrawn"]
        ] = None,
        product_code: Optional[str] = None,
        symptom_tag_codes: Optional[List[str]] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List the whole library for the editor, newest-updated first, including unpublished work.

        Drafts, in-review, returned, retired and withdrawn answers that published search
        hides are included. Status, product and symptom filters apply to the answer's
        latest version and combine.

        Args:
            status: Optional live answer status filter.
            product_code: Optional catalog code of the answer's latest version.
            symptom_tag_codes: Optional symptom codes; the latest version must carry any one.
            page: 1-based page number, default 1.
            per_page: Answers per page, 1-100, default 20.

        Returns:
            dict: `count`, `page`, `page_count`, `per_page`, `next_page`,
            `previous_page` and `answers` rows with `answer_ref`, `status`, `title`,
            `product_code`, `current_published_version` and `latest_approval_state`.
        """
        if status is not None and status not in ANSWER_STATUSES:
            return _err(
                "unknown_status",
                f"status {status!r} is not a live answer status; "
                f"accepted values are {list(ANSWER_STATUSES)}.",
                "status",
            )
        if product_code is not None and product_code not in self.config.products:
            return _err(
                "unknown_product_code",
                f"product_code {product_code!r} is not in the product catalog; "
                f"use get_reference_data to list catalog codes.",
                "product_code",
            )
        if symptom_tag_codes is not None:
            if not isinstance(symptom_tag_codes, list) or any(
                not isinstance(c, str) for c in symptom_tag_codes
            ):
                return _err(
                    "invalid_symptom_tag_codes",
                    "symptom_tag_codes must be an array of catalog symptom codes.",
                    "symptom_tag_codes",
                )
            for code in symptom_tag_codes:
                if code not in self.config.symptom_tags:
                    return _err(
                        "unknown_symptom_tag_code",
                        f"symptom code {code!r} is not in the closed symptom catalog; "
                        f"use get_reference_data to list valid codes.",
                        "symptom_tag_codes",
                    )
        page_no, per_page_no, page_err = _page_args(page, per_page)
        if page_err is not None:
            return page_err

        rows = []
        for answer in self.config.answers.values():
            latest = self._latest(answer)
            if status is not None and answer.status != status:
                continue
            if product_code is not None and latest.product_code != product_code:
                continue
            if symptom_tag_codes and not (
                set(latest.symptom_tag_codes) & set(symptom_tag_codes)
            ):
                continue
            rows.append((answer, latest))

        rows.sort(key=lambda item: item[0].answer_ref)
        rows.sort(key=lambda item: item[0].updated_at, reverse=True)
        total = len(rows)
        page_count = max(1, (total + per_page_no - 1) // per_page_no)
        start = (page_no - 1) * per_page_no
        window = rows[start:start + per_page_no]
        answers = []
        for answer, latest in window:
            answers.append(
                {
                    "answer_ref": answer.answer_ref,
                    "status": answer.status,
                    "title": latest.title,
                    "product_code": latest.product_code,
                    "symptom_tag_codes": list(latest.symptom_tag_codes),
                    "current_published_version": answer.current_published_version,
                    "latest_version_number": answer.latest_version_number,
                    "latest_approval_state": latest.approval_state,
                    "author_id": answer.author_id,
                    "created_at": answer.created_at,
                    "updated_at": answer.updated_at,
                }
            )
        return {
            "count": total,
            "page": page_no,
            "page_count": page_count,
            "per_page": per_page_no,
            "next_page": page_no + 1 if page_no < page_count else None,
            "previous_page": page_no - 1 if page_no > 1 else None,
            "answers": answers,
        }

    @tool
    def get_answer(self, answer_ref: str) -> dict:
        """Read an answer header and a compact newest-first map of its version chain.

        Args:
            answer_ref: Stable reference such as KB-0117, as returned by list_answers,
                search_published_answers or create_answer_draft.

        Returns:
            dict: `answer_ref`, `status`, `current_published_version`,
            `latest_version_number`, `author_id`, `created_at`, `updated_at` and
            `versions` summaries with `version_number`, `approval_state`, `change_note`
            and the publication, supersession, retirement and withdrawal stamps.
        """
        answer = self.config.answers.get(answer_ref) if isinstance(answer_ref, str) else None
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers or search_published_answers to find a reference.",
                "answer_ref",
            )
        return self._serialize_answer(answer)

    @tool
    def get_answer_version(self, answer_ref: str, version_number: int) -> dict:
        """Read the exact frozen content of one answer version, including superseded or retired ones.

        Args:
            answer_ref: Stable reference such as KB-0117.
            version_number: 1-based version number from get_answer, list_answer_versions,
                search_published_answers or verify_answer_version.

        Returns:
            dict: The full snapshot — `title`, `body`, `product_code`,
            `symptom_tag_codes`, `applicability`, `approval_state` and every approval,
            publication, supersession, retirement, withdrawal and reinstatement stamp
            plus `author_id`, `created_at` and `updated_at`.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref", "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _err(
                "unknown_version_number",
                f"version_number {version_number!r} is not an integer version of {answer_ref}; "
                f"latest is {answer.latest_version_number}.",
                "version_number",
            )
        version = self._version(answer, version_number)
        if version is None:
            return _err(
                "unknown_version_number",
                f"version_number {version_number} does not exist on {answer_ref}; "
                f"valid versions are 1..{answer.latest_version_number}.",
                "version_number",
            )
        return self._serialize_version(version)

    @tool
    def list_answer_versions(self, answer_ref: str) -> dict:
        """Read the complete version chain of one answer, newest first, with all stamps.

        Bodies are not repeated here; use get_answer_version for the frozen content.

        Args:
            answer_ref: Stable reference such as KB-0117.

        Returns:
            dict: `answer_ref`, `count` and `versions` rows carrying `version_number`,
            `approval_state`, `change_note`, approval and lifecycle stamps and
            `citable_now`, true only for the single current published version.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref", "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        current = answer.current_published_version
        rows = []
        for version in sorted(answer.versions, key=lambda v: -v.version_number):
            rows.append(
                {
                    "version_number": version.version_number,
                    "approval_state": version.approval_state,
                    "change_note": version.change_note,
                    "approved_by": version.approved_by,
                    "approved_at": version.approved_at,
                    "review_note": version.review_note,
                    "return_reason": version.return_reason,
                    "published_at": version.published_at,
                    "superseded_at": version.superseded_at,
                    "superseded_by_version": version.superseded_by_version,
                    "retired_at": version.retired_at,
                    "retirement_reason": version.retirement_reason,
                    "withdrawn_at": version.withdrawn_at,
                    "withdrawal_reason": version.withdrawal_reason,
                    "reinstated_at": version.reinstated_at,
                    "reinstatement_reason": version.reinstatement_reason,
                    "created_at": version.created_at,
                    "updated_at": version.updated_at,
                    "citable_now": self._standing(answer, version) == "published_current",
                }
            )
        return {"answer_ref": answer.answer_ref, "count": len(rows), "versions": rows}

    @tool
    def verify_answer_version(
        self,
        answer_ref: str,
        version_number: int,
        product_code: str,
        serial_or_batch: Optional[str] = None,
    ) -> dict:
        """Check whether one answer version is citable now for a customer's product, serial or batch.

        Never refuses on library state: an unknown reference or version returns
        `standing` not_found, and a non-citable version returns `citable` false with a
        reason and the actual current and latest version numbers so a ticket can re-cite.

        Args:
            answer_ref: Answer reference the ticket intends to cite, e.g. KB-0117.
            version_number: Version number the ticket intends to cite.
            product_code: The customer's catalog product code, e.g. TF-12.
            serial_or_batch: Optional serial number or batch lot, e.g. TF12-2025-0417 or
                LOT-24H; tested against the version's serial_prefixes and batch_lots.

        Returns:
            dict: `citable`, `standing` (published_current, published_superseded,
            retired, withdrawn, draft_not_citable or not_found), `superseded_by_version`,
            `applicable`, `applicability_reason`, `current_published_version`,
            `latest_version_number` and `evaluated_at`.
        """
        now = self._now()
        if not isinstance(product_code, str):
            product_code = "" if product_code is None else str(product_code)
        if serial_or_batch is not None and not isinstance(serial_or_batch, str):
            serial_or_batch = str(serial_or_batch)
        answer = self.config.answers.get(answer_ref) if isinstance(answer_ref, str) else None
        if answer is None:
            return {
                "answer_ref": answer_ref,
                "version_number": version_number,
                "citable": False,
                "standing": "not_found",
                "superseded_by_version": None,
                "applicable": False,
                "applicability_reason": f"No answer {answer_ref!r} exists in the library.",
                "current_published_version": None,
                "latest_version_number": None,
                "evaluated_at": now,
            }
        version = None
        if isinstance(version_number, int) and not isinstance(version_number, bool):
            version = self._version(answer, version_number)
        if version is None:
            return {
                "answer_ref": answer.answer_ref,
                "version_number": version_number,
                "citable": False,
                "standing": "not_found",
                "superseded_by_version": None,
                "applicable": False,
                "applicability_reason": (
                    f"Version {version_number!r} does not exist on {answer.answer_ref}; "
                    f"valid versions are 1..{answer.latest_version_number}."
                ),
                "current_published_version": answer.current_published_version,
                "latest_version_number": answer.latest_version_number,
                "evaluated_at": now,
            }

        current = answer.current_published_version
        standing = self._standing(answer, version)

        applicable = True
        reasons = []
        if product_code != version.product_code:
            applicable = False
            reasons.append(
                f"Product {product_code or '(none supplied)'} does not match the version's "
                f"product {version.product_code}."
            )
        else:
            reasons.append(f"Product {product_code} matches.")
        a = version.applicability
        if a.serial_prefixes or a.batch_lots:
            supplied = serial_or_batch or ""
            matched = False
            matched_text = ""
            if supplied:
                for prefix in a.serial_prefixes:
                    if prefix and supplied.startswith(prefix):
                        matched = True
                        matched_text = f"serial {supplied} matches prefix {prefix}"
                        break
                if not matched:
                    for lot in a.batch_lots:
                        if lot and supplied == lot:
                            matched = True
                            matched_text = f"batch {supplied} matches lot {lot}"
                            break
            if matched:
                reasons.append(matched_text + ".")
            else:
                applicable = False
                scope = []
                if a.serial_prefixes:
                    scope.append("serial prefixes " + ", ".join(a.serial_prefixes))
                if a.batch_lots:
                    scope.append("batch lots " + ", ".join(a.batch_lots))
                reasons.append(
                    f"Serial or batch {supplied or '(none supplied)'} matches none of the "
                    f"declared {' and '.join(scope)}."
                )
        else:
            reasons.append("The version declares no serial-prefix or batch-lot scope.")
        if a.exclusions.strip():
            reasons.append(f"Exclusions: {a.exclusions.strip()}.")

        citable = standing == "published_current" and applicable
        return {
            "answer_ref": answer.answer_ref,
            "version_number": version.version_number,
            "citable": citable,
            "standing": standing,
            "superseded_by_version": version.superseded_by_version,
            "applicable": applicable,
            "applicability_reason": " ".join(reasons),
            "current_published_version": current,
            "latest_version_number": answer.latest_version_number,
            "evaluated_at": now,
        }

    # -- curation writes -------------------------------------------------- #

    @tool
    def create_answer_draft(
        self,
        title: str,
        product_code: str,
        symptom_tag_codes: List[str],
        body: str,
        applicability: Optional[Dict[str, Union[str, List[str]]]] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Start a new knowledge answer as version 1 in draft, invisible to agent search.

        Validates the title, catalog product, closed symptom codes, body and the shape of
        the applicability object; nothing is created on refusal.

        Args:
            title: Answer title shown to agents, e.g. 'Gasket kit leaks at the flange'.
            product_code: One catalog product code from get_reference_data, e.g. TF-12.
            symptom_tag_codes: One or more symptom codes from the closed catalog.
            body: HTML or markdown-safe explanation and steps.
            applicability: Optional object with `models` (array of strings),
                `serial_prefixes` (array of strings), `batch_lots` (array of strings),
                `exclusions` (string) and `note` (string); all keys optional at draft time
                but at least one must be non-empty before review.
            change_note: Optional reason this answer exists.

        Returns:
            dict: The new `answer_ref`, `status`, `latest_version_number`, timestamps and
            the full `version` snapshot with its `approval_state` and null `published_at`.
        """
        if not isinstance(title, str) or not title.strip():
            return _err("invalid_title", "title must be a non-empty string.", "title")
        if not isinstance(product_code, str):
            return _err(
                "unknown_product_code",
                "product_code must be a catalog product code such as TF-12.",
                "product_code",
            )
        if not isinstance(body, str) or not body.strip():
            return _err("invalid_body", "body must be a non-empty string.", "body")
        if not isinstance(symptom_tag_codes, list) or not symptom_tag_codes:
            return _err(
                "invalid_symptom_tag_codes",
                "symptom_tag_codes must be a non-empty list of catalog symptom codes.",
                "symptom_tag_codes",
            )
        if change_note is not None and not isinstance(change_note, str):
            return _err(
                "invalid_change_note", "change_note must be a string.", "change_note"
            )
        shape = self._validate_content(
            title, product_code, symptom_tag_codes, body, applicability
        )
        if shape is not None:
            return shape

        now = self._now()
        candidate = self._candidate()
        ref = self._next_answer_ref(candidate)
        version = {
            "answer_ref": ref,
            "version_number": 1,
            "title": title,
            "body": body,
            "product_code": product_code,
            "symptom_tag_codes": list(symptom_tag_codes),
            "applicability": {
                "models": list(applicability.get("models", []) or [])
                if applicability else [],
                "serial_prefixes": list(applicability.get("serial_prefixes", []) or [])
                if applicability else [],
                "batch_lots": list(applicability.get("batch_lots", []) or [])
                if applicability else [],
                "exclusions": (applicability.get("exclusions", "") or "")
                if applicability else "",
                "note": (applicability.get("note", "") or "") if applicability else "",
            },
            "change_note": change_note,
            "approval_state": "draft",
            "approved_by": None,
            "approved_at": None,
            "review_note": None,
            "return_reason": None,
            "published_at": None,
            "superseded_at": None,
            "superseded_by_version": None,
            "retired_at": None,
            "retirement_reason": None,
            "withdrawn_at": None,
            "withdrawal_reason": None,
            "reinstated_at": None,
            "reinstatement_reason": None,
            "author_id": SIGNED_IN_EDITOR,
            "created_at": now,
            "updated_at": now,
        }
        candidate["answers"][ref] = {
            "answer_ref": ref,
            "status": "draft",
            "current_published_version": None,
            "latest_version_number": 1,
            "author_id": SIGNED_IN_EDITOR,
            "created_at": now,
            "updated_at": now,
            "versions": [version],
        }
        self._install(candidate)
        answer = self.config.answers[ref]
        stored = self._version(answer, 1)
        return {
            "answer_ref": answer.answer_ref,
            "status": answer.status,
            "current_published_version": answer.current_published_version,
            "latest_version_number": answer.latest_version_number,
            "author_id": answer.author_id,
            "created_at": answer.created_at,
            "updated_at": answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def update_answer_draft(
        self,
        answer_ref: str,
        version_number: int,
        title: Optional[str] = None,
        product_code: Optional[str] = None,
        symptom_tag_codes: Optional[List[str]] = None,
        body: Optional[str] = None,
        applicability: Optional[Dict[str, Union[str, List[str]]]] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Correct a draft or returned version; omitted fields keep their current values.

        A returned version moves back to draft and keeps its return_reason for audit.
        In-review, approved and published versions are immutable.

        Args:
            answer_ref: Answer reference such as KB-0124.
            version_number: Version to edit; must currently be draft or returned.
            title: Replacement title; omit to keep the current one.
            product_code: Replacement catalog product code; omit to keep the current one.
            symptom_tag_codes: Replacement symptom code list; omit to keep the current tags.
            body: Replacement body text; omit to keep the current body.
            applicability: Replacement applicability object; replaces the whole object.
            change_note: Why this version exists or changed; required before publishing
                version 2 or later.

        Returns:
            dict: `answer_ref`, `status`, `latest_version_number`, `updated_at` and the
            edited `version` snapshot with its `approval_state`.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if version.approval_state not in ("draft", "returned"):
            return _err(
                "version_not_editable",
                f"{answer_ref} version {version_number} has approval_state "
                f"{version.approval_state!r} and cannot be edited; only draft or returned "
                f"versions are editable. Use start_answer_revision or "
                f"withdraw_published_version instead.",
                "version_number",
            )
        shape = self._validate_content(
            title, product_code, symptom_tag_codes, body, applicability
        )
        if shape is not None:
            return shape
        if change_note is not None and not isinstance(change_note, str):
            return _err(
                "invalid_change_note", "change_note must be a string.", "change_note"
            )

        now = self._now()
        candidate = self._candidate()
        row = None
        for entry in candidate["answers"][answer_ref]["versions"]:
            if entry["version_number"] == version_number:
                row = entry
                break
        if title is not None:
            row["title"] = title
        if product_code is not None:
            row["product_code"] = product_code
        if symptom_tag_codes is not None:
            row["symptom_tag_codes"] = list(symptom_tag_codes)
        if body is not None:
            row["body"] = body
        if applicability is not None:
            row["applicability"] = {
                "models": list(applicability.get("models", []) or []),
                "serial_prefixes": list(applicability.get("serial_prefixes", []) or []),
                "batch_lots": list(applicability.get("batch_lots", []) or []),
                "exclusions": applicability.get("exclusions", "") or "",
                "note": applicability.get("note", "") or "",
            }
        if change_note is not None:
            row["change_note"] = change_note
        if row["approval_state"] == "returned":
            row["approval_state"] = "draft"
        row["updated_at"] = now
        candidate["answers"][answer_ref]["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def discard_answer_draft(
        self, answer_ref: str, version_number: Optional[int] = None
    ) -> dict:
        """Remove unapproved content: a never-published answer, or the open revision of a live one.

        A never-published answer is deleted whole. A published, retired or withdrawn answer
        keeps every published version and its stamps; only the single open unpublished
        version is dropped and the live status is restored.

        Args:
            answer_ref: Answer reference whose draft or open revision is being discarded.
            version_number: Optional version to discard; defaults to the answer's single
                open unpublished version. A published version cannot be discarded.

        Returns:
            dict: `answer_ref`, `discarded`, `discarded_versions`, `answer_deleted`,
            the remaining `status` and `current_published_version`, and `discarded_at`.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref",
                "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if version_number is not None and (
            isinstance(version_number, bool) or not isinstance(version_number, int)
        ):
            return _err(
                "unknown_version_number",
                "version_number must be an integer version number.",
                "version_number",
            )
        open_version = self._open_version(answer)
        if open_version is None:
            return _err(
                "no_open_version",
                f"{answer_ref} has no open unpublished version to discard; "
                f"published versions are retired or withdrawn instead.",
                "version_number",
            )
        if version_number is not None and version_number != open_version.version_number:
            target = self._version(answer, version_number)
            if target is None:
                return _err(
                    "unknown_version_number",
                    f"version_number {version_number} does not exist on {answer_ref}; "
                    f"valid versions are 1..{answer.latest_version_number}.",
                    "version_number",
                )
            if target.published_at is not None:
                return _err(
                    "version_not_discardable",
                    f"{answer_ref} version {version_number} is published and cannot be "
                    f"discarded; use withdraw_published_version or retire_answer.",
                    "version_number",
                )
            return _err(
                "version_not_discardable",
                f"{answer_ref} version {version_number} is not the open version; the open "
                f"version is {open_version.version_number}.",
                "version_number",
            )

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        row["versions"] = [
            v for v in row["versions"] if v["version_number"] != open_version.version_number
        ]
        published = [v for v in answer.versions if v.published_at]
        answer_deleted = not published
        if answer_deleted:
            del candidate["answers"][answer_ref]
        else:
            row["latest_version_number"] = max(
                v["version_number"] for v in row["versions"]
            )
            if answer.current_published_version is not None:
                row["status"] = "published"
            else:
                last = published[-1]
                if last.retired_at:
                    row["status"] = "retired"
                elif last.withdrawn_at:
                    row["status"] = "withdrawn"
                else:
                    row["status"] = "published"
            row["updated_at"] = now
        self._install(candidate)
        remaining = self.config.answers.get(answer_ref)
        return {
            "answer_ref": answer_ref,
            "discarded": True,
            "discarded_versions": [open_version.version_number],
            "answer_deleted": answer_deleted,
            "status": remaining.status if remaining else None,
            "current_published_version": (
                remaining.current_published_version if remaining else None
            ),
            "discarded_at": now,
        }

    @tool
    def submit_answer_for_review(self, answer_ref: str, version_number: int) -> dict:
        """Move a complete draft into editorial review so it can be approved and published.

        Requires a catalog product, at least one symptom code, a non-empty body, a
        non-empty applicability and, for version 2 or later, a non-empty change_note. A
        returned version must first be corrected with update_answer_draft.

        Args:
            answer_ref: Answer reference such as KB-0124.
            version_number: Version to submit; must currently be draft.

        Returns:
            dict: `answer_ref`, `status`, `current_published_version`,
            `latest_version_number`, `updated_at` and the `version` snapshot now
            `in_review`.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if version.approval_state != "draft":
            return _err(
                "version_not_draft",
                f"{answer_ref} version {version_number} has approval_state "
                f"{version.approval_state!r}; only a draft can be submitted for review."
                + (
                    " Correct it with update_answer_draft first."
                    if version.approval_state == "returned" else ""
                ),
                "version_number",
            )
        if version.product_code not in self.config.products:
            return _err(
                "unknown_product_code",
                f"product_code {version.product_code!r} is not in the product catalog.",
                "product_code",
            )
        if not version.symptom_tag_codes:
            return _err(
                "incomplete_symptom_tag_codes",
                "At least one catalog symptom code is required before review.",
                "symptom_tag_codes",
            )
        for code in version.symptom_tag_codes:
            if code not in self.config.symptom_tags:
                return _err(
                    "unknown_symptom_tag_code",
                    f"symptom code {code!r} is not in the closed symptom catalog.",
                    "symptom_tag_codes",
                )
        if not version.body.strip():
            return _err(
                "incomplete_body", "A non-empty body is required before review.", "body"
            )
        if not self._applicability_complete(version):
            return _err(
                "incomplete_applicability",
                "applicability must be non-empty before review: supply at least one of "
                "models, serial_prefixes, batch_lots, exclusions or note.",
                "applicability",
            )
        if version.version_number >= 2 and not (version.change_note or "").strip():
            return _err(
                "missing_change_note",
                f"version {version.version_number} requires a non-empty change_note before "
                f"review.",
                "change_note",
            )

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == version_number:
                entry["approval_state"] = "in_review"
                entry["updated_at"] = now
                break
        ever_published = any(v.published_at for v in answer.versions)
        if not ever_published:
            row["status"] = "in_review"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def approve_answer_version(
        self,
        answer_ref: str,
        version_number: int,
        review_note: Optional[str] = None,
    ) -> dict:
        """Record editorial approval for one in-review version; approval does not publish it.

        Approval is version-specific and is never inherited by another version, and an
        approved version is not yet citable by agents.

        Args:
            answer_ref: Answer reference such as KB-0124.
            version_number: Version to approve; must currently be in_review.
            review_note: Optional editorial note recorded with the approval, e.g.
                'Torque figure verified against vendor bulletin.'

        Returns:
            dict: `answer_ref`, `status`, `current_published_version`,
            `latest_version_number`, `updated_at` and the `version` snapshot now
            `approved` with `approved_by`, `approved_at` and `review_note`.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if review_note is not None and not isinstance(review_note, str):
            return _err(
                "invalid_review_note", "review_note must be a string.", "review_note"
            )
        if version.approval_state != "in_review":
            return _err(
                "version_not_in_review",
                f"{answer_ref} version {version_number} has approval_state "
                f"{version.approval_state!r}; only an in_review version can be approved.",
                "version_number",
            )
        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == version_number:
                entry["approval_state"] = "approved"
                entry["approved_by"] = SIGNED_IN_EDITOR
                entry["approved_at"] = now
                entry["review_note"] = review_note
                entry["updated_at"] = now
                break
        if not any(v.published_at for v in answer.versions):
            row["status"] = "approved"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def return_answer_for_rework(
        self, answer_ref: str, version_number: int, return_reason: str
    ) -> dict:
        """Send an in-review version back to the editor with a written reason.

        The version becomes editable again through update_answer_draft, which moves it
        back to draft while retaining the return_reason for audit.

        Args:
            answer_ref: Answer reference such as KB-0124.
            version_number: Version to return; must currently be in_review.
            return_reason: Why the version cannot be approved, e.g. 'Serial scope missing
                for 2024 lots.'

        Returns:
            dict: `answer_ref`, `status`, `current_published_version`,
            `latest_version_number`, `updated_at` and the `version` snapshot now
            `returned` with `return_reason`.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if not isinstance(return_reason, str) or not return_reason.strip():
            return _err(
                "invalid_return_reason",
                "return_reason must be a non-empty string.",
                "return_reason",
            )
        if version.approval_state != "in_review":
            return _err(
                "version_not_in_review",
                f"{answer_ref} version {version_number} has approval_state "
                f"{version.approval_state!r}; only an in_review version can be returned.",
                "version_number",
            )
        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == version_number:
                entry["approval_state"] = "returned"
                entry["return_reason"] = return_reason
                entry["updated_at"] = now
                break
        if not any(v.published_at for v in answer.versions):
            row["status"] = "draft"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def publish_answer_version(self, answer_ref: str, version_number: int) -> dict:
        """Release an approved version as the single current published, citable version.

        Atomically stamps `published_at`, makes the version current and supersedes the
        previously published version with `superseded_at` and `superseded_by_version`.
        Published content is immutable from then on; corrections need a new revision.

        Args:
            answer_ref: Answer reference such as KB-0117.
            version_number: Version to publish; must currently be approved and must not
                have been published before.

        Returns:
            dict: `answer_ref`, `status`, `current_published_version`,
            `latest_version_number`, `updated_at`, the published `version` snapshot and
            `superseded_version` (version_number, superseded_at, superseded_by_version)
            or null when nothing was current.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if version.published_at is not None:
            return _err(
                "version_already_published",
                f"{answer_ref} version {version_number} was published at "
                f"{version.published_at} and cannot be published again; start a revision "
                f"for a correction.",
                "version_number",
            )
        if version.approval_state != "approved":
            return _err(
                "version_not_approved",
                f"{answer_ref} version {version_number} has approval_state "
                f"{version.approval_state!r}; only an approved version can be published.",
                "version_number",
            )
        if version.version_number >= 2 and not (version.change_note or "").strip():
            return _err(
                "missing_change_note",
                f"version {version.version_number} requires a non-empty change_note before "
                f"publishing.",
                "change_note",
            )
        for other in answer.versions:
            if other.version_number > version.version_number and other.published_at:
                return _err(
                    "stale_version",
                    f"{answer_ref} version {version.version_number} cannot be published "
                    f"because version {other.version_number} was published later; publish "
                    f"a corrected revision instead.",
                    "version_number",
                )
        previous = None
        if answer.current_published_version is not None:
            previous = self._version(answer, answer.current_published_version)

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == version_number:
                entry["published_at"] = now
                entry["updated_at"] = now
            elif previous is not None and entry["version_number"] == previous.version_number:
                terminal_and_dead = (
                    (entry["retired_at"] or entry["withdrawn_at"])
                    and not entry["reinstated_at"]
                )
                if not terminal_and_dead:
                    entry["superseded_at"] = now
                    entry["superseded_by_version"] = version_number
                    entry["updated_at"] = now
        row["current_published_version"] = version_number
        row["status"] = "published"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        superseded = None
        if previous is not None:
            updated_previous = self._version(stored_answer, previous.version_number)
            if updated_previous.superseded_by_version is not None:
                superseded = {
                    "version_number": updated_previous.version_number,
                    "superseded_at": updated_previous.superseded_at,
                    "superseded_by_version": updated_previous.superseded_by_version,
                }
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
            "superseded_version": superseded,
        }

    @tool
    def start_answer_revision(self, answer_ref: str, change_note: str) -> dict:
        """Open the next version as a draft copied from the live content, leaving it citable.

        The source version's content, stamps and citable standing are untouched, so agents
        keep citing it until the revision is published.

        Args:
            answer_ref: Answer reference such as KB-0117.
            change_note: Why the new version is needed, e.g. 'Corrected torque figure to
                45 ft-lb.'

        Returns:
            dict: `answer_ref`, unchanged `status` and `current_published_version`, the new
            `latest_version_number`, `updated_at` and the new `version` snapshot in
            `draft`.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref",
                "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if not isinstance(change_note, str) or not change_note.strip():
            return _err(
                "invalid_change_note",
                "change_note must be a non-empty string for a new version.",
                "change_note",
            )
        if self._latest_published(answer) is None:
            return _err(
                "no_published_version",
                f"{answer_ref} has never been published; edit its draft with "
                f"update_answer_draft instead.",
                "answer_ref",
            )
        open_version = self._open_version(answer)
        if open_version is not None:
            return _err(
                "open_version_exists",
                f"{answer_ref} already has open version {open_version.version_number} in "
                f"approval_state {open_version.approval_state!r}; finish or discard it "
                f"before starting a revision.",
                "answer_ref",
            )
        source = None
        if answer.current_published_version is not None:
            source = self._version(answer, answer.current_published_version)
        if source is None:
            source = self._latest_published(answer)

        now = self._now()
        number = answer.latest_version_number + 1
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        new_version = {
            "answer_ref": answer_ref,
            "version_number": number,
            "title": source.title,
            "body": source.body,
            "product_code": source.product_code,
            "symptom_tag_codes": list(source.symptom_tag_codes),
            "applicability": source.applicability.model_dump(),
            "change_note": change_note,
            "approval_state": "draft",
            "approved_by": None,
            "approved_at": None,
            "review_note": None,
            "return_reason": None,
            "published_at": None,
            "superseded_at": None,
            "superseded_by_version": None,
            "retired_at": None,
            "retirement_reason": None,
            "withdrawn_at": None,
            "withdrawal_reason": None,
            "reinstated_at": None,
            "reinstatement_reason": None,
            "author_id": SIGNED_IN_EDITOR,
            "created_at": now,
            "updated_at": now,
        }
        row["versions"] = list(row["versions"]) + [new_version]
        row["latest_version_number"] = number
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def retire_answer(self, answer_ref: str, retirement_reason: str) -> dict:
        """Stop an answer being citable because its advice is no longer valid.

        Stamps `retired_at` and `retirement_reason` on the current published version,
        clears the current pointer and sets the answer status to retired; every version
        stays readable for audit and earlier superseded versions are not revived. An open
        unpublished revision is left untouched.

        Args:
            answer_ref: Answer reference such as KB-0098.
            retirement_reason: Why the answer is no longer valid advice, e.g. 'CB-3 splice
                kit discontinued; replaced by CB-4 guidance.'

        Returns:
            dict: `answer_ref`, `status` retired, null `current_published_version`,
            `latest_version_number`, `updated_at` and the retired `version` snapshot.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref",
                "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if not isinstance(retirement_reason, str) or not retirement_reason.strip():
            return _err(
                "invalid_retirement_reason",
                "retirement_reason must be a non-empty string.",
                "retirement_reason",
            )
        if answer.status != "published" or answer.current_published_version is None:
            return _err(
                "answer_not_published",
                f"{answer_ref} has status {answer.status!r} and no current published "
                f"version, so it cannot be retired.",
                "answer_ref",
            )
        current = self._version(answer, answer.current_published_version)
        if current is None or current.retired_at:
            return _err(
                "version_already_retired",
                f"{answer_ref} version {answer.current_published_version} was retired once "
                f"already; publish a corrected revision instead of retiring it again.",
                "answer_ref",
            )

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == current.version_number:
                entry["retired_at"] = now
                entry["retirement_reason"] = retirement_reason
                entry["updated_at"] = now
                break
        row["current_published_version"] = None
        row["status"] = "retired"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, current.version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def withdraw_published_version(
        self, answer_ref: str, version_number: int, withdrawal_reason: str
    ) -> dict:
        """Stop an incorrect published version being cited immediately; older versions stay dead.

        Earlier superseded versions are never restored; recovery is a corrected revision
        or an explicit reinstatement.

        Args:
            answer_ref: Answer reference such as KB-0117.
            version_number: The currently published version to withdraw, e.g. 3.
            withdrawal_reason: What is wrong with this version, e.g. 'Unsafe torque figure
                for TF12-2025- serials.'

        Returns:
            dict: `answer_ref`, `status` withdrawn, null `current_published_version`,
            `latest_version_number`, `updated_at` and the withdrawn `version` snapshot.
        """
        answer, version, error = self._lookup(answer_ref, version_number)
        if error is not None:
            return error
        if not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
            return _err(
                "invalid_withdrawal_reason",
                "withdrawal_reason must be a non-empty string.",
                "withdrawal_reason",
            )
        if answer.current_published_version is None:
            return _err(
                "no_current_published_version",
                f"{answer_ref} has no current published version to withdraw; its status is "
                f"{answer.status!r}.",
                "version_number",
            )
        if version.version_number != answer.current_published_version:
            return _err(
                "version_not_current",
                f"{answer_ref} version {version_number} is not the current published "
                f"version ({answer.current_published_version}); only the current one can "
                f"be withdrawn.",
                "version_number",
            )
        if version.withdrawn_at:
            return _err(
                "version_already_withdrawn",
                f"{answer_ref} version {version_number} was withdrawn once already.",
                "version_number",
            )

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == version_number:
                entry["withdrawn_at"] = now
                entry["withdrawal_reason"] = withdrawal_reason
                entry["updated_at"] = now
                break
        row["current_published_version"] = None
        row["status"] = "withdrawn"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }

    @tool
    def reinstate_answer(self, answer_ref: str, reinstatement_reason: str) -> dict:
        """Restore a wrongly retired or withdrawn answer to citable use, stamps retained.

        Permitted only while no version has been published after the version being
        restored; otherwise a corrected revision must be approved and published.

        Args:
            answer_ref: Answer reference of the retired or withdrawn answer, e.g. KB-0098.
            reinstatement_reason: Why the retirement or withdrawal was mistaken, e.g.
                'CB-3 remains in service for existing installations.'

        Returns:
            dict: `answer_ref`, `status` published, the restored
            `current_published_version`, `latest_version_number`, `updated_at` and the
            `version` snapshot carrying `reinstated_at` and `reinstatement_reason`.
        """
        if not isinstance(answer_ref, str):
            return _err(
                "unknown_answer_ref",
                "answer_ref must be a string such as KB-0117.",
                "answer_ref",
            )
        answer = self.config.answers.get(answer_ref)
        if answer is None:
            return _err(
                "unknown_answer_ref",
                f"answer_ref {answer_ref!r} is not in the library; "
                f"use list_answers to find a reference.",
                "answer_ref",
            )
        if not isinstance(reinstatement_reason, str) or not reinstatement_reason.strip():
            return _err(
                "invalid_reinstatement_reason",
                "reinstatement_reason must be a non-empty string.",
                "reinstatement_reason",
            )
        if answer.status not in ("retired", "withdrawn"):
            return _err(
                "answer_not_terminal",
                f"{answer_ref} has status {answer.status!r}; only a retired or withdrawn "
                f"answer can be reinstated.",
                "answer_ref",
            )
        restored = self._latest_published(answer)
        if restored is None:
            return _err(
                "no_published_version",
                f"{answer_ref} has no published version to reinstate; publish a corrected "
                f"revision instead.",
                "answer_ref",
            )
        for other in answer.versions:
            if other.published_at and other.version_number > restored.version_number:
                return _err(
                    "later_version_published",
                    f"{answer_ref} version {other.version_number} was published after "
                    f"version {restored.version_number}; publish a corrected revision "
                    f"instead of reinstating.",
                    "answer_ref",
                )
        if restored.reinstated_at:
            return _err(
                "version_already_reinstated",
                f"{answer_ref} version {restored.version_number} was reinstated once "
                f"already.",
                "answer_ref",
            )

        now = self._now()
        candidate = self._candidate()
        row = candidate["answers"][answer_ref]
        for entry in row["versions"]:
            if entry["version_number"] == restored.version_number:
                entry["reinstated_at"] = now
                entry["reinstatement_reason"] = reinstatement_reason
                entry["updated_at"] = now
                break
        row["current_published_version"] = restored.version_number
        row["status"] = "published"
        row["updated_at"] = now
        self._install(candidate)
        stored_answer = self.config.answers[answer_ref]
        stored = self._version(stored_answer, restored.version_number)
        return {
            "answer_ref": stored_answer.answer_ref,
            "status": stored_answer.status,
            "current_published_version": stored_answer.current_published_version,
            "latest_version_number": stored_answer.latest_version_number,
            "updated_at": stored_answer.updated_at,
            "version": self._serialize_version(stored),
        }


TOOL_CLASS = AnswerLibrary
