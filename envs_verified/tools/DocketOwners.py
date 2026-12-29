"""DocketOwners — the Town of Windrow assessor's restricted parcel ownership register.

Kept by assessor records officer Gail Ferraro. Given one exact discovered parcel key
and a Windrow business date the register states the owner of record, shows the chain
of recorded instruments with recorded and effective dates, serves ACP-masked mailing
tokens, and issues case-scoped designation confirmations that the delivery desk may
add an OWNER or ABUTTER recipient from.
"""

import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


REGISTER_OPERATOR = "Gail Ferraro"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
OPENING_TIME_ZONE = "America/New_York"

PARCEL_KEY_PATTERN = r"^\d{2}-\d{3}-\d{2}$"
DOCKET_PATTERN = r"^[A-Z]{2,6}-\d{4}-\d{4}$"

DESIGNATION_KINDS = ("OWNER-OF-RECORD", "TRUSTEE-OF-RECORD", "ACP")
CORRECTION_REASONS = (
    "WRONG-AS-OF-DATE",
    "WRONG-PARCEL-KEY",
    "WRONG-DOCKET-NUMBER",
    "OWNERSHIP-DETERMINATION-CORRECTED",
)

_KEY_MESSAGE = (
    "parcel_key must be one exact assessor key in NN-NNN-NN form, taken verbatim "
    "from the effective archive revision's parcel link set."
)
_NO_RECORD_KEY = "No active ownership record matches the supplied parcel key and date."
_NO_RECORD_KEY_ONLY = "No active ownership record matches the supplied parcel key."
_NO_INSTRUMENT = "No recorded instrument matches the supplied reference."


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------
class PartyRecord(BaseModel):
    """A grantor or grantee entry on a recorded instrument."""

    party_kind: Optional[Literal["INDIVIDUAL", "TRUST"]] = Field(
        default=None, description="INDIVIDUAL or TRUST; null when suppressed."
    )
    display_name: Optional[str] = Field(default=None, description="Party display name, or null.")
    trustee_of_record: Optional[str] = Field(
        default=None, description="Trustee of record when party_kind is TRUST, or null."
    )


class InstrumentReference(BaseModel):
    """Recorded-land book/page or a Land Court document number."""

    book: Optional[int] = Field(default=None, description="Registry book number of a recorded-land deed.")
    page: Optional[int] = Field(default=None, description="Registry page number of a recorded-land deed.")
    document_number: Optional[str] = Field(default=None, description="Land Court document number.")


class Parcel(BaseModel):
    """An assessor parcel that point-in-time ownership is resolved against."""

    parcel_key: str = Field(pattern=PARCEL_KEY_PATTERN, description="Canonical NN-NNN-NN assessor key.")
    status: Literal["ACTIVE", "RETIRED"] = Field(description="ACTIVE or RETIRED.")
    retired_on: Optional[str] = Field(default=None, description="Windrow business date retired, or null.")
    retirement_reason: Optional[str] = Field(default=None, description="Internal audit note; never returned.")
    site_address: Optional[str] = Field(
        default=None, description="Street address, null for any parcel carrying an ACP designation record."
    )


class OwnershipTransfer(BaseModel):
    """One recorded instrument in a parcel's chain of title."""

    transfer_id: str = Field(description="Stable register identifier of the instrument.")
    parcel_key: str = Field(pattern=PARCEL_KEY_PATTERN, description="Parcel the instrument affects.")
    instrument_type: Literal["DEED"] = Field(description="Closed set {DEED}.")
    instrument_ref: InstrumentReference = Field(description="Book/page or Land Court document reference.")
    recorded_on: str = Field(description="Registry acceptance date YYYY-MM-DD (constructive notice only).")
    effective_on: str = Field(description="Date the instrument took effect YYYY-MM-DD; ownership moves then.")
    grantor: PartyRecord = Field(description="Party giving the interest.")
    grantee: PartyRecord = Field(description="Party receiving the interest.")


class MailingDesignation(BaseModel):
    """A versioned masked mailing endpoint for a parcel."""

    designation_id: str = Field(description="Stable identifier of this endpoint version.")
    parcel_key: str = Field(pattern=PARCEL_KEY_PATTERN, description="Parcel this version describes.")
    code: Literal["MASKED", "ACP"] = Field(description="MASKED ordinary endpoint, or ACP protected endpoint.")
    effective_on: str = Field(description="Date from which this token is served, YYYY-MM-DD.")
    superseded_on: Optional[str] = Field(default=None, description="Last date this token is in force, or null.")
    mailing_token: str = Field(description="Opaque per-designation masked token; never a street address.")


class ConfirmationOwner(BaseModel):
    """The party block a confirmation states: names for disclosed owners, token only for ACP."""

    party_kind: Optional[Literal["INDIVIDUAL", "TRUST"]] = None
    display_name: Optional[str] = None
    trustee_of_record: Optional[str] = None
    mailing_token: Optional[str] = None
    token_code: Optional[Literal["MASKED", "ACP"]] = None
    token_effective_on: Optional[str] = None


class ConfirmationBasis(BaseModel):
    """The transfer and token version a confirmation rests on."""

    transfer_id: str
    instrument_type: Literal["DEED"]
    instrument_ref: InstrumentReference
    recorded_on: str
    effective_on: str
    designation_id: Optional[str] = None


class DesignationConfirmation(BaseModel):
    """The case-scoped, immutable statement this register issues."""

    confirmation_id: str = Field(description="Identifier minted at issue.")
    docket_number: str = Field(pattern=DOCKET_PATTERN, description="Docket as issued by the index and archive.")
    parcel_key: str = Field(pattern=PARCEL_KEY_PATTERN, description="Exact parcel key the statement speaks for.")
    as_of_date: str = Field(description="Windrow business date the statement speaks for, YYYY-MM-DD.")
    designation_kind: Literal["OWNER-OF-RECORD", "TRUSTEE-OF-RECORD", "ACP"]
    owner: ConfirmationOwner
    basis: ConfirmationBasis
    status: Literal["ISSUED", "SUPERSEDED"] = "ISSUED"
    issued_at: str
    issued_by: str
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    correction_reason: Optional[
        Literal[
            "WRONG-AS-OF-DATE",
            "WRONG-PARCEL-KEY",
            "WRONG-DOCKET-NUMBER",
            "OWNERSHIP-DETERMINATION-CORRECTED",
        ]
    ] = None
    superseded_at: Optional[str] = None


# --------------------------------------------------------------------------------------
# Opening fixtures (the shared dated opening state at 2026-07-20T14:00:00+00:00)
# --------------------------------------------------------------------------------------
def _party(kind, display_name=None, trustee=None) -> PartyRecord:
    return PartyRecord(party_kind=kind, display_name=display_name, trustee_of_record=trustee)


def _default_parcels() -> Dict[str, Parcel]:
    rows = [
        Parcel(
            parcel_key="07-114-04",
            status="RETIRED",
            retired_on="2024-09-12",
            retirement_reason="2024 Orchard Lane boundary adjustment",
            site_address="1184 Orchard Lane",
        ),
        Parcel(parcel_key="07-114-08", status="ACTIVE", site_address="1184 Orchard Lane"),
        Parcel(parcel_key="07-114-12", status="ACTIVE", site_address=None),
        Parcel(parcel_key="07-114-16", status="ACTIVE", site_address="1200 Orchard Lane"),
        Parcel(parcel_key="07-114-20", status="ACTIVE", site_address="1190 Orchard Lane"),
    ]
    return {row.parcel_key: row for row in rows}


def _default_transfers() -> Dict[str, OwnershipTransfer]:
    rows = [
        OwnershipTransfer(
            transfer_id="TR-2016-0033",
            parcel_key="07-114-12",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(book=39110, page=88),
            recorded_on="2016-08-02",
            effective_on="2016-08-05",
            grantor=_party("INDIVIDUAL"),
            grantee=_party("INDIVIDUAL"),
        ),
        OwnershipTransfer(
            transfer_id="TR-2019-0041",
            parcel_key="07-114-08",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(book=38001, page=64),
            recorded_on="2019-05-14",
            effective_on="2019-05-14",
            grantor=_party("INDIVIDUAL", "Pike, Hollis R."),
            grantee=_party("INDIVIDUAL", "Maren T. Erdahl"),
        ),
        OwnershipTransfer(
            transfer_id="TR-2021-0009",
            parcel_key="07-114-20",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(book=40355, page=122),
            recorded_on="2021-03-18",
            effective_on="2021-03-22",
            grantor=_party("INDIVIDUAL", "Halloran, Sean P."),
            grantee=_party("INDIVIDUAL", "Marta Erdman"),
        ),
        OwnershipTransfer(
            transfer_id="TR-2022-0014",
            parcel_key="07-114-20",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(document_number="LC-2022-007314"),
            recorded_on="2022-04-28",
            effective_on="2022-05-02",
            grantor=_party("INDIVIDUAL", "Marta Erdman"),
            grantee=_party("TRUST", "Erdman Family Realty Trust", "Beacon Fiduciary Services"),
        ),
        OwnershipTransfer(
            transfer_id="TR-2023-0021",
            parcel_key="07-114-16",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(book=42680, page=99),
            recorded_on="2023-04-11",
            effective_on="2023-04-14",
            grantor=_party("INDIVIDUAL", "Voss, Ingrid M."),
            grantee=_party("INDIVIDUAL", "Sandbeck, Aurelio F."),
        ),
        OwnershipTransfer(
            transfer_id="TR-2026-0007",
            parcel_key="07-114-08",
            instrument_type="DEED",
            instrument_ref=InstrumentReference(book=41902, page=317),
            recorded_on="2026-06-30",
            effective_on="2026-07-01",
            grantor=_party("INDIVIDUAL", "Maren T. Erdahl"),
            grantee=_party("TRUST", "Orchard Bend Trust", "Wexford Fiduciary Services"),
        ),
    ]
    return {row.transfer_id: row for row in rows}


def _default_designations() -> Dict[str, MailingDesignation]:
    rows = [
        MailingDesignation(
            designation_id="MD-2019-0007",
            parcel_key="07-114-12",
            code="MASKED",
            effective_on="2019-04-01",
            superseded_on="2026-07-05",
            mailing_token="MT-7702-5148",
        ),
        MailingDesignation(
            designation_id="MD-2021-0031",
            parcel_key="07-114-08",
            code="MASKED",
            effective_on="2021-03-01",
            mailing_token="MT-3118-6604",
        ),
        MailingDesignation(
            designation_id="MD-2022-0019",
            parcel_key="07-114-20",
            code="MASKED",
            effective_on="2022-05-01",
            mailing_token="MT-2044-3376",
        ),
        MailingDesignation(
            designation_id="MD-2023-0044",
            parcel_key="07-114-16",
            code="MASKED",
            effective_on="2023-04-20",
            mailing_token="MT-6120-3391",
        ),
        MailingDesignation(
            designation_id="MD-2026-0057",
            parcel_key="07-114-12",
            code="ACP",
            effective_on="2026-07-06",
            mailing_token="ACP-8842-1170",
        ),
    ]
    return {row.designation_id: row for row in rows}


class DocketOwnersState(BaseModel):
    """Complete state of the restricted parcel ownership register."""

    current_time: str = Field(default=OPENING_INSTANT, description="Runtime clock, UTC ISO-8601 instant.")
    time_zone: str = Field(default=OPENING_TIME_ZONE, description="Business time zone the register dates by.")
    operator: str = Field(default=REGISTER_OPERATOR, description="Fixed operator of this register.")
    parcels: Dict[str, Parcel] = Field(default_factory=_default_parcels)
    transfers: Dict[str, OwnershipTransfer] = Field(default_factory=_default_transfers)
    mailing_designations: Dict[str, MailingDesignation] = Field(default_factory=_default_designations)
    confirmations: Dict[str, DesignationConfirmation] = Field(default_factory=dict)
    confirmation_seq: int = Field(default=0, ge=0, description="Numeric suffix of the last confirmation id issued.")


# --------------------------------------------------------------------------------------
# Refusals, date parsing and authoring validation
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _read_business_date(value, field: str, code: str = "INVALID_AS_OF_DATE") -> date:
    message = f"{field} must be one exact YYYY-MM-DD Windrow business date."
    if isinstance(value, bool) or not isinstance(value, str):
        raise _Refusal(code, message, field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(code, message, field)
    if parsed.isoformat() != value:
        raise _Refusal(code, message, field)
    return parsed


def _business_today(current_time: str, time_zone: str) -> date:
    try:
        instant = datetime.fromisoformat(current_time)
    except ValueError:
        instant = datetime.fromisoformat(OPENING_INSTANT)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=ZoneInfo("UTC"))
    try:
        zone = ZoneInfo(time_zone)
    except Exception:
        zone = ZoneInfo(OPENING_TIME_ZONE)
    return instant.astimezone(zone).date()


def _instrument_ref_out(ref: InstrumentReference) -> Dict[str, object]:
    out: Dict[str, object] = {}
    if ref.book is not None:
        out["book"] = ref.book
    if ref.page is not None:
        out["page"] = ref.page
    if ref.document_number is not None:
        out["document_number"] = ref.document_number
    return out


def _party_out(party: PartyRecord, disclosed: bool) -> Dict[str, object]:
    if not disclosed:
        return {"party_kind": None, "display_name": None, "trustee_of_record": None}
    return {
        "party_kind": party.party_kind,
        "display_name": party.display_name,
        "trustee_of_record": party.trustee_of_record,
    }


def _transfer_out(transfer: OwnershipTransfer, disclosed: bool) -> Dict[str, object]:
    return {
        "transfer_id": transfer.transfer_id,
        "instrument_type": transfer.instrument_type,
        "instrument_ref": _instrument_ref_out(transfer.instrument_ref),
        "recorded_on": transfer.recorded_on,
        "effective_on": transfer.effective_on,
        "grantor": _party_out(transfer.grantor, disclosed),
        "grantee": _party_out(transfer.grantee, disclosed),
        "party_disclosed": disclosed,
    }


def _owner_out(owner: ConfirmationOwner) -> Dict[str, object]:
    return {
        "party_kind": owner.party_kind,
        "display_name": owner.display_name,
        "trustee_of_record": owner.trustee_of_record,
        "mailing_token": owner.mailing_token,
        "token_code": owner.token_code,
        "token_effective_on": owner.token_effective_on,
    }


def _basis_out(basis: ConfirmationBasis) -> Dict[str, object]:
    return {
        "transfer_id": basis.transfer_id,
        "instrument_type": basis.instrument_type,
        "instrument_ref": _instrument_ref_out(basis.instrument_ref),
        "recorded_on": basis.recorded_on,
        "effective_on": basis.effective_on,
        "designation_id": basis.designation_id,
    }


def _confirmation_out(record: DesignationConfirmation) -> Dict[str, object]:
    return {
        "confirmation_id": record.confirmation_id,
        "docket_number": record.docket_number,
        "parcel_key": record.parcel_key,
        "as_of_date": record.as_of_date,
        "designation_kind": record.designation_kind,
        "owner": _owner_out(record.owner),
        "basis": _basis_out(record.basis),
        "status": record.status,
        "issued_at": record.issued_at,
        "issued_by": record.issued_by,
        "supersedes": record.supersedes,
        "superseded_by": record.superseded_by,
        "correction_reason": record.correction_reason,
        "superseded_at": record.superseded_at,
    }


_IMMUTABLE_CONFIRMATION_FIELDS = (
    "confirmation_id",
    "docket_number",
    "parcel_key",
    "as_of_date",
    "designation_kind",
    "owner",
    "basis",
    "issued_at",
    "issued_by",
    "supersedes",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject seeded/advanced states that break this register's links or history."""
    try:
        state = DocketOwnersState(**after)
    except Exception as exc:  # noqa: BLE001 - surfaced to the author as a refusal
        raise ValueError(f"Authored register state does not load: {exc}") from exc

    for key, parcel in state.parcels.items():
        if parcel.parcel_key != key:
            raise ValueError(
                f"parcel row {key}: field parcel_key is {parcel.parcel_key!r}; "
                f"store the row under its own parcel key {parcel.parcel_key!r}."
            )
        if parcel.status == "RETIRED" and parcel.retired_on is None:
            raise ValueError(f"parcel {key}: field retired_on must be a YYYY-MM-DD date for a RETIRED parcel.")
        if parcel.status == "ACTIVE" and parcel.retired_on is not None:
            raise ValueError(
                f"parcel {key}: field retired_on is {parcel.retired_on!r}; leave it null and set "
                f"status RETIRED instead."
            )

    acp_keys = {d.parcel_key for d in state.mailing_designations.values() if d.code == "ACP"}
    for key in sorted(acp_keys):
        parcel = state.parcels.get(key)
        if parcel is None:
            raise ValueError(
                f"mailing designation for parcel {key}: no such parcel row; add parcel {key} "
                f"before its designation versions."
            )
        if parcel.site_address is not None:
            raise ValueError(
                f"parcel {key}: field site_address is {parcel.site_address!r}; it must be null for a "
                f"parcel carrying an ACP designation record, at every date."
            )

    windows = set()
    for key, row in state.mailing_designations.items():
        if row.designation_id != key:
            raise ValueError(f"mailing designation row {key}: designation_id is {row.designation_id!r}.")
        if row.parcel_key not in state.parcels:
            raise ValueError(
                f"mailing designation {key}: field parcel_key is {row.parcel_key!r}; "
                f"accepted values are keys of existing parcels."
            )
        window = (row.parcel_key, row.effective_on)
        if window in windows:
            raise ValueError(
                f"mailing designation {key}: parcel {row.parcel_key} already has a version effective "
                f"{row.effective_on}; give each version its own effective_on."
            )
        windows.add(window)

    for key, transfer in state.transfers.items():
        if transfer.transfer_id != key:
            raise ValueError(f"transfer row {key}: transfer_id is {transfer.transfer_id!r}.")
        parcel = state.parcels.get(transfer.parcel_key)
        if parcel is None:
            raise ValueError(
                f"transfer {key}: field parcel_key is {transfer.parcel_key!r}; "
                f"accepted values are keys of existing parcels."
            )
        try:
            _read_business_date(transfer.recorded_on, f"transfer {key} recorded_on")
            _read_business_date(transfer.effective_on, f"transfer {key} effective_on")
        except _Refusal as refusal:
            raise ValueError(
                f"transfer {key}: {refusal.message} Accepted values are exact YYYY-MM-DD dates."
            )
        if transfer.parcel_key in acp_keys:
            for side, party in (("grantor", transfer.grantor), ("grantee", transfer.grantee)):
                if party.display_name is not None or party.trustee_of_record is not None:
                    raise ValueError(
                        f"transfer {key}: field {side}.display_name/trustee_of_record must be null for "
                        f"parcel {transfer.parcel_key}, which carries an ACP designation record."
                    )

    triples = set()
    for key, record in state.confirmations.items():
        if record.confirmation_id != key:
            raise ValueError(f"confirmation row {key}: confirmation_id is {record.confirmation_id!r}.")
        if record.parcel_key not in state.parcels:
            raise ValueError(
                f"confirmation {key}: field parcel_key is {record.parcel_key!r}; "
                f"accepted values are keys of existing parcels."
            )
        basis_transfer = state.transfers.get(record.basis.transfer_id)
        if basis_transfer is None:
            raise ValueError(
                f"confirmation {key}: field basis.transfer_id is {record.basis.transfer_id!r}; "
                f"accepted values are ids of existing transfers."
            )
        if basis_transfer.parcel_key != record.parcel_key:
            raise ValueError(
                f"confirmation {key}: field parcel_key is {record.parcel_key!r} but basis transfer "
                f"{basis_transfer.transfer_id} affects {basis_transfer.parcel_key!r}."
            )
        if record.basis.designation_id is None:
            raise ValueError(
                f"confirmation {key}: field basis.designation_id is null; cite the id of the mailing "
                f"designation version in force on {record.as_of_date}."
            )
        basis_designation = state.mailing_designations.get(record.basis.designation_id)
        if basis_designation is None:
            raise ValueError(
                f"confirmation {key}: field basis.designation_id is {record.basis.designation_id!r}; "
                f"accepted values are ids of existing mailing designations."
            )
        if basis_designation.parcel_key != record.parcel_key:
            raise ValueError(
                f"confirmation {key}: field basis.designation_id is {basis_designation.designation_id!r} "
                f"for parcel {basis_designation.parcel_key!r}, not {record.parcel_key!r}."
            )
        if record.status == "SUPERSEDED":
            if record.correction_reason is None or record.superseded_at is None:
                raise ValueError(
                    f"confirmation {key}: a SUPERSEDED record needs correction_reason and superseded_at."
                )
        else:
            if record.superseded_by is not None or record.correction_reason is not None:
                raise ValueError(
                    f"confirmation {key}: an ISSUED record must have superseded_by and correction_reason null."
                )
        if record.superseded_by is not None:
            successor = state.confirmations.get(record.superseded_by)
            if successor is None or successor.docket_number != record.docket_number:
                raise ValueError(
                    f"confirmation {key}: field superseded_by is {record.superseded_by!r}; accepted values "
                    f"are ids of confirmations of the same docket {record.docket_number}."
                )
        triple = (record.docket_number, record.parcel_key, record.as_of_date)
        if record.status == "ISSUED":
            if triple in triples:
                raise ValueError(
                    f"confirmation {key}: docket {record.docket_number}, parcel {record.parcel_key}, "
                    f"as_of_date {record.as_of_date} already has a live ISSUED confirmation."
                )
            triples.add(triple)

    previous = {cid: DesignationConfirmation(**row) for cid, row in (before or {}).get("confirmations", {}).items()}
    for cid, old in previous.items():
        new = state.confirmations.get(cid)
        if new is None:
            raise ValueError(f"confirmation {cid}: issued confirmations are never deleted.")
        old_dump = old.model_dump()
        new_dump = new.model_dump()
        for field in _IMMUTABLE_CONFIRMATION_FIELDS:
            if old_dump[field] != new_dump[field]:
                raise ValueError(
                    f"confirmation {cid}: field {field} is immutable once issued; supersede the record "
                    f"and issue a replacement instead."
                )
        if old.status == "SUPERSEDED" and new.status != "SUPERSEDED":
            raise ValueError(f"confirmation {cid}: status SUPERSEDED is terminal and cannot be reopened.")
        if old.superseded_by is not None and new.superseded_by != old.superseded_by:
            raise ValueError(f"confirmation {cid}: field superseded_by {old.superseded_by!r} cannot be cleared.")


AUTHORING_POLICY = {
    "seed": ["/parcels", "/transfers", "/mailing_designations"],
    "advance": [],
    "protected": ["/confirmations"],
    "collections": {
        "/parcels": {"key": "parcel_key"},
        "/transfers": {"key": "transfer_id"},
        "/mailing_designations": {"key": "designation_id"},
        "/confirmations": {
            "key": "confirmation_id",
            "counter": "/confirmation_seq",
            "counter_prefix": "DCF-2026-",
        },
    },
}


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class DocketOwners:
    """The Town of Windrow assessor's restricted parcel ownership register."""

    def __init__(self, config: dict):
        self.config = DocketOwnersState(**config)

    # -- helpers ------------------------------------------------------------------
    def _today(self) -> date:
        return _business_today(self.config.current_time, self.config.time_zone)

    def _reject_future(self, as_of: date, field: str) -> None:
        if as_of > self._today():
            raise _Refusal(
                "DATE_IN_FUTURE",
                f"{field} is {as_of.isoformat()}; the register cannot speak for a date after the "
                f"current Windrow business date {self._today().isoformat()}.",
                field,
            )

    def _key_form(self, value) -> str:
        if isinstance(value, bool) or not isinstance(value, str):
            raise _Refusal("INVALID_PARCEL_KEY", _KEY_MESSAGE, "parcel_key")
        if re.fullmatch(PARCEL_KEY_PATTERN, value) is None:
            raise _Refusal("INVALID_PARCEL_KEY", _KEY_MESSAGE, "parcel_key")
        return value

    def _active_parcel(self, parcel_key: str, message: str) -> Parcel:
        parcel = self.config.parcels.get(parcel_key)
        if parcel is None or parcel.status != "ACTIVE":
            raise _Refusal("NO_ACTIVE_OWNERSHIP_RECORD", message, "parcel_key")
        return parcel

    def _suppressed(self, parcel_key: str) -> bool:
        return any(
            row.parcel_key == parcel_key and row.code == "ACP"
            for row in self.config.mailing_designations.values()
        )

    def _designation_in_force(self, parcel_key: str, as_of: date) -> Optional[MailingDesignation]:
        versions = sorted(
            (row for row in self.config.mailing_designations.values() if row.parcel_key == parcel_key),
            key=lambda row: (row.effective_on, row.designation_id),
        )
        if not versions:
            return None
        in_force = [
            row
            for row in versions
            if date.fromisoformat(row.effective_on) <= as_of
            and (row.superseded_on is None or as_of <= date.fromisoformat(row.superseded_on))
        ]
        if in_force:
            return in_force[-1]
        return None

    def _chain(self, parcel_key: str, as_of: date) -> List[OwnershipTransfer]:
        chain = [
            row
            for row in self.config.transfers.values()
            if row.parcel_key == parcel_key and date.fromisoformat(row.effective_on) <= as_of
        ]
        chain.sort(key=lambda row: (row.effective_on, row.recorded_on, row.transfer_id))
        return chain

    def _resolve(self, parcel_key: str, as_of: date, message: str):
        self._active_parcel(parcel_key, message)
        chain = self._chain(parcel_key, as_of)
        if not chain:
            raise _Refusal("NO_ACTIVE_OWNERSHIP_RECORD", message, "parcel_key")
        transfer = chain[-1]
        return transfer, self._designation_in_force(parcel_key, as_of)

    def _designation_kind(
        self, transfer: OwnershipTransfer, designation: Optional[MailingDesignation]
    ) -> str:
        if designation is not None and designation.code == "ACP":
            return "ACP"
        if transfer.grantee.party_kind == "TRUST":
            return "TRUSTEE-OF-RECORD"
        return "OWNER-OF-RECORD"

    def _owner_block(
        self,
        parcel_key: str,
        transfer: OwnershipTransfer,
        designation: Optional[MailingDesignation],
    ) -> ConfirmationOwner:
        disclosed = not self._suppressed(parcel_key)
        return ConfirmationOwner(
            party_kind=transfer.grantee.party_kind if disclosed else None,
            display_name=transfer.grantee.display_name if disclosed else None,
            trustee_of_record=transfer.grantee.trustee_of_record if disclosed else None,
            mailing_token=designation.mailing_token if designation is not None else None,
            token_code=designation.code if designation is not None else None,
            token_effective_on=designation.effective_on if designation is not None else None,
        )

    def _allocate_confirmation_id(self):
        seq = self.config.confirmation_seq
        year = self._today().year
        while True:
            seq += 1
            candidate = f"DCF-{year:04d}-{seq:04d}"
            if candidate not in self.config.confirmations:
                return candidate, seq

    def _check_instrument_type(self, value) -> None:
        if isinstance(value, bool) or not isinstance(value, str) or value not in ("DEED",):
            raise _Refusal(
                "INVALID_INSTRUMENT_REFERENCE",
                "instrument_type must be DEED, the only ownership-moving instrument in this register.",
                "instrument_type",
            )

    # -- reads --------------------------------------------------------------------
    @tool
    def resolve_parcel_ownership(self, parcel_key: str, as_of_date: str) -> dict:
        """State who held one exact parcel key on one Windrow business date.

        Args:
            parcel_key: One exact assessor parcel key in NN-NNN-NN form, taken verbatim from the
                effective archive revision's parcel link set. Names, street addresses, dockets,
                blanks, wildcards, partial keys and multiple keys are refused.
            as_of_date: Windrow business date (YYYY-MM-DD) the answer speaks for, normally the
                notice posting date carried from the archive; not later than the current date.

        Returns:
            Parcel status and site address (null under ACP suppression), designation_kind,
            party_disclosed, the masked owner with its mailing_token, token_code and
            token_effective_on (all three null when no designation version is in force on that
            date), and the basis deed; or an error envelope (INVALID_PARCEL_KEY, INVALID_AS_OF_DATE,
            DATE_IN_FUTURE or the neutral NO_ACTIVE_OWNERSHIP_RECORD).
        """
        try:
            key = self._key_form(parcel_key)
            as_of = _read_business_date(as_of_date, "as_of_date")
            self._reject_future(as_of, "as_of_date")
            parcel = self._active_parcel(key, _NO_RECORD_KEY)
            transfer, designation = self._resolve(key, as_of, _NO_RECORD_KEY)
            disclosed = not self._suppressed(key)
            owner = self._owner_block(key, transfer, designation)
            return {
                "parcel_key": key,
                "as_of_date": as_of.isoformat(),
                "parcel_status": parcel.status,
                "site_address": parcel.site_address if disclosed else None,
                "designation_kind": self._designation_kind(transfer, designation),
                "party_disclosed": disclosed,
                "owner": _owner_out(owner),
                "basis": {
                    "transfer_id": transfer.transfer_id,
                    "instrument_type": transfer.instrument_type,
                    "instrument_ref": _instrument_ref_out(transfer.instrument_ref),
                    "recorded_on": transfer.recorded_on,
                    "effective_on": transfer.effective_on,
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_transfer_history(
        self,
        parcel_key: str,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        """Show the chain of recorded instruments for one exact parcel key.

        Args:
            parcel_key: One exact assessor parcel key in NN-NNN-NN form, from the archive's link set
                or from resolve_by_recorded_instrument; one key per call.
            from_date: Optional inclusive lower bound (YYYY-MM-DD) on effective_on; omit for the
                start of the chain.
            to_date: Optional inclusive upper bound (YYYY-MM-DD) on effective_on; omit for the end of
                the chain. Not later than the current Windrow business date.

        Returns:
            Parcel status, site address (null under ACP suppression), party_disclosed, count and the
            transfers ordered by effective_on then recorded_on with instrument reference, both dates
            and masked parties; an excluding window gives count 0, and a retired or unknown key gives
            the neutral NO_ACTIVE_OWNERSHIP_RECORD.
        """
        try:
            key = self._key_form(parcel_key)
            lower = None
            upper = None
            if from_date is not None:
                lower = _read_business_date(from_date, "from_date")
                self._reject_future(lower, "from_date")
            if to_date is not None:
                upper = _read_business_date(to_date, "to_date")
                self._reject_future(upper, "to_date")
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"from_date {lower.isoformat()} is later than to_date {upper.isoformat()}; "
                    f"supply the earlier bound as from_date.",
                    "from_date",
                )
            parcel = self._active_parcel(key, _NO_RECORD_KEY_ONLY)
            disclosed = not self._suppressed(key)
            rows = []
            for transfer in sorted(
                (row for row in self.config.transfers.values() if row.parcel_key == key),
                key=lambda row: (row.effective_on, row.recorded_on, row.transfer_id),
            ):
                effective = date.fromisoformat(transfer.effective_on)
                if lower is not None and effective < lower:
                    continue
                if upper is not None and effective > upper:
                    continue
                rows.append(_transfer_out(transfer, disclosed))
            return {
                "parcel_key": key,
                "parcel_status": parcel.status,
                "site_address": parcel.site_address if disclosed else None,
                "party_disclosed": disclosed,
                "count": len(rows),
                "transfers": rows,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def resolve_by_recorded_instrument(
        self,
        instrument_type: str,
        book: Optional[int] = None,
        page: Optional[int] = None,
        document_number: Optional[str] = None,
        recorded_on: Optional[str] = None,
    ) -> dict:
        """Recover the parcel key affected by one exact recorded instrument composite.

        Args:
            instrument_type: Instrument type; the closed set is DEED.
            book: Registry book number of a recorded-land deed; supply together with page.
            page: Registry page number of a recorded-land deed; supply together with book.
            document_number: Land Court document number; supply together with recorded_on.
            recorded_on: Recording date (YYYY-MM-DD) required with document_number, which keeps the
                Land Court composite selective; not later than the current Windrow business date.

        Returns:
            The single matching transfer with the parcel key and status it affects, the site address
            (null under ACP suppression) and party_disclosed; or INVALID_INSTRUMENT_REFERENCE, or the
            neutral NO_MATCHING_INSTRUMENT which names no parcel, owner or nearby reference.
        """
        try:
            self._check_instrument_type(instrument_type)
            has_book_page = book is not None or page is not None
            has_land_court = document_number is not None or recorded_on is not None
            if has_book_page and has_land_court:
                raise _Refusal(
                    "INVALID_INSTRUMENT_REFERENCE",
                    "Supply either book and page for a recorded-land deed, or document_number with "
                    "recorded_on for a Land Court document, not both.",
                    "instrument_type",
                )
            if has_book_page:
                if book is None or page is None:
                    raise _Refusal(
                        "INVALID_INSTRUMENT_REFERENCE",
                        "book and page must be supplied together as one recorded-land composite.",
                        "book" if book is None else "page",
                    )
                for name, value in (("book", book), ("page", page)):
                    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                        raise _Refusal(
                            "INVALID_INSTRUMENT_REFERENCE",
                            f"{name} must be one positive integer registry number.",
                            name,
                        )
                matches = [
                    row
                    for row in self.config.transfers.values()
                    if row.instrument_ref.book == book and row.instrument_ref.page == page
                ]
                field = "book"
            else:
                if document_number is None or recorded_on is None:
                    raise _Refusal(
                        "INVALID_INSTRUMENT_REFERENCE",
                        "Supply book and page for a recorded-land deed, or document_number with "
                        "recorded_on for a Land Court document.",
                        "document_number",
                    )
                if (
                    isinstance(document_number, bool)
                    or not isinstance(document_number, str)
                    or not document_number.strip()
                ):
                    raise _Refusal(
                        "INVALID_INSTRUMENT_REFERENCE",
                        "document_number must be one exact Land Court document number.",
                        "document_number",
                    )
                recorded = _read_business_date(recorded_on, "recorded_on")
                self._reject_future(recorded, "recorded_on")
                matches = [
                    row
                    for row in self.config.transfers.values()
                    if row.instrument_ref.document_number == document_number
                    and row.recorded_on == recorded.isoformat()
                ]
                field = "document_number"
            usable = [
                row
                for row in matches
                if self.config.parcels.get(row.parcel_key) is not None
                and self.config.parcels[row.parcel_key].status == "ACTIVE"
            ]
            usable.sort(key=lambda row: (row.effective_on, row.recorded_on, row.transfer_id))
            if not usable:
                raise _Refusal("NO_MATCHING_INSTRUMENT", _NO_INSTRUMENT, field)
            transfer = usable[0]
            parcel = self.config.parcels[transfer.parcel_key]
            disclosed = not self._suppressed(transfer.parcel_key)
            return {
                "parcel_key": transfer.parcel_key,
                "parcel_status": parcel.status,
                "site_address": parcel.site_address if disclosed else None,
                "party_disclosed": disclosed,
                "transfer": _transfer_out(transfer, disclosed),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- confirmation lifecycle ---------------------------------------------------
    def _docket_form(self, value) -> str:
        message = (
            "docket_number must be one exact docket in the form AA-YYYY-NNNN, as shown on the "
            "effective archive revision; one docket per call."
        )
        if isinstance(value, bool) or not isinstance(value, str):
            raise _Refusal("INVALID_DOCKET_NUMBER", message, "docket_number")
        if re.fullmatch(DOCKET_PATTERN, value) is None:
            raise _Refusal("INVALID_DOCKET_NUMBER", message, "docket_number")
        return value

    @tool
    def issue_designation_confirmation(
        self,
        docket_number: str,
        parcel_key: str,
        as_of_date: str,
        expected_designation_kind: Optional[
            Literal["OWNER-OF-RECORD", "TRUSTEE-OF-RECORD", "ACP"]
        ] = None,
        supersedes_confirmation_id: Optional[str] = None,
    ) -> dict:
        """Issue the immutable case-scoped designation confirmation the delivery desk uses.

        Args:
            docket_number: Docket as shown on the effective archive revision, form AA-YYYY-NNNN
                (for example ZBA-2026-0031); the same docket the delivery desk will open.
            parcel_key: One exact parcel key in NN-NNN-NN form taken from the effective revision's
                link set; the register re-resolves ownership itself and never takes a caller-supplied
                owner, trustee, kind or token.
            as_of_date: Windrow business date (YYYY-MM-DD) the statement speaks for, normally the
                posting date of the notice being certified; not later than the current date.
            expected_designation_kind: Optional caller expectation checked against the register's own
                determination: OWNER-OF-RECORD, TRUSTEE-OF-RECORD or ACP. A mismatch is refused with
                DESIGNATION_KIND_MISMATCH and nothing is written.
            supersedes_confirmation_id: Optional id of an already SUPERSEDED confirmation of the same
                docket that this record replaces; it links supersedes and superseded_by.

        Returns:
            The issued confirmation with binding docket, parcel key and as-of date, designation_kind,
            masked owner token, basis and status; repeating an identical triple returns the same
            ISSUED record, and a named superseded predecessor is linked to that returned record.
            Errors use INVALID_DOCKET_NUMBER, INVALID_PARCEL_KEY, INVALID_AS_OF_DATE,
            DATE_IN_FUTURE, the neutral NO_ACTIVE_OWNERSHIP_RECORD (also used when no designation
            token is in force on the date), DESIGNATION_KIND_MISMATCH or
            INVALID_SUPERSEDES_REFERENCE.
        """
        try:
            docket = self._docket_form(docket_number)
            key = self._key_form(parcel_key)
            as_of = _read_business_date(as_of_date, "as_of_date")
            self._reject_future(as_of, "as_of_date")
            predecessor: Optional[DesignationConfirmation] = None
            if supersedes_confirmation_id is not None:
                if (
                    isinstance(supersedes_confirmation_id, bool)
                    or not isinstance(supersedes_confirmation_id, str)
                    or not supersedes_confirmation_id.strip()
                ):
                    raise _Refusal(
                        "INVALID_SUPERSEDES_REFERENCE",
                        "supersedes_confirmation_id must be the exact id of a SUPERSEDED "
                        "confirmation of this docket, or omitted.",
                        "supersedes_confirmation_id",
                    )
                named = self.config.confirmations.get(supersedes_confirmation_id)
                if (
                    named is None
                    or named.docket_number != docket
                    or named.status != "SUPERSEDED"
                    or named.superseded_by is not None
                ):
                    raise _Refusal(
                        "INVALID_SUPERSEDES_REFERENCE",
                        f"supersedes_confirmation_id {supersedes_confirmation_id!r} is not a SUPERSEDED, "
                        f"not-yet-replaced confirmation of docket {docket}; supersede the record first "
                        f"with supersede_designation_confirmation.",
                        "supersedes_confirmation_id",
                    )
                predecessor = named
            transfer, designation = self._resolve(key, as_of, _NO_RECORD_KEY)
            if designation is None:
                raise _Refusal(
                    "NO_ACTIVE_OWNERSHIP_RECORD",
                    f"No mailing designation token is in force for the supplied parcel key on "
                    f"{as_of.isoformat()}, so no designation confirmation can be issued for that date.",
                    "as_of_date",
                )
            kind = self._designation_kind(transfer, designation)
            if expected_designation_kind is not None:
                if (
                    not isinstance(expected_designation_kind, str)
                    or expected_designation_kind not in DESIGNATION_KINDS
                    or expected_designation_kind != kind
                ):
                    raise _Refusal(
                        "DESIGNATION_KIND_MISMATCH",
                        f"The register determines {kind} for parcel {key} on {as_of.isoformat()}; "
                        f"expected_designation_kind is {expected_designation_kind!r}.",
                        "expected_designation_kind",
                    )
            for existing in self.config.confirmations.values():
                if (
                    existing.docket_number == docket
                    and existing.parcel_key == key
                    and existing.as_of_date == as_of.isoformat()
                    and existing.status == "ISSUED"
                ):
                    if predecessor is not None:
                        linked_predecessor = DesignationConfirmation(
                            **{**predecessor.model_dump(), "superseded_by": existing.confirmation_id}
                        )
                        self.config.confirmations[predecessor.confirmation_id] = linked_predecessor
                    return _confirmation_out(self.config.confirmations[existing.confirmation_id])
            confirmation_id, seq = self._allocate_confirmation_id()
            record = DesignationConfirmation(
                confirmation_id=confirmation_id,
                docket_number=docket,
                parcel_key=key,
                as_of_date=as_of.isoformat(),
                designation_kind=kind,
                owner=self._owner_block(key, transfer, designation),
                basis=ConfirmationBasis(
                    transfer_id=transfer.transfer_id,
                    instrument_type=transfer.instrument_type,
                    instrument_ref=transfer.instrument_ref.model_copy(deep=True),
                    recorded_on=transfer.recorded_on,
                    effective_on=transfer.effective_on,
                    designation_id=designation.designation_id if designation is not None else None,
                ),
                status="ISSUED",
                issued_at=self.config.current_time,
                issued_by=self.config.operator,
                supersedes=predecessor.confirmation_id if predecessor is not None else None,
            )
            replacement_predecessor = None
            if predecessor is not None:
                replacement_predecessor = DesignationConfirmation(
                    **{**predecessor.model_dump(), "superseded_by": confirmation_id}
                )
            self.config.confirmations[confirmation_id] = record
            if replacement_predecessor is not None:
                self.config.confirmations[predecessor.confirmation_id] = replacement_predecessor
            self.config.confirmation_seq = seq
            return _confirmation_out(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_designation_confirmation(self, confirmation_id: str) -> dict:
        """Read back one designation confirmation in full, whether ISSUED or SUPERSEDED.

        Args:
            confirmation_id: Exact identifier of a previously issued confirmation, as returned by
                issue_designation_confirmation or inspect_case_confirmations.

        Returns:
            The binding docket, parcel key and as-of date, designation_kind, the masked owner block
            (party fields null for an ACP confirmation), the basis transfer and token version, the
            status with supersedes, superseded_by, correction_reason and superseded_at, and who
            issued it; or CONFIRMATION_NOT_FOUND with no near match.
        """
        try:
            if (
                isinstance(confirmation_id, bool)
                or not isinstance(confirmation_id, str)
                or not confirmation_id.strip()
            ):
                raise _Refusal(
                    "CONFIRMATION_NOT_FOUND",
                    "No confirmation exists with the supplied identifier.",
                    "confirmation_id",
                )
            record = self.config.confirmations.get(confirmation_id)
            if record is None:
                raise _Refusal(
                    "CONFIRMATION_NOT_FOUND",
                    "No confirmation exists with the supplied identifier.",
                    "confirmation_id",
                )
            return _confirmation_out(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def supersede_designation_confirmation(
        self,
        confirmation_id: str,
        correction_reason: Literal[
            "WRONG-AS-OF-DATE",
            "WRONG-PARCEL-KEY",
            "WRONG-DOCKET-NUMBER",
            "OWNERSHIP-DETERMINATION-CORRECTED",
        ],
    ) -> dict:
        """Retire a confirmation issued against a wrong date, parcel, docket or determination.

        Args:
            confirmation_id: Exact id of the ISSUED confirmation being retired, from
                issue_designation_confirmation or inspect_case_confirmations.
            correction_reason: Why the statement is retired; one of WRONG-AS-OF-DATE,
                WRONG-PARCEL-KEY, WRONG-DOCKET-NUMBER, OWNERSHIP-DETERMINATION-CORRECTED.

        Returns:
            The full record with status SUPERSEDED, the correction reason and superseded_at, every
            other field unchanged, so it stays readable but can no longer source a recipient; or
            CONFIRMATION_NOT_FOUND, CONFIRMATION_ALREADY_SUPERSEDED or INVALID_CORRECTION_REASON.
            A replacement is issued through issue_designation_confirmation with
            supersedes_confirmation_id.
        """
        try:
            if isinstance(confirmation_id, bool) or not isinstance(confirmation_id, str):
                raise _Refusal(
                    "CONFIRMATION_NOT_FOUND",
                    "No confirmation exists with the supplied identifier.",
                    "confirmation_id",
                )
            record = self.config.confirmations.get(confirmation_id)
            if record is None:
                raise _Refusal(
                    "CONFIRMATION_NOT_FOUND",
                    "No confirmation exists with the supplied identifier.",
                    "confirmation_id",
                )
            if record.status != "ISSUED":
                raise _Refusal(
                    "CONFIRMATION_ALREADY_SUPERSEDED",
                    "This confirmation is already superseded and cannot be superseded again.",
                    "confirmation_id",
                )
            if (
                isinstance(correction_reason, bool)
                or not isinstance(correction_reason, str)
                or correction_reason not in CORRECTION_REASONS
            ):
                raise _Refusal(
                    "INVALID_CORRECTION_REASON",
                    "correction_reason must be one of " + ", ".join(CORRECTION_REASONS) + ".",
                    "correction_reason",
                )
            updated = DesignationConfirmation(
                **{
                    **record.model_dump(),
                    "status": "SUPERSEDED",
                    "correction_reason": correction_reason,
                    "superseded_at": self.config.current_time,
                }
            )
            self.config.confirmations[confirmation_id] = updated
            return _confirmation_out(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def inspect_case_confirmations(self, docket_number: str) -> dict:
        """List every confirmation this register has issued for one exact docket number.

        Args:
            docket_number: Exact docket number as shown on the effective archive revision, form
                AA-YYYY-NNNN; one docket per call. The register holds no docket or board catalog and
                does not verify the docket elsewhere, so an unknown docket returns an empty list.

        Returns:
            The docket number, count with issued_count and superseded_count, and each confirmation
            ordered by issue instant with its id, parcel key, as-of date, designation_kind, masked
            mailing token and code, status, supersedes, superseded_by, correction_reason, issued_at
            and issuer; or INVALID_DOCKET_NUMBER.
        """
        try:
            docket = self._docket_form(docket_number)
            records = sorted(
                (row for row in self.config.confirmations.values() if row.docket_number == docket),
                key=lambda row: (row.issued_at, row.confirmation_id),
            )
            rows = [
                {
                    "confirmation_id": row.confirmation_id,
                    "parcel_key": row.parcel_key,
                    "as_of_date": row.as_of_date,
                    "designation_kind": row.designation_kind,
                    "mailing_token": row.owner.mailing_token,
                    "token_code": row.owner.token_code,
                    "status": row.status,
                    "supersedes": row.supersedes,
                    "superseded_by": row.superseded_by,
                    "correction_reason": row.correction_reason,
                    "issued_at": row.issued_at,
                    "issued_by": row.issued_by,
                }
                for row in records
            ]
            return {
                "docket_number": docket,
                "count": len(rows),
                "issued_count": sum(1 for row in records if row.status == "ISSUED"),
                "superseded_count": sum(1 for row in records if row.status == "SUPERSEDED"),
                "confirmations": rows,
            }
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    PartyRecord,
    InstrumentReference,
    Parcel,
    OwnershipTransfer,
    MailingDesignation,
    ConfirmationOwner,
    ConfirmationBasis,
    DesignationConfirmation,
    DocketOwnersState,
]

TOOL_CLASS = DocketOwners
