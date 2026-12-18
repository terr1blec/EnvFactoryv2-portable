"""RebateChannel - RebateWire settlement channel.

Halbrook Components' treasury settlement desk: an append-only store of rebate
claims posted per program and vendor in USD, with independent single-claim
readback and filtered listing. At the opening clock 2026-07-20T14:00:00Z the
channel holds the two NRB-2026-Q1 decoy claims RWC-000001 and RWC-000002 and
no claim for NRB-2026-Q2.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CHANNEL_REF_RE = re.compile(r"^RWC-\d{6}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

OPENING_TIME = "2026-07-20T14:00:00+00:00"

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def _err(code: str, message: str, field: Optional[str] = None, status: int = 422) -> dict:
    """Build the shared error envelope."""
    body: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body, "status": status}


def _validate_amount(value: object) -> Optional[dict]:
    """Validate a wire amount: finite JSON number, > 0, at most 2 fraction digits."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _err(
            "invalid_amount",
            "amount_usd must be a JSON number greater than 0 with at most 2 fraction digits, e.g. 2948.00.",
            "amount_usd",
        )
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return _err("invalid_amount", "amount_usd is not a usable decimal number.", "amount_usd")
    if not dec.is_finite():
        return _err("invalid_amount", "amount_usd must be a finite number.", "amount_usd")
    if dec <= 0:
        return _err("invalid_amount", "amount_usd must be greater than 0.", "amount_usd")
    if dec.as_tuple().exponent < -2:
        return _err(
            "invalid_amount",
            "amount_usd must have at most 2 fraction digits for USD, e.g. 2948.00.",
            "amount_usd",
        )
    return None


def _validate_timestamp(value: object) -> Optional[dict]:
    """Validate a datetime value as ISO-8601 syntax; the text is kept verbatim."""
    if not isinstance(value, str):
        return _err(
            "invalid_posted_at",
            "posted_at must be an ISO-8601 date-time string such as 2026-07-20T14:00:00Z.",
            "posted_at",
        )
    text = value
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        datetime.fromisoformat(candidate)
    except ValueError:
        return _err(
            "invalid_posted_at",
            "posted_at must be an ISO-8601 date-time string such as 2026-07-20T14:00:00Z.",
            "posted_at",
        )
    return None


def _validate_currency(value: object) -> Optional[dict]:
    """Validate an ISO 4217 alpha-3 currency code (three uppercase letters)."""
    if not isinstance(value, str) or not CURRENCY_RE.match(value):
        return _err(
            "invalid_currency",
            "currency_code must be a three-letter uppercase ISO 4217 code such as USD.",
            "currency_code",
        )
    return None


def _claim_payload(claim: "PostedClaim") -> dict:
    """Serialize one posted claim; every stored field is returned verbatim."""
    return claim.model_dump()


class PostedClaim(BaseModel):
    """One immutable RebateWire settlement claim, appended by treasury."""

    channel_ref: str = Field(
        description="Channel-assigned claim identifier RWC-###### (e.g. RWC-000003); never caller-supplied."
    )
    posting_seq: int = Field(
        ge=1,
        description="Channel-assigned monotonic posting order; the highest value for a program + vendor pair is the newest post.",
    )
    program_code: str = Field(description="Program code stored verbatim, e.g. NRB-2026-Q2.")
    vendor_code: str = Field(description="Vendor code stored verbatim, e.g. NEG.")
    amount_usd: float = Field(gt=0, description="Claim amount in USD, stored exactly as submitted.")
    currency_code: str = Field(default="USD", description="ISO 4217 alpha-3 settlement currency, e.g. USD.")
    reference: str = Field(description="Treasury reference stored verbatim and not unique, e.g. RBR-NEG-Q2-2026.")
    posted_at: str = Field(description="UTC ISO-8601 posting timestamp, stored verbatim.")
    status: Literal["posted"] = Field(default="posted", description="Single status value: treasury posted the claim.")
    correction_of: Optional[str] = Field(
        default=None,
        description="channel_ref of the earlier claim this post corrects, or null; that claim is left unchanged.",
    )


def _opening_claims() -> Dict[str, PostedClaim]:
    """The two NRB-2026-Q1 decoy claims present at the opening clock."""
    rows = [
        PostedClaim(
            channel_ref="RWC-000001",
            posting_seq=1,
            program_code="NRB-2026-Q1",
            vendor_code="NEG",
            amount_usd=1842.55,
            currency_code="USD",
            reference="RBR-NEG-Q1-2026",
            posted_at="2026-04-06T15:20:00Z",
            status="posted",
            correction_of=None,
        ),
        PostedClaim(
            channel_ref="RWC-000002",
            posting_seq=2,
            program_code="NRB-2026-Q1",
            vendor_code="NEG-F",
            amount_usd=613.40,
            currency_code="USD",
            reference="RBR-NEG-F-Q1-2026",
            posted_at="2026-04-07T16:05:00Z",
            status="posted",
            correction_of=None,
        ),
    ]
    return {row.channel_ref: row for row in rows}


class MainModel(BaseModel):
    """Complete RebateChannel state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Member clock; new claims default posted_at to this instant.",
    )
    next_channel_number: int = Field(default=3, description="Next numeric suffix for channel_ref RWC-%06d.")
    next_posting_seq: int = Field(default=3, description="Next posting order value assigned to an accepted claim.")
    claims: Dict[str, PostedClaim] = Field(
        default_factory=_opening_claims,
        description="Posted claims keyed by channel_ref; append-only.",
    )


DATABASE_SCHEMA = [PostedClaim, MainModel]


AUTHORING_POLICY = {
    "seed": ["/claims"],
    "advance": [],
    "protected": [
        "/claims/*/channel_ref",
        "/claims/*/posting_seq",
        "/claims/*/status",
    ],
    "collections": {
        "/claims": {
            "key": "channel_ref",
            "counter": "/next_channel_number",
            "counter_prefix": "RWC-",
            "counter_base": 10,
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the claim store."""
    before_claims = before.get("claims") or {}
    after_claims = after.get("claims") or {}

    seen_seqs: Dict[int, str] = {}
    for ref, row in after_claims.items():
        if not isinstance(row, dict):
            raise ValueError(f"claim {ref}: each claim row must be an object with channel_ref {ref}.")
        if row.get("channel_ref") != ref:
            raise ValueError(
                f"claim {ref}: key must equal channel_ref {ref}, got {row.get('channel_ref')!r}."
            )
        if not CHANNEL_REF_RE.match(str(ref)):
            raise ValueError(f"claim {ref}: channel_ref must look like RWC-000003.")
        if row.get("status") != "posted":
            raise ValueError(f"claim {ref}: status must be 'posted', got {row.get('status')!r}.")
        seq = row.get("posting_seq")
        if seq in seen_seqs:
            raise ValueError(
                f"claim {ref}: posting_seq {seq} is already used by {seen_seqs[seq]}; posting_seq must be unique."
            )
        seen_seqs[seq] = ref
        corr = row.get("correction_of")
        if corr is not None:
            if corr not in after_claims:
                raise ValueError(
                    f"claim {ref}: correction_of {corr!r} does not name a posted claim; "
                    f"omit it or use one of {sorted(after_claims)}."
                )
            if corr == ref:
                raise ValueError(f"claim {ref}: correction_of cannot reference the claim itself.")

    for ref, old_row in before_claims.items():
        if ref not in after_claims:
            raise ValueError(
                f"claim {ref}: a posted claim cannot be removed or voided; repair a mistake with a new "
                f"claim whose correction_of is {ref}."
            )
        if after_claims[ref] != old_row:
            raise ValueError(
                f"claim {ref}: posted claims are immutable; amount_usd, posted_at, posting_seq, status and "
                f"correction_of must keep their stored values."
            )


class RebateChannel:
    """RebateWire settlement channel operated by Halbrook Components treasury."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _allocate_channel_ref(self) -> "tuple[str, int]":
        """Return the next free channel_ref and the counter value that follows it."""
        number = self.config.next_channel_number
        while True:
            ref = "RWC-%06d" % number
            if ref not in self.config.claims:
                return ref, number + 1
            number += 1

    def _allocate_posting_seq(self) -> "tuple[int, int]":
        """Return the next free posting_seq and the counter value that follows it."""
        taken = {claim.posting_seq for claim in self.config.claims.values()}
        seq = self.config.next_posting_seq
        while seq in taken or seq < 1:
            seq += 1
        return seq, seq + 1

    @tool
    def post_claim(
        self,
        program_code: str,
        vendor_code: str,
        amount_usd: float,
        reference: str,
        currency_code: str = "USD",
        posted_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        correction_of: Optional[str] = None,
    ) -> dict:
        """Post one RebateWire settlement claim for a program and vendor.

        Appends a single immutable claim, assigning the next channel_ref (RWC-######)
        and posting_seq. Nothing already posted is edited, voided or recomputed, so a
        wrong amount or vendor is repaired only by a new post whose correction_of names
        the mistaken channel_ref. Business-wrong but syntactically valid content is
        stored verbatim with status 200; blank required strings, a non-positive or
        over-precise amount_usd, a malformed currency_code or posted_at are refused
        with status 422, and an unknown correction_of with status 404.

        Args:
            program_code: Program code typed by the analyst, e.g. NRB-2026-Q2. Stored
                verbatim; it is never validated against a catalogue or case-normalised.
            vendor_code: Vendor code the claim is posted for, e.g. NEG. NEG-F and HLX
                are accepted too and are not corrected.
            amount_usd: Claim amount in USD, greater than 0 with at most 2 fraction
                digits, e.g. 2948.00. Stored exactly as submitted; no rounding or tier
                check is applied.
            reference: Treasury reference stored verbatim and not unique, e.g.
                RBR-NEG-Q2-2026; a corrective post may reuse the same reference.
            currency_code: ISO 4217 alpha-3 settlement currency, three uppercase
                letters. Defaults to USD; a valid non-USD code is stored verbatim.
            posted_at: ISO-8601 date-time string. Omit to use the member clock
                (2026-07-20T14:00:00+00:00 at open); a supplied value, including a
                future one, is persisted and echoed verbatim.
            correction_of: channel_ref of the earlier claim this post repairs, taken
                from a post response or from get_claim/list_claims, e.g. RWC-000003.
                Omit when the post is not a correction; that claim is left unchanged.

        Returns:
            {"status": 200, "claim": {...}} with channel_ref, posting_seq, program_code,
            vendor_code, amount_usd, currency_code, reference, posted_at, status and
            correction_of; or an error envelope with status 422 or 404 and no claim
            written. Quote channel_ref to get_claim or list_claims to prove the post.
        """
        for name, value in (
            ("program_code", program_code),
            ("vendor_code", vendor_code),
            ("reference", reference),
        ):
            if not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
            if not value.strip():
                return _err("blank_argument", f"{name} must not be blank.", name)

        problem = _validate_amount(amount_usd)
        if problem is not None:
            return problem

        problem = _validate_currency(currency_code)
        if problem is not None:
            return problem

        if posted_at is None:
            stamp = self.config.current_time
        else:
            problem = _validate_timestamp(posted_at)
            if problem is not None:
                return problem
            stamp = posted_at

        if correction_of is not None:
            if not isinstance(correction_of, str) or not correction_of.strip():
                return _err(
                    "invalid_argument",
                    "correction_of must be a channel_ref such as RWC-000003, or omitted.",
                    "correction_of",
                )
            if correction_of not in self.config.claims:
                return _err(
                    "correction_not_found",
                    f"No posted claim with channel_ref {correction_of} to correct.",
                    "correction_of",
                    404,
                )

        channel_ref, next_number = self._allocate_channel_ref()
        posting_seq, next_seq = self._allocate_posting_seq()

        try:
            claim = PostedClaim(
                channel_ref=channel_ref,
                posting_seq=posting_seq,
                program_code=program_code,
                vendor_code=vendor_code,
                amount_usd=float(amount_usd),
                currency_code=currency_code,
                reference=reference,
                posted_at=stamp,
                status="posted",
                correction_of=correction_of,
            )
            new_state = self.config.model_dump()
            new_state["claims"][channel_ref] = claim.model_dump()
            new_state["next_channel_number"] = next_number
            new_state["next_posting_seq"] = next_seq
            self.config = MainModel(**new_state)
        except Exception:
            return _err(
                "post_rejected",
                "The claim could not be stored; no claim was written and the channel is unchanged.",
                None,
            )

        return {"status": 200, "claim": _claim_payload(claim)}

    @tool
    def get_claim(self, channel_ref: str) -> dict:
        """Read one posted claim back by its channel_ref.

        Pure read: nothing is written, so an earlier claim still shows its original
        amount, posting time and posting_seq after a corrective post. The claim is
        returned exactly as stored, whatever its program or vendor.

        Args:
            channel_ref: Channel-assigned claim identifier such as RWC-000003,
                obtained from a post_claim response or from list_claims.

        Returns:
            {"status": 200, "claim": {...}} carrying channel_ref, posting_seq,
            program_code, vendor_code, amount_usd, currency_code, reference,
            posted_at, status and correction_of; or an error envelope with status 404
            when no claim has that channel_ref.
        """
        if not isinstance(channel_ref, str) or not channel_ref.strip():
            return _err(
                "invalid_argument",
                "channel_ref must be a non-blank string such as RWC-000003.",
                "channel_ref",
            )
        claim = self.config.claims.get(channel_ref)
        if claim is None:
            return _err(
                "claim_not_found",
                f"No posted claim with channel_ref {channel_ref}.",
                "channel_ref",
                404,
            )
        return {"status": 200, "claim": _claim_payload(claim)}

    @tool
    def list_claims(
        self,
        program_code: Optional[str] = None,
        vendor_code: Optional[str] = None,
        reference: Optional[str] = None,
        limit: int = DEFAULT_PAGE_SIZE,
        cursor: Optional[int] = None,
    ) -> dict:
        """List posted claims newest-first, filtered by program, vendor and reference.

        Pure read: filters are exact case-sensitive matches on the stored strings, with
        no fuzzy matching, deduplication, netting or effective-amount computation, so a
        stale post and its corrective post appear side by side in posting order. Omit
        all filters to discover every program, vendor and channel_ref on the channel.

        Args:
            program_code: Exact program code to filter on, e.g. NRB-2026-Q2.
            vendor_code: Exact vendor code to filter on, e.g. NEG; keeps NEG claims
                apart from NEG-F and HLX claims.
            reference: Exact treasury reference to filter on, e.g. RBR-NEG-Q2-2026.
            limit: Maximum claims to return, 1 to 100. Defaults to 20.
            cursor: Paging cursor, the posting_seq returned as next_cursor by the
                previous call; only claims with a lower posting_seq are returned.

        Returns:
            {"status": 200, "claims": [...], "total_count": n, "next_cursor": s} with
            claims newest-first by posting_seq, total_count the full match count, and
            next_cursor the posting_seq for the next page or null at the end; or an
            error envelope with status 422 for an unusable cursor or a non-positive
            limit.
        """
        for name, value in (
            ("program_code", program_code),
            ("vendor_code", vendor_code),
            ("reference", reference),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", f"{name} filter must be a string when supplied.", name)

        if isinstance(limit, bool) or not isinstance(limit, int):
            return _err("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if limit < 1:
            return _err("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if limit > MAX_PAGE_SIZE:
            limit = MAX_PAGE_SIZE

        if cursor is not None:
            if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 1:
                return _err(
                    "invalid_cursor",
                    "cursor must be a posting_seq returned as next_cursor.",
                    "cursor",
                )

        matched: List[PostedClaim] = []
        for claim in self.config.claims.values():
            if program_code is not None and claim.program_code != program_code:
                continue
            if vendor_code is not None and claim.vendor_code != vendor_code:
                continue
            if reference is not None and claim.reference != reference:
                continue
            matched.append(claim)

        matched.sort(key=lambda item: item.posting_seq, reverse=True)
        total_count = len(matched)

        if cursor is not None:
            matched = [item for item in matched if item.posting_seq < cursor]

        page = matched[:limit]
        next_cursor: Optional[int] = None
        if page and len(matched) > len(page):
            next_cursor = page[-1].posting_seq

        return {
            "status": 200,
            "claims": [_claim_payload(item) for item in page],
            "total_count": total_count,
            "next_cursor": next_cursor,
        }


TOOL_CLASS = RebateChannel
