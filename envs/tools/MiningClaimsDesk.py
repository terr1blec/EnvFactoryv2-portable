from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# =====================================================================
# Database Schema
# =====================================================================

class Claimant(BaseModel):
    """Identity of a party that can own or hold claims on the ledger."""
    claimant_id: str = Field(..., description="Desk/party identifier.")
    legal_name: str = Field(..., description="Controlling/record owner name.")
    holder_type: str = Field(..., description="individual, partnership, corporation, or unincorporated_association.")
    mailing_address: str = Field(default="", description="Mailing address of the claimant.")
    state: str = Field(default="", description="State of the claimant's address.")
    contact_phone: str = Field(default="", description="Contact phone number.")
    email: str = Field(default="", description="Contact email address.")
    is_desk_operator: bool = Field(default=False, description="True only for the singleton owning the desk.")
    claims_held_count: int = Field(default=0, ge=0, description="Derived count of unpatented claims held in a state.")
    liability_status: str = Field(default="active", description="active, abandoned, or relinquished.")


class Claim(BaseModel):
    """One unpatented mining claim keyed by BLM serial number."""
    claim_id: str = Field(..., description="Desk key for the claim.")
    serial_number: Optional[str] = Field(default=None, description="BLM serial number; null until file_location_with_blm.")
    claim_type: str = Field(..., description="lode, placer, mill_site, or tunnel_site.")
    commodity: str = Field(..., description="Mineral claimed (lode/placer) or 'n/a' for mill site.")
    location_name: str = Field(..., description="Claim name shown on the notice/boundary.")
    location_date: str = Field(..., description="Priority date = date of location.")
    state: str = Field(..., description="State where the claim is located.")
    county: str = Field(..., description="County where located.")
    mining_district: str = Field(..., description="Mining district name.")
    legal_description: str = Field(..., description="Metes & bounds / township-range-section description.")
    survey_acres: float = Field(..., ge=0, description="Acreage; must respect per-type caps.")
    claimant_id: str = Field(..., description="Current holder.")
    location_notice_filed_county: bool = Field(default=False, description="True once record_location_county succeeds.")
    county_recording_date: Optional[str] = Field(default=None, description="Date set by record_location_county.")
    location_filed_blm: bool = Field(default=False, description="True once file_location_with_blm succeeds.")
    blm_filing_date: Optional[str] = Field(default=None, description="Date set by file_location_with_blm.")
    status: str = Field(default="located", description="located, recorded_county, recorded_blm, active, or closed.")
    active: bool = Field(default=False, description="Holds title; false on abandonment or relinquishment.")
    assessment_year_current: int = Field(..., ge=2000, description="Assessment year the desk is currently servicing.")
    reason_marked_abandoned: Optional[str] = Field(default=None, description="Nullable; e.g. 'unpaid maintenance'.")


class LocationInstrument(BaseModel):
    """The notice of location or mill-site location notice that starts a claim."""
    instrument_id: str = Field(..., description="Instrument key.")
    claim_id: str = Field(..., description="Owning claim.")
    instrument_type: str = Field(..., description="notice_of_location, location_certificate, or mill_site_location_notice.")
    prepared_date: str = Field(..., description="Date the instrument was prepared.")
    signed_by: str = Field(..., description="Signing party.")
    notary: str = Field(default="", description="Notary/witness name.")
    recorded_county: bool = Field(default=False, description="True after record_location_county.")
    recorded_county_date: Optional[str] = Field(default=None, description="Date of county recording.")
    filed_blm: bool = Field(default=False, description="True after file_location_with_blm.")
    filed_blm_date: Optional[str] = Field(default=None, description="Date of BLM filing.")


class TransferRecord(BaseModel):
    """Proof that ownership of a claim passed to a new claimant."""
    transfer_id: str = Field(..., description="Transfer key.")
    claim_id: str = Field(..., description="Claim transferred.")
    from_claimant_id: str = Field(..., description="Previous holder.")
    to_claimant_id: str = Field(..., description="New holder.")
    instrument_type: str = Field(..., description="deed, quitclaim, certificate_of_location_transfer, notice_of_intent.")
    date_of_transfer: str = Field(..., description="Date of transfer.")
    recorded_county: bool = Field(default=False, description="True after county recording step.")
    county_recording_date: Optional[str] = Field(default=None, description="Date of county recording.")
    filed_blm: bool = Field(default=False, description="True after BLM filing step.")
    filed_blm_date: Optional[str] = Field(default=None, description="Date of BLM filing.")
    transfer_fee_paid: bool = Field(default=False, description="True after transfer fee is paid.")
    status: str = Field(default="open", description="Open or completed.")


class MaintenanceObligation(BaseModel):
    """The per-claim, per-assessment-year duty to hold title."""
    obligation_id: str = Field(..., description="Obligation key.")
    claim_id: str = Field(..., description="Owning claim.")
    assessment_year: int = Field(..., description="Assessment year this obligation covers.")
    due_date: str = Field(..., description="Sept 1 of the assessment year.")
    holder_claims_in_state: int = Field(..., ge=0, description="Snapshot of claim count in state at obligation creation.")
    method: str = Field(..., description="maintenance_fee or small_miner_waiver.")
    fee_due: float = Field(default=0.0, ge=0, description="fee_per_claim x claim_count for the fee path.")
    fee_paid: bool = Field(default=False, description="True after pay_annual_maintenance_fee.")
    fee_paid_date: Optional[str] = Field(default=None, description="Date of fee payment.")
    receipt_number: Optional[str] = Field(default=None, description="Receipt of payment.")
    waiver_filed: bool = Field(default=False, description="True after file_small_miner_waiver.")
    waiver_filed_date: Optional[str] = Field(default=None, description="Date of waiver filing.")
    assessment_work_value: float = Field(default=0.0, ge=0, description="Reported work value.")
    assessment_complete: bool = Field(default=False, description="True when required work value is met.")
    assessment_complete_date: Optional[str] = Field(default=None, description="Date work completed.")
    satisfied: bool = Field(default=False, description="Derived: fee paid OR waiver+work complete by due date.")
    status: str = Field(default="open", description="open, satisfied, late, breached, or cured.")


class AssessmentWorkRecord(BaseModel):
    """Proof-of-labor / assessment work performed on a claim for a given assessment year."""
    work_id: str = Field(..., description="Work record key.")
    obligation_id: str = Field(..., description="Owning obligation.")
    claim_id: str = Field(..., description="Owning claim.")
    assessment_year: int = Field(..., description="Year the work is claimed for.")
    work_type: str = Field(..., description="labor, improvements, or monetary_equivalent.")
    description: str = Field(..., description="Description of work.")
    work_value: float = Field(..., ge=0, description="Dollar value of work.")
    performed_date: str = Field(..., description="Date work performed.")
    filed_with_blm: bool = Field(default=False, description="True once filed with BLM.")
    filed_date: Optional[str] = Field(default=None, description="Date filed with BLM.")
    verified: bool = Field(default=True, description="True when verified.")


class Relinquishment(BaseModel):
    """The FLPMA notice by which a holder voluntarily gives up a claim."""
    relinquishment_id: str = Field(..., description="Relinquishment key.")
    claim_id: str = Field(..., description="Claim relinquished.")
    claimant_id: str = Field(..., description="Holder relinquishing.")
    noticed_date: str = Field(..., description="Date noticed.")
    recorded_county: bool = Field(default=False, description="True if recorded at county.")
    filed_blm: bool = Field(default=False, description="True if filed with BLM.")
    filed_date: str = Field(..., description="Date filed with BLM.")
    effective_date: str = Field(..., description="Derived: filed_date + 90 days.")
    next_fee_still_due: bool = Field(default=False, description="True if relinquishment won't be effective by Sept 1.")


class ReferenceTable(BaseModel):
    """Controlled vocabularies and statutory constants every mutation validates against."""
    table: str = Field(..., description="Table name.")
    code: str = Field(..., description="Code/value in the table.")
    description: str = Field(..., description="Human-readable description.")
    attributes: dict = Field(default={}, description="JSON attributes.")
    is_terminal: bool = Field(default=False, description="True for terminal values.")


class ClaimEvent(BaseModel):
    """Append-only internal ledger proving each state advance landed (audit)."""
    event_id: str = Field(..., description="Event key.")
    claim_id: str = Field(..., description="Owning claim.")
    type: str = Field(..., description="Event type from the mutating tool.")
    created_at: str = Field(..., description="Timestamp of event.")
    payload_ref: dict = Field(default={}, description="Reference to the payload/result of the event.")


class MiningClaimsState(BaseModel):
    """Top-level state model holding the complete mining claims ledger."""
    current_time: str = Field(default="2025-06-01T00:00:00Z", description="Current time as ISO-8601 string.")
    today: str = Field(default="2025-06-01", description="Simulated 'today' date (yyyy-mm-dd) used for all temporal clocks.")
    claimants: Dict[str, Claimant] = Field(default={}, description="Claimants keyed by claimant_id.")
    claims: Dict[str, Claim] = Field(default={}, description="Claims keyed by claim_id.")
    location_instruments: Dict[str, LocationInstrument] = Field(default={}, description="Location instruments keyed by instrument_id.")
    transfer_records: Dict[str, TransferRecord] = Field(default={}, description="Transfers keyed by transfer_id.")
    maintenance_obligations: Dict[str, MaintenanceObligation] = Field(default={}, description="Obligations keyed by obligation_id.")
    assessment_work_records: Dict[str, AssessmentWorkRecord] = Field(default={}, description="Assessment work keyed by work_id.")
    relinquishments: Dict[str, Relinquishment] = Field(default={}, description="Relinquishments keyed by relinquishment_id.")
    reference_tables: Dict[str, ReferenceTable] = Field(default={}, description="Reference data keyed by (table,code).")
    claim_events: Dict[str, ClaimEvent] = Field(default={}, description="Audit events keyed by event_id.")
    serial_counter: int = Field(default=100000, ge=0, description="Counter for BLM serial number assignment.")
    claim_id_seq: int = Field(default=0, ge=0, description="Sequence for claim ids.")
    claimant_id_seq: int = Field(default=0, ge=0, description="Sequence for claimant ids.")
    obligation_id_seq: int = Field(default=0, ge=0, description="Sequence for obligation ids.")
    transfer_id_seq: int = Field(default=0, ge=0, description="Sequence for transfer ids.")
    instrument_id_seq: int = Field(default=0, ge=0, description="Sequence for instrument ids.")
    work_id_seq: int = Field(default=0, ge=0, description="Sequence for work ids.")
    relinquishment_id_seq: int = Field(default=0, ge=0, description="Sequence for relinquishment ids.")
    event_id_seq: int = Field(default=0, ge=0, description="Sequence for event ids.")
    receipt_seq: int = Field(default=0, ge=0, description="Sequence for receipt numbers.")
    deadline_seq: int = Field(default=0, ge=0, description="Sequence for deadline ids.")


DATABASE_SCHEMA = [
    Claimant, Claim, LocationInstrument, TransferRecord, MaintenanceObligation,
    AssessmentWorkRecord, Relinquishment, ReferenceTable, ClaimEvent, MiningClaimsState,
]


AUTHORING_POLICY = {
    "seed": [
        "/claimants",
        "/claims",
        "/location_instruments",
        "/transfer_records",
        "/maintenance_obligations",
        "/assessment_work_records",
        "/relinquishments",
        "/claim_events",
        "/today",
        "/current_time",
    ],
    "advance": [
        "/today",
        "/current_time",
        "/transfer_records/*/status",
        "/transfer_records/*/transfer_fee_paid",
        "/maintenance_obligations/*/status",
        "/maintenance_obligations/*/satisfied",
        "/assessment_work_records/*/filed_with_blm",
        "/assessment_work_records/*/filed_date",
        "/assessment_work_records/*/verified",
        "/relinquishments/*/next_fee_still_due",
        "/relinquishments/*/effective_date",
    ],
    "protected": [
        "/claimants/*/claimant_id",
        "/claims/*/claim_id",
        "/claims/*/serial_number",
        "/claims/*/claimant_id",
        "/claims/*/claim_type",
        "/claims/*/location_date",
        "/claims/*/status",
        "/claims/*/active",
    ],
    "collections": {
        "/claimants": {"key": "claimant_id"},
        "/claims": {"key": "claim_id"},
        "/location_instruments": {"key": "instrument_id"},
        "/transfer_records": {"key": "transfer_id"},
        "/maintenance_obligations": {"key": "obligation_id"},
        "/assessment_work_records": {"key": "work_id"},
        "/relinquishments": {"key": "relinquishment_id"},
        "/claim_events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Enforce mining-claims domain invariants on authored state changes.

    Args:
        before: Full prior state dump.
        after: Full proposed state dump.
        mode: Authoring mode ('seed' or 'advance').

    Raises:
        ValueError: If a transition violates a domain invariant.
    """
    order = {"located": 0, "recorded_county": 1, "recorded_blm": 2, "active": 3, "closed": 4}
    before_claims = before.get("claims", {})
    after_claims = after.get("claims", {})
    for cid, a_cl in after_claims.items():
        b_cl = before_claims.get(cid)
        if b_cl is None:
            continue
        b_stat = b_cl.get("status")
        a_stat = a_cl.get("status")
        if b_stat is not None and a_stat is not None and order.get(a_stat, -1) < order.get(b_stat, -1):
            raise ValueError(
                f"Claim {cid} cannot regress from status '{b_stat}' to '{a_stat}' "
                "(lifecycle only advances forward)."
            )
        if a_cl.get("active") is True and a_stat not in ("recorded_blm", "active"):
            raise ValueError(
                f"Claim {cid} has active=true but status '{a_stat}'; "
                "only recorded_blm/active claims may hold title."
            )

    work_min_default = 100.0
    before_obgs = before.get("maintenance_obligations", {})
    after_obgs = after.get("maintenance_obligations", {})
    for oid, a_ob in after_obgs.items():
        b_ob = before_obgs.get(oid)
        if b_ob is None:
            continue
        if a_ob.get("satisfied") is True:
            if a_ob.get("method") == "maintenance_fee":
                if not a_ob.get("fee_paid"):
                    raise ValueError(f"Obligation {oid} marked satisfied on fee path but fee_paid is false.")
            elif a_ob.get("method") == "small_miner_waiver":
                if not a_ob.get("waiver_filed"):
                    raise ValueError(f"Obligation {oid} marked satisfied on waiver path but waiver_filed is false.")
                if a_ob.get("assessment_work_value", 0.0) < work_min_default:
                    raise ValueError(
                        f"Obligation {oid} marked satisfied but assessment work value "
                        f"{a_ob.get('assessment_work_value')} is below the ${work_min_default:.0f} minimum."
                    )

    before_transfers = before.get("transfer_records", {})
    after_transfers = after.get("transfer_records", {})
    for tid, a_tr in after_transfers.items():
        b_tr = before_transfers.get(tid)
        if b_tr is not None and (
            b_tr.get("from_claimant_id") != a_tr.get("from_claimant_id")
            or b_tr.get("to_claimant_id") != a_tr.get("to_claimant_id")
        ):
            raise ValueError(
                f"Transfer {tid} parties cannot be changed after creation "
                "(from/to claimant are fixed at record time)."
            )

    for tbl, meta in AUTHORING_POLICY["collections"].items():
        key = meta["key"]
        rows = after.get(tbl.strip("/"), {})
        seen = set()
        for rid, row in rows.items():
            if key not in row:
                raise ValueError(f"Record {rid} in {tbl} is missing its collection key '{key}'.")
            if row[key] != rid or row[key] in seen:
                raise ValueError(
                    f"Record {rid} in {tbl} has key field '{key}'='{row.get(key)}' inconsistent "
                    f"with storage id or duplicated; the collection key field must equal the dict key "
                    "and be unique."
                )
            seen.add(row[key])


# =====================================================================
# Environment Class
# =====================================================================

class MiningClaimsDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        cfg = dict(config)
        self.config = MiningClaimsState(**cfg)
        # Opening never rewrites state: reference data, counts and counters are derived on use.
        if not self.config.claimants:
            self._seed_desk_operator()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _seed_desk_operator(self):
        self.config.claimants["cst_self"] = Claimant(
            claimant_id="cst_self",
            legal_name="Desk Operator",
            holder_type="individual",
            mailing_address="100 Federal Way",
            state="NV",
            contact_phone="555-0100",
            email="desk@example.com",
            is_desk_operator=True,
            claims_held_count=0,
            liability_status="active",
        )
        self.config.claimant_id_seq = 1

    def _ref_rows(self):
        """Built-in reference rows overlaid by any rows stored in state (not written back)."""
        if not hasattr(self, "_builtin_refs"): # Built once per instance; never part of state
            self._builtin_refs = self._build_reference_tables()
        return {**self._builtin_refs, **self.config.reference_tables}.values()

    def _build_reference_tables(self) -> dict:
        tables = {}
        cap = {
            "claim_types": [
                ("lode", "Lode claim", {"acreage_cap": 20.66}),
                ("placer", "Placer claim", {"acreage_cap": 160.0}),
                ("mill_site", "Mill site", {"acreage_cap": 5.0}),
                ("tunnel_site", "Tunnel site", {"acreage_cap": 5.0}),
            ],
            "commodities": [
                (c, c.title(), {}) for c in [
                    "gold", "silver", "copper", "lead", "zinc", "molybdenum",
                    "uranium", "fluorite", "bentonite", "gypsum", "perlite", "garnet",
                ]
            ],
            "states": [
                ("NV", "Nevada", {"serial_prefix": "NMC", "fee_per_claim": 165, "work_min": 100}),
                ("MT", "Montana", {"serial_prefix": "MMC", "fee_per_claim": 165, "work_min": 100}),
                ("ID", "Idaho", {"serial_prefix": "IMC", "fee_per_claim": 165, "work_min": 100}),
                ("AZ", "Arizona", {"serial_prefix": "AZMC", "fee_per_claim": 165, "work_min": 100}),
                ("CO", "Colorado", {"serial_prefix": "CMC", "fee_per_claim": 165, "work_min": 100}),
                ("NM", "New Mexico", {"serial_prefix": "NMMC", "fee_per_claim": 165, "work_min": 100}),
                ("UT", "Utah", {"serial_prefix": "UMC", "fee_per_claim": 165, "work_min": 100}),
                ("WY", "Wyoming", {"serial_prefix": "WMC", "fee_per_claim": 165, "work_min": 100}),
                ("CA", "California", {"serial_prefix": "CAMC", "fee_per_claim": 165, "work_min": 100}),
                ("OR", "Oregon", {"serial_prefix": "ORMC", "fee_per_claim": 165, "work_min": 100}),
            ],
            "counties": [
                (c, c, {}) for c in [
                    "Nye", "Elko", "Esmeralda", "Beaverhead", "Custer", "Mohave",
                    "Yavapai", "Lake", "Grant", "Juab", "Fremont", "White Pine",
                ]
            ],
            "mining_districts": [
                (d, d, {}) for d in [
                    "Bullfrog", "Colorado River", "Pioche", "El Dorado Canyon", "Lost River",
                    "Flint Creek", "Phillipsburg", "Yerington", "Comstock", "Alder Gulch",
                ]
            ],
            "work_types": [
                ("labor", "Physical labor", {}),
                ("improvements", "Improvements", {}),
                ("monetary_equivalent", "Monetary equivalent", {}),
            ],
            "statuses": [
                (s, s, {}) for s in [
                    "located", "recorded_county", "recorded_blm", "active", "closed",
                ]
            ],
        }
        for tbl, rows in cap.items():
            for code, desc, attrs in rows:
                key = f"{tbl}:{code}"
                tables[key] = ReferenceTable(table=tbl, code=code, description=desc, attributes=attrs, is_terminal=False)
        return tables

    def _advance_counters_past_seed(self):
        """Ensures autogenerated ids never collide with seed ids present in state."""
        def _max_seq(prefix, items):
            best = -1
            for k in items:
                if k.startswith(prefix):
                    suffix = k[len(prefix):]
                    if suffix.isdigit():
                        best = max(best, int(suffix))
            return best
        self.config.claim_id_seq = max(self.config.claim_id_seq, _max_seq("clm_", self.config.claims) + 1)
        self.config.claimant_id_seq = max(self.config.claimant_id_seq, _max_seq("cst_", self.config.claimants) + 1)
        self.config.obligation_id_seq = max(self.config.obligation_id_seq, _max_seq("obg_", self.config.maintenance_obligations) + 1)
        self.config.transfer_id_seq = max(self.config.transfer_id_seq, _max_seq("trn_", self.config.transfer_records) + 1)
        self.config.instrument_id_seq = max(self.config.instrument_id_seq, _max_seq("ins_", self.config.location_instruments) + 1)
        self.config.work_id_seq = max(self.config.work_id_seq, _max_seq("wrk_", self.config.assessment_work_records) + 1)
        self.config.relinquishment_id_seq = max(self.config.relinquishment_id_seq, _max_seq("rel_", self.config.relinquishments) + 1)
        self.config.event_id_seq = max(self.config.event_id_seq, _max_seq("evt_", self.config.claim_events) + 1)

    def _fee_schedule(self) -> dict:
        return {
            "maintenance_fee": 165,
            "assessment_work_min": 100,
            "location_fee": 45,
            "processing_fee": 55,
            "transfer_fee": 35,
        }

    def _policy_windows(self) -> dict:
        return {
            "location_blm_filing_days": 90,
            "new_claim_fee_months": 3,
            "relinquishment_effective_days": 90,
        }

    def _serial_prefix(self, state: str) -> str:
        for ref in self._ref_rows():
            if ref.table == "states" and ref.code == state:
                return ref.attributes.get("serial_prefix", f"{state}MC")
        return f"{state}MC"

    @staticmethod
    def _parse_date(date_str: str) -> tuple:
        parts = date_str.split("-")
        return (int(parts[0]), int(parts[1]), int(parts[2]))

    @staticmethod
    def _is_valid_date(date_str: str) -> bool:
        try:
            parts = date_str.split("-")
            if len(parts) != 3:
                return False
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
            return 1 <= m <= 12 and 1 <= d <= 31 and y >= 1000
        except (ValueError, IndexError):
            return False

    @staticmethod
    def _days_in_month(y: int, m: int) -> int:
        month_days = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        if m == 2 and ((y % 4 == 0 and y % 100 != 0) or (y % 400 == 0)):
            return 29
        return month_days[m]

    def _date_to_days(self, date_str: str) -> int:
        """Convert yyyy-mm-dd to a day count using a deterministic proleptic calendar to day 0000-01-01."""
        y, m, d = self._parse_date(date_str)
        y -= 1
        total = y * 365 + (y // 4) - (y // 100) + (y // 400)
        yy = y + 1
        for idx in range(1, m):
            total += self._days_in_month(yy, idx)
        return total + d

    def _days_to_date(self, days: int) -> str:
        y = days // 366 + 1
        while self._date_to_days(f"{y:04d}-01-01") > days:
            y -= 1
        while self._date_to_days(f"{y+1:04d}-01-01") <= days:
            y += 1
        rem = days - self._date_to_days(f"{y:04d}-01-01")
        for m in range(1, 13):
            d_in = self._days_in_month(y, m)
            if rem < d_in:
                return f"{y:04d}-{m:02d}-{rem+1:02d}"
            rem -= d_in
        return f"{y:04d}-12-31"

    def _add_days(self, date_str: str, n: int) -> str:
        return self._days_to_date(self._date_to_days(date_str) + n)

    def _add_months(self, date_str: str, n: int) -> str:
        y, m, d = self._parse_date(date_str)
        total = y * 12 + (m - 1) + n
        ny = total // 12
        nm = total % 12 + 1
        nd = min(d, self._days_in_month(ny, nm))
        return f"{ny:04d}-{nm:02d}-{nd:02d}"

    def _days_between(self, d1: str, d2: str) -> int:
        """Returns d2 - d1 in days."""
        return self._date_to_days(d2) - self._date_to_days(d1)

    def _is_within(self, date_str: str, start: str, end: str) -> bool:
        return self._date_to_days(start) <= self._date_to_days(date_str) <= self._date_to_days(end)

    def _assessment_year_window(self, year: int) -> tuple:
        """Assessment year runs Sept 1 (year-1) to Aug 31 (year)."""
        return (f"{year-1:04d}-09-01", f"{year:04d}-08-31")

    def _next_claim_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            cid = f"clm_{self.config.claim_id_seq:04d}"
            self.config.claim_id_seq += 1
            if cid not in self.config.claims:
                return cid

    def _next_claimant_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            cid = f"cst_{self.config.claimant_id_seq:04d}"
            self.config.claimant_id_seq += 1
            if cid not in self.config.claimants:
                return cid

    def _next_obligation_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            oid = f"obg_{self.config.obligation_id_seq:04d}"
            self.config.obligation_id_seq += 1
            if oid not in self.config.maintenance_obligations:
                return oid

    def _next_transfer_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            tid = f"trn_{self.config.transfer_id_seq:04d}"
            self.config.transfer_id_seq += 1
            if tid not in self.config.transfer_records:
                return tid

    def _next_instrument_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            iid = f"ins_{self.config.instrument_id_seq:04d}"
            self.config.instrument_id_seq += 1
            if iid not in self.config.location_instruments:
                return iid

    def _next_work_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            wid = f"wrk_{self.config.work_id_seq:04d}"
            self.config.work_id_seq += 1
            if wid not in self.config.assessment_work_records:
                return wid

    def _next_relinquishment_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            rid = f"rel_{self.config.relinquishment_id_seq:04d}"
            self.config.relinquishment_id_seq += 1
            if rid not in self.config.relinquishments:
                return rid

    def _next_event_id(self) -> str:
        self._advance_counters_past_seed()
        while True:
            eid = f"evt_{self.config.event_id_seq:04d}"
            self.config.event_id_seq += 1
            if eid not in self.config.claim_events:
                return eid

    def _next_receipt(self) -> str:
        year = self._parse_date(self.config.today)[0]
        rn = f"RCP-{year}-{self.config.receipt_seq:04d}"
        self.config.receipt_seq += 1
        return rn

    def _next_deadline_id(self) -> str:
        dl = f"dl_{self.config.deadline_seq:04d}"
        self.config.deadline_seq += 1
        return dl

    def _record_event(self, claim_id: str, event_type: str, payload: dict):
        eid = self._next_event_id()
        self.config.claim_events[eid] = ClaimEvent(
            event_id=eid,
            claim_id=claim_id,
            type=event_type,
            created_at=self.config.today + "T00:00:00Z",
            payload_ref=payload,
        )
        return eid

    def _recompute_claim_counts(self) -> None:
        """Recompute claims_held_count for all claimants from active claims held."""
        held = {}
        for c in self.config.claims.values():
            if c.active:
                key = (c.claimant_id, c.state)
                held[key] = held.get(key, 0) + 1
        for claimant in self.config.claimants.values():
            claimant.claims_held_count = held.get((claimant.claimant_id, claimant.state), 0)

    def _held_count(self, claimant: Claimant) -> int:
        """Active claims the claimant holds in its own state, derived from the ledger."""
        return self._claimant_active_count_in_state(claimant.claimant_id, claimant.state)

    def _claimant_active_count_in_state(self, claimant_id: str, state: str) -> int:
        count = 0
        for c in self.config.claims.values():
            if c.active and c.claimant_id == claimant_id and c.state == state:
                count += 1
        return count

    def _obligations_for_claim(self, claim_id: str) -> List[MaintenanceObligation]:
        return sorted(
            [o for o in self.config.maintenance_obligations.values() if o.claim_id == claim_id],
            key=lambda o: o.assessment_year,
        )

    def _obligation_by_year(self, claim_id: str, year: int):
        for o in self.config.maintenance_obligations.values():
            if o.claim_id == claim_id and o.assessment_year == year:
                return o
        return None

    def _is_overdue(self, ob: MaintenanceObligation) -> bool:
        return (not ob.satisfied) and self._date_to_days(ob.due_date) < self._date_to_days(self.config.today)

    def _next_serial(self, state: str) -> str:
        prefix = self._serial_prefix(state)
        n = self.config.serial_counter
        while True:
            serial = f"{prefix}{n}"
            if not any(c.serial_number == serial for c in self.config.claims.values()):
                self.config.serial_counter = n + 1
                return serial
            n += 1

    def _obligation_out(self, o: MaintenanceObligation) -> dict:
        return {
            "obligation_id": o.obligation_id,
            "claim_id": o.claim_id,
            "assessment_year": o.assessment_year,
            "due_date": o.due_date,
            "holder_claims_in_state": o.holder_claims_in_state,
            "method": o.method,
            "fee_due": o.fee_due,
            "fee_paid": o.fee_paid,
            "fee_paid_date": o.fee_paid_date,
            "receipt_number": o.receipt_number,
            "waiver_filed": o.waiver_filed,
            "waiver_filed_date": o.waiver_filed_date,
            "assessment_work_value": o.assessment_work_value,
            "assessment_complete": o.assessment_complete,
            "assessment_complete_date": o.assessment_complete_date,
            "satisfied": o.satisfied,
            "status": o.status,
        }

    # ------------------------------------------------------------------
    # Discovery / reference tools
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the singleton desk operator identity, serial-state prefix, policy windows, and simulated today.

        Returns:
            Dictionary with profile, today, state, serial_prefix, policy_windows, and fee_schedule.
        """
        operator = None
        state = "NV"
        for claimant in self.config.claimants.values():
            if claimant.is_desk_operator:
                operator = claimant
                state = claimant.state or "NV"
        return {
            "profile": {
                "claimant_id": operator.claimant_id if operator else "cst_self",
                "legal_name": operator.legal_name if operator else "Desk Operator",
                "is_desk_operator": True,
                "holder_type": operator.holder_type if operator else "individual",
            },
            "today": self.config.today,
            "state": state,
            "serial_prefix": self._serial_prefix(state),
            "policy_windows": self._policy_windows(),
            "fee_schedule": self._fee_schedule(),
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Return controlled vocabularies and statutory constants keyed by table name.

        Args:
            table: Optional filter (claim_types, commodities, states, counties, mining_districts,
                   work_types, fee_schedule, acreage_limits, statuses, deadline_rules). If None, all.

        Returns:
            Dictionary with 'tables' keyed by table name.
        """
        valid_tables = [
            "claim_types", "commodities", "states", "counties", "mining_districts",
            "work_types", "fee_schedule", "acreage_limits", "statuses", "deadline_rules",
        ]
        result = {}
        if table == "fee_schedule":
            return {"tables": {"fee_schedule": self._fee_schedule()}}
        if table == "acreage_limits":
            caps = {}
            for ref in self._ref_rows():
                if ref.table == "claim_types":
                    caps[ref.code] = ref.attributes.get("acreage_cap")
            return {"tables": {"acreage_limits": caps}}
        if table == "deadline_rules":
            return {
                "tables": {
                    "deadline_rules": [
                        {"code": "location_blm_filing_days", "description": "Location must be filed with BLM within 90 days of county recording", "regulation": "43 CFR 3833.1"},
                        {"code": "new_claim_fee_months", "description": "First maintenance fee due within 3 months of location", "regulation": "43 CFR 3834.11(a)"},
                        {"code": "relinquishment_effective_days", "description": "Relinquishment effective 90 days after filing", "regulation": "43 CFR 3833.11"},
                        {"code": "assessment_year", "description": "Assessment year runs Sept 1 to following Aug 31", "regulation": "30 U.S.C. 39 / 43 CFR 3834.10"},
                    ]
                }
            }
        allowed = [t for t in valid_tables if table is None or t == table]
        for ref in self._ref_rows():
            if ref.table in allowed:
                result.setdefault(ref.table, []).append({
                    "code": ref.code,
                    "description": ref.description,
                    "attributes": ref.attributes,
                })
        return {"tables": result}

    @tool
    def list_claims(self, status: Optional[str] = None, state: Optional[str] = None,
                    active: Optional[bool] = None, due_before: Optional[str] = None,
                    overdue_only: bool = False) -> dict:
        """Discover claims with status, type, state, active flag, and obligation rollup.

        Args:
            status: Optional claim status filter.
            state: Optional state filter.
            active: Optional active-flag filter.
            due_before: Only claims with an obligation due before this date.
            overdue_only: Only claims with past-due obligations (default False).

        Returns:
            Dictionary with claims list, total, page, and limit.
        """
        today_days = self._date_to_days(self.config.today)
        result = []
        for claim_id in sorted(self.config.claims.keys()):
            claim = self.config.claims[claim_id]
            if status and claim.status != status:
                continue
            if state and claim.state != state:
                continue
            if active is not None and claim.active != active:
                continue
            obligations = [
                {
                    "obligation_id": o.obligation_id,
                    "assessment_year": o.assessment_year,
                    "due_date": o.due_date,
                    "satisfied": o.satisfied,
                    "status": o.status,
                }
                for o in self._obligations_for_claim(claim_id)
            ]
            include = True
            if due_before:
                include = any(not o["satisfied"] and o["due_date"] <= due_before for o in obligations)
            if include and overdue_only:
                include = any(not o["satisfied"] and self._date_to_days(o["due_date"]) < today_days for o in obligations)
            if not include:
                continue
            result.append({
                "claim_id": claim.claim_id,
                "serial_number": claim.serial_number,
                "status": claim.status,
                "claim_type": claim.claim_type,
                "state": claim.state,
                "active": claim.active,
                "obligations": obligations,
            })
        return {"claims": result, "total": len(result), "page": 1, "limit": 20}

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Read one claim aggregate with location, transfers, obligations, work, and events folded in.

        Args:
            claim_id: Claim key to read.

        Returns:
            The full claim aggregate.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}

        location_instruments = sorted(
            [i for i in self.config.location_instruments.values() if i.claim_id == claim_id],
            key=lambda i: i.instrument_id,
        )
        transfers = sorted(
            [t for t in self.config.transfer_records.values() if t.claim_id == claim_id],
            key=lambda t: t.transfer_id,
        )
        obligations = self._obligations_for_claim(claim_id)
        work_records = sorted(
            [w for w in self.config.assessment_work_records.values() if w.claim_id == claim_id],
            key=lambda w: w.work_id,
        )
        events = sorted(
            [e for e in self.config.claim_events.values() if e.claim_id == claim_id],
            key=lambda e: e.event_id,
        )

        if location_instruments:
            inst = location_instruments[-1]
            loc_recorded = inst.recorded_county
            loc_county_date = inst.recorded_county_date
            loc_filed = inst.filed_blm
            loc_filed_date = inst.filed_blm_date
        else:
            loc_recorded = claim.location_notice_filed_county
            loc_county_date = claim.county_recording_date
            loc_filed = claim.location_filed_blm
            loc_filed_date = claim.blm_filing_date

        location = {
            "recorded_county": loc_recorded,
            "county_recording_date": loc_county_date,
            "filed_blm": loc_filed,
            "serial_assigned": claim.serial_number is not None,
            "filed_blm_date": loc_filed_date,
        }

        def _transfer_out(t):
            return {
                "transfer_id": t.transfer_id,
                "claim_id": t.claim_id,
                "from_claimant_id": t.from_claimant_id,
                "to_claimant_id": t.to_claimant_id,
                "instrument_type": t.instrument_type,
                "date_of_transfer": t.date_of_transfer,
                "recorded_county": t.recorded_county,
                "county_recording_date": t.county_recording_date,
                "filed_blm": t.filed_blm,
                "filed_blm_date": t.filed_blm_date,
                "transfer_fee_paid": t.transfer_fee_paid,
                "status": t.status,
            }

        def _work_out(w):
            return {
                "work_id": w.work_id,
                "obligation_id": w.obligation_id,
                "claim_id": w.claim_id,
                "assessment_year": w.assessment_year,
                "work_type": w.work_type,
                "description": w.description,
                "work_value": w.work_value,
                "performed_date": w.performed_date,
                "filed_with_blm": w.filed_with_blm,
                "filed_date": w.filed_date,
                "verified": w.verified,
            }

        return {
            "claim_id": claim.claim_id,
            "serial_number": claim.serial_number,
            "claim_type": claim.claim_type,
            "commodity": claim.commodity,
            "location_name": claim.location_name,
            "location_date": claim.location_date,
            "state": claim.state,
            "county": claim.county,
            "mining_district": claim.mining_district,
            "legal_description": claim.legal_description,
            "survey_acres": claim.survey_acres,
            "claimant_id": claim.claimant_id,
            "status": claim.status,
            "active": claim.active,
            "assessment_year_current": claim.assessment_year_current,
            "reason_marked_abandoned": claim.reason_marked_abandoned,
            "location_notice_filed_county": claim.location_notice_filed_county,
            "county_recording_date": claim.county_recording_date,
            "location_filed_blm": claim.location_filed_blm,
            "blm_filing_date": claim.blm_filing_date,
            "location": location,
            "transfer_records": [_transfer_out(t) for t in transfers],
            "obligations": [self._obligation_out(o) for o in obligations],
            "work_records": [_work_out(w) for w in work_records],
            "events": [{"event_id": e.event_id, "type": e.type, "created_at": e.created_at, "payload_ref": e.payload_ref} for e in events],
        }

    @tool
    def list_claimants(self, holder_type: Optional[str] = None, is_desk_operator: Optional[bool] = None,
                       limit: int = 20) -> dict:
        """Discover counterparty holders for transfers.

        Args:
            holder_type: Optional holder type filter.
            is_desk_operator: Optional desk operator flag filter.
            limit: Maximum results (default 20).

        Returns:
            Dictionary with claimants list and total.
        """
        result = []
        for claimant_id in sorted(self.config.claimants.keys()):
            c = self.config.claimants[claimant_id]
            if holder_type and c.holder_type != holder_type:
                continue
            if is_desk_operator is not None and c.is_desk_operator != is_desk_operator:
                continue
            result.append({
                "claimant_id": c.claimant_id,
                "legal_name": c.legal_name,
                "holder_type": c.holder_type,
                "is_desk_operator": c.is_desk_operator,
                "claims_held_count": self._held_count(c),
                "liability_status": c.liability_status,
            })
        limited = result[:max(0, limit)] if limit is not None else result
        return {"claimants": limited, "total": len(result)}

    @tool
    def get_claimant(self, claimant_id: str) -> dict:
        """Read one claimant with their held claims.

        Args:
            claimant_id: Claimant key to read.

        Returns:
            Claimant aggregate including held claims.
        """
        c = self.config.claimants.get(claimant_id)
        if c is None:
            return {"error": f"claimant {claimant_id} not found"}
        held = []
        for claim_id in sorted(self.config.claims.keys()):
            claim = self.config.claims[claim_id]
            if claim.claimant_id == claimant_id:
                held.append({
                    "claim_id": claim.claim_id,
                    "serial_number": claim.serial_number,
                    "state": claim.state,
                    "status": claim.status,
                })
        return {
            "claimant_id": c.claimant_id,
            "legal_name": c.legal_name,
            "holder_type": c.holder_type,
            "mailing_address": c.mailing_address,
            "state": c.state,
            "contact_phone": c.contact_phone,
            "email": c.email,
            "is_desk_operator": c.is_desk_operator,
            "claims_held_count": self._held_count(c),
            "liability_status": c.liability_status,
            "held_claims": held,
        }

    # ------------------------------------------------------------------
    # Location & recording tools
    # ------------------------------------------------------------------

    def _acreage_cap(self, claim_type: str) -> float:
        for ref in self._ref_rows():
            if ref.table == "claim_types" and ref.code == claim_type:
                return ref.attributes.get("acreage_cap", 20.66)
        return 20.66

    @tool
    def locate_claim(self, claim_type: str, commodity: str, location_name: str, location_date: str,
                     state: str, county: str, mining_district: str, legal_description: str,
                     survey_acres: float, claimant_id: str) -> dict:
        """Create a location notice and put a new claim in 'located' state.

        Args:
            claim_type: lode, placer, mill_site, or tunnel_site.
            commodity: Mineral claimed; 'n/a' for mill_site.
            location_name: Claim name.
            location_date: Priority / location date (yyyy-mm-dd).
            state: State code.
            county: County name.
            mining_district: Mining district.
            legal_description: Metes & bounds description.
            survey_acres: Acreage; must respect caps.
            claimant_id: Holder; must exist.

        Returns:
            The created claim (status 'located').
        """
        valid_types = {"lode", "placer", "mill_site", "tunnel_site"}
        if claim_type not in valid_types:
            return {"error": f"invalid claim_type: {claim_type}"}
        if not location_name or not str(location_name).strip():
            return {"error": "location_name required"}
        if not legal_description or not str(legal_description).strip():
            return {"error": "legal_description required"}
        if claimant_id not in self.config.claimants:
            return {"error": f"claimant {claimant_id} not found"}
        if not self._is_valid_date(location_date):
            return {"error": f"invalid location_date: {location_date}"}
        y = self._parse_date(location_date)[0]

        commodities = {ref.code for ref in self._ref_rows() if ref.table == "commodities"}
        if claim_type == "mill_site":
            if commodity != "n/a":
                return {"error": "mill_site commodity must be 'n/a'"}
        else:
            if commodity not in commodities:
                return {"error": f"invalid commodity: {commodity}"}
        if not any(ref.table == "states" and ref.code == state for ref in self._ref_rows()):
            return {"error": f"invalid state: {state}"}
        if not any(ref.table == "counties" and ref.code == county for ref in self._ref_rows()):
            return {"error": f"invalid county: {county}"}
        if not any(ref.table == "mining_districts" and ref.code == mining_district for ref in self._ref_rows()):
            return {"error": f"invalid mining_district: {mining_district}"}

        cap = self._acreage_cap(claim_type)
        if survey_acres > cap:
            return {"error": f"survey_acres exceeds cap for claim_type {claim_type}: {cap}"}

        claim_id = self._next_claim_id()
        self.config.claims[claim_id] = Claim(
            claim_id=claim_id,
            serial_number=None,
            claim_type=claim_type,
            commodity=commodity,
            location_name=location_name,
            location_date=location_date,
            state=state,
            county=county,
            mining_district=mining_district,
            legal_description=legal_description,
            survey_acres=survey_acres,
            claimant_id=claimant_id,
            status="located",
            active=False,
            assessment_year_current=y,
            reason_marked_abandoned=None,
        )
        instrument_type = "mill_site_location_notice" if claim_type == "mill_site" else (
            "location_certificate" if claim_type in ("placer", "tunnel_site") else "notice_of_location"
        )
        instrument_id = self._next_instrument_id()
        self.config.location_instruments[instrument_id] = LocationInstrument(
            instrument_id=instrument_id,
            claim_id=claim_id,
            instrument_type=instrument_type,
            prepared_date=location_date,
            signed_by=self.config.claimants[claimant_id].legal_name,
            recorded_county=False,
            filed_blm=False,
        )
        self._recompute_claim_counts()
        self._record_event(claim_id, "claim_located", {"claim_id": claim_id, "location_date": location_date})
        return {
            "claim_id": claim_id,
            "serial_number": None,
            "claim_type": claim_type,
            "commodity": commodity,
            "location_name": location_name,
            "location_date": location_date,
            "state": state,
            "county": county,
            "mining_district": mining_district,
            "legal_description": legal_description,
            "survey_acres": survey_acres,
            "claimant_id": claimant_id,
            "status": "located",
            "active": False,
            "assessment_year_current": y,
            "location_notice_filed_county": False,
            "county_recording_date": None,
            "location_filed_blm": False,
            "blm_filing_date": None,
        }

    @tool
    def record_location_county(self, claim_id: str) -> dict:
        """Record the location notice with the county recorder.

        Args:
            claim_id: Claim to record.

        Returns:
            Updated claim summary.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}
        if claim.status != "located":
            return {"error": "claim not in 'located' state"}
        claim.location_notice_filed_county = True
        claim.county_recording_date = self.config.today
        claim.status = "recorded_county"
        for inst in self.config.location_instruments.values():
            if inst.claim_id == claim_id:
                inst.recorded_county = True
                inst.recorded_county_date = self.config.today
        self._record_event(claim_id, "recorded_county", {"claim_id": claim_id, "date": self.config.today})
        return {
            "claim_id": claim_id,
            "status": "recorded_county",
            "location_notice_filed_county": True,
            "county_recording_date": self.config.today,
        }

    @tool
    def file_location_with_blm(self, claim_id: str) -> dict:
        """File the location certificate with BLM, assign the serial, and advance to 'active'.

        Args:
            claim_id: Claim to file.

        Returns:
            Updated claim summary with fees charged, or closed status if over 90-day window.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}
        if claim.status != "recorded_county":
            return {"error": "claim not in 'recorded_county' state"}

        days_since_county = self._days_between(claim.county_recording_date, self.config.today)
        window = self._policy_windows()["location_blm_filing_days"]
        if days_since_county > window:
            claim.status = "closed"
            claim.active = False
            claim.reason_marked_abandoned = "not filed with BLM within 90 days"
            self._record_event(claim_id, "claim_abandoned", {
                "reason": claim.reason_marked_abandoned,
                "days_since_county": days_since_county,
            })
            self._recompute_claim_counts()
            return {
                "claim_id": claim_id,
                "serial_number": None,
                "status": "closed",
                "active": False,
                "reason_marked_abandoned": claim.reason_marked_abandoned,
            }

        serial = self._next_serial(claim.state)
        claim.serial_number = serial
        claim.location_filed_blm = True
        claim.blm_filing_date = self.config.today
        claim.status = "active"
        claim.active = True

        for inst in self.config.location_instruments.values():
            if inst.claim_id == claim_id:
                inst.filed_blm = True
                inst.filed_blm_date = self.config.today

        self._recompute_claim_counts()
        self._record_event(claim_id, "filed_blm", {"claim_id": claim_id, "serial_number": serial, "date": self.config.today})
        fees = self._fee_schedule()
        return {
            "claim_id": claim_id,
            "serial_number": serial,
            "status": "active",
            "active": True,
            "location_filed_blm": True,
            "blm_filing_date": self.config.today,
            "fees_charged": {
                "location_fee": fees["location_fee"],
                "processing_fee": fees["processing_fee"],
            },
        }

    # ------------------------------------------------------------------
    # Maintenance tools
    # ------------------------------------------------------------------

    @tool
    def compute_maintenance_obligation(self, claim_id: str, assessment_year: int) -> dict:
        """Create or refresh the per-claim obligation for an assessment year.

        Args:
            claim_id: Claim to compute obligation for.
            assessment_year: Assessment year (e.g. 2025).

        Returns:
            The obligation with method, fee_due, due_date, and required work amount.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}
        if not claim.active:
            return {"error": "claim is not active"}
        if assessment_year < 2000:
            return {"error": f"invalid assessment_year: {assessment_year}"}

        holder_claims = self._claimant_active_count_in_state(claim.claimant_id, claim.state)
        fee = self._fee_schedule()["maintenance_fee"]
        work_min = self._fee_schedule()["assessment_work_min"]
        due_date = f"{assessment_year}-09-01"

        existing = self._obligation_by_year(claim_id, assessment_year)
        if existing:
            # Once created, an obligation's path is snapshotted (G7): the method is never
            # silently flipped even if the holder's in-state claim count has since changed.
            # Only a newly computed obligation for a different year reflects the flip,
            # so recompute the current advisory method but keep the stored choice.
            holder_claims = existing.holder_claims_in_state
            if existing.method == "maintenance_fee":
                method = "maintenance_fee"
                fee_due = float(existing.fee_due)
                work_required = 0.0
            else:
                method = "small_miner_waiver"
                fee_due = 0.0
                work_required = work_min
            obligation = existing
        else:
            if holder_claims <= 10:
                method = "small_miner_waiver"
                fee_due = 0.0
                work_required = work_min
            else:
                method = "maintenance_fee"
                fee_due = float(fee)
                work_required = 0.0

            obligation_id = self._next_obligation_id()
            obligation = MaintenanceObligation(
                obligation_id=obligation_id,
                claim_id=claim_id,
                assessment_year=assessment_year,
                due_date=due_date,
                holder_claims_in_state=holder_claims,
                method=method,
                fee_due=fee_due,
                status="open",
            )
            self.config.maintenance_obligations[obligation_id] = obligation

        return {
            "obligation_id": obligation.obligation_id,
            "claim_id": claim_id,
            "assessment_year": assessment_year,
            "due_date": due_date,
            "method": method,
            "fee_due": fee_due,
            "work_required": work_required,
            "status": obligation.status,
        }

    @tool
    def pay_annual_maintenance_fee(self, obligation_id: str, payment_amount: float) -> dict:
        """Pay the maintenance fee for an obligation, satisfying it for the assessment year.

        Args:
            obligation_id: Obligation to pay.
            payment_amount: Amount paid; must equal fee_due.

        Returns:
            Updated obligation.
        """
        ob = self.config.maintenance_obligations.get(obligation_id)
        if ob is None:
            return {"error": f"obligation {obligation_id} not found"}
        if ob.method != "maintenance_fee":
            return {"error": "obligation method is small_miner_waiver; cannot pay fee"}
        if ob.satisfied:
            return self._obligation_out(ob)
        if payment_amount != ob.fee_due:
            return {"error": f"payment_amount {payment_amount} does not equal fee_due {ob.fee_due}"}

        was_late = self._is_overdue(ob)
        ob.fee_paid = True
        ob.fee_paid_date = self.config.today
        ob.receipt_number = self._next_receipt()
        ob.satisfied = True
        ob.status = "cured" if was_late else "satisfied"
        self._record_event(ob.claim_id, "maintenance_fee_paid", {
            "obligation_id": obligation_id, "receipt": ob.receipt_number, "date": self.config.today,
        })
        return self._obligation_out(ob)

    @tool
    def file_small_miner_waiver(self, obligation_id: str) -> dict:
        """Elect the small-miner assessment-work path for an obligation.

        Args:
            obligation_id: Obligation to file waiver for.

        Returns:
            Updated obligation with required work amount.
        """
        ob = self.config.maintenance_obligations.get(obligation_id)
        if ob is None:
            return {"error": f"obligation {obligation_id} not found"}
        if ob.method != "small_miner_waiver":
            return {"error": "obligation method is maintenance_fee; waiver not applicable"}
        work_min = self._fee_schedule()["assessment_work_min"]
        if ob.waiver_filed:
            return {
                "obligation_id": obligation_id,
                "waiver_filed": True,
                "waiver_filed_date": ob.waiver_filed_date,
                "method": ob.method,
                "work_required": work_min,
                "status": ob.status,
            }
        ob.waiver_filed = True
        ob.waiver_filed_date = self.config.today
        self._record_event(ob.claim_id, "small_miner_waiver_filed", {
            "obligation_id": obligation_id, "work_required": work_min, "date": self.config.today,
        })
        return {
            "obligation_id": obligation_id,
            "waiver_filed": True,
            "waiver_filed_date": self.config.today,
            "method": ob.method,
            "work_required": work_min,
            "status": ob.status,
        }

    @tool
    def record_assessment_work(self, obligation_id: str, work_type: str, description: str,
                               work_value: float, performed_date: str) -> dict:
        """Record proof-of-labor meeting the minimum value within the assessment year.

        Args:
            obligation_id: Obligation to record work against.
            work_type: labor, improvements, or monetary_equivalent.
            description: Description of work.
            work_value: Dollar value of work.
            performed_date: Date work performed (must be within assessment year).

        Returns:
            Work record and updated obligation.
        """
        ob = self.config.maintenance_obligations.get(obligation_id)
        if ob is None:
            return {"error": f"obligation {obligation_id} not found"}
        if ob.method != "small_miner_waiver":
            return {"error": "obligation method is maintenance_fee; waiver not applicable"}
        if not ob.waiver_filed:
            return {"error": "waiver not filed for this obligation"}
        if work_type not in {"labor", "improvements", "monetary_equivalent"}:
            return {"error": f"invalid work_type: {work_type}"}
        if not description or not str(description).strip():
            return {"error": "description required"}
        if work_value < 0:
            return {"error": "work_value must be non-negative"}
        if not self._is_valid_date(performed_date):
            return {"error": f"invalid performed_date: {performed_date}"}

        start, end = self._assessment_year_window(ob.assessment_year)
        if not self._is_within(performed_date, start, end):
            return {"error": f"performed_date {performed_date} outside assessment year {ob.assessment_year} ({start} to {end})"}

        work_min = self._fee_schedule()["assessment_work_min"]
        new_total = ob.assessment_work_value + work_value
        work_id = self._next_work_id()
        self.config.assessment_work_records[work_id] = AssessmentWorkRecord(
            work_id=work_id,
            obligation_id=obligation_id,
            claim_id=ob.claim_id,
            assessment_year=ob.assessment_year,
            work_type=work_type,
            description=description,
            work_value=work_value,
            performed_date=performed_date,
            filed_with_blm=True,
            filed_date=performed_date,
            verified=True,
        )
        ob.assessment_work_value = new_total

        was_late = self._is_overdue(ob)
        if new_total >= work_min:
            ob.assessment_complete = True
            ob.assessment_complete_date = self.config.today
            ob.satisfied = True
            ob.status = "cured" if was_late else "satisfied"

        self._record_event(ob.claim_id, "assessment_work_recorded", {
            "work_id": work_id, "obligation_id": obligation_id, "work_value": work_value, "total": ob.assessment_work_value,
        })
        return {
            "work_id": work_id,
            "obligation_id": obligation_id,
            "work_type": work_type,
            "work_value": work_value,
            "performed_date": performed_date,
            "verified": True,
            "obligation": {
                "assessment_work_value": ob.assessment_work_value,
                "assessment_complete": ob.assessment_complete,
                "satisfied": ob.satisfied,
                "status": ob.status,
            },
        }

    # ------------------------------------------------------------------
    # Ownership / termination tools
    # ------------------------------------------------------------------

    @tool
    def record_transfer(self, claim_id: str, from_claimant_id: str, to_claimant_id: str,
                        instrument_type: str, date_of_transfer: str) -> dict:
        """Record a deed/quitclaim with county and file with BLM, moving ownership.

        Args:
            claim_id: Claim to transfer.
            from_claimant_id: Current holder; must match claim.claimant_id.
            to_claimant_id: New holder; must exist.
            instrument_type: deed, quitclaim, certificate_of_location_transfer, notice_of_intent.
            date_of_transfer: Date of transfer.

        Returns:
            The created TransferRecord.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}
        if not claim.active:
            return {"error": "claim is not active"}
        if claim.claimant_id != from_claimant_id:
            return {"error": "from_claimant_id does not match current holder"}
        if to_claimant_id not in self.config.claimants:
            return {"error": f"to_claimant_id {to_claimant_id} not found"}
        if instrument_type not in {"deed", "quitclaim", "certificate_of_location_transfer", "notice_of_intent"}:
            return {"error": f"invalid instrument_type: {instrument_type}"}
        if not self._is_valid_date(date_of_transfer):
            return {"error": f"invalid date_of_transfer: {date_of_transfer}"}

        transfer_id = self._next_transfer_id()
        self.config.transfer_records[transfer_id] = TransferRecord(
            transfer_id=transfer_id,
            claim_id=claim_id,
            from_claimant_id=from_claimant_id,
            to_claimant_id=to_claimant_id,
            instrument_type=instrument_type,
            date_of_transfer=date_of_transfer,
            recorded_county=True,
            county_recording_date=self.config.today,
            filed_blm=True,
            filed_blm_date=self.config.today,
            transfer_fee_paid=True,
            status="completed",
        )
        claim.claimant_id = to_claimant_id
        self._recompute_claim_counts()
        self._record_event(claim_id, "claim_transferred", {
            "transfer_id": transfer_id, "from": from_claimant_id, "to": to_claimant_id, "date": self.config.today,
        })
        return {
            "transfer_id": transfer_id,
            "claim_id": claim_id,
            "from_claimant_id": from_claimant_id,
            "to_claimant_id": to_claimant_id,
            "instrument_type": instrument_type,
            "date_of_transfer": date_of_transfer,
            "recorded_county": True,
            "county_recording_date": self.config.today,
            "filed_blm": True,
            "filed_blm_date": self.config.today,
            "transfer_fee_paid": True,
            "status": "completed",
            "transfer_fee": self._fee_schedule()["transfer_fee"],
        }

    @tool
    def relinquish_claim(self, claim_id: str) -> dict:
        """File an FLPMA relinquishment, computing effective date and whether next year's fee is due.

        Args:
            claim_id: Claim to relinquish.

        Returns:
            Relinquishment record and updated claim.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": f"claim {claim_id} not found"}
        if not claim.active:
            return {"error": "claim is not active"}

        filed_date = self.config.today
        effective_days = self._policy_windows()["relinquishment_effective_days"]
        effective_date = self._add_days(filed_date, effective_days)

        today_days = self._date_to_days(self.config.today)
        y = self._parse_date(self.config.today)[0]
        sept = f"{y}-09-01"
        while self._date_to_days(sept) < today_days:
            y += 1
            sept = f"{y}-09-01"
        next_fee_still_due = self._date_to_days(effective_date) > self._date_to_days(sept)

        rel_id = self._next_relinquishment_id()
        self.config.relinquishments[rel_id] = Relinquishment(
            relinquishment_id=rel_id,
            claim_id=claim_id,
            claimant_id=claim.claimant_id,
            noticed_date=self.config.today,
            recorded_county=True,
            filed_blm=True,
            filed_date=self.config.today,
            effective_date=effective_date,
            next_fee_still_due=next_fee_still_due,
        )
        claim.status = "closed"
        claim.active = False
        self._recompute_claim_counts()
        self._record_event(claim_id, "claim_relinquished", {
            "relinquishment_id": rel_id, "effective_date": effective_date, "date": self.config.today,
        })
        return {
            "relinquishment_id": rel_id,
            "claim_id": claim_id,
            "claimant_id": self.config.relinquishments[rel_id].claimant_id,
            "noticed_date": self.config.today,
            "recorded_county": True,
            "filed_blm": True,
            "filed_date": self.config.today,
            "effective_date": effective_date,
            "next_fee_still_due": next_fee_still_due,
            "claim": {
                "claim_id": claim_id,
                "status": "closed",
                "active": False,
            },
        }

    # ------------------------------------------------------------------
    # Read-back / audit tools
    # ------------------------------------------------------------------

    @tool
    def list_deadlines(self, category: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Produce the dated obligation inventory over all statutory clocks.

        Args:
            category: Optional deadline category filter.
            status: Optional status filter (open, due, late, satisfied, closed).

        Returns:
            Deadlines list and total.
        """
        deadlines = []
        fee = self._fee_schedule()
        _dl = {"n": 0}

        def local_id():
            _dl["n"] += 1
            return f"dl_{_dl['n']:03d}"

        for claim_id in sorted(self.config.claims.keys()):
            claim = self.config.claims[claim_id]

            # 1. Location-filing 90-day window from county recording
            if claim.status in ("recorded_county", "active") and not claim.location_filed_blm and claim.county_recording_date:
                basis = claim.county_recording_date
                due = self._add_days(basis, self._policy_windows()["location_blm_filing_days"])
                days_rem = self._days_between(self.config.today, due)
                if claim.reason_marked_abandoned == "not filed with BLM within 90 days":
                    dl_status = "late"
                elif days_rem < 0:
                    dl_status = "late"
                elif days_rem == 0:
                    dl_status = "due"
                else:
                    dl_status = "open"
                deadlines.append({
                    "deadline_id": local_id(),
                    "category": "location_filing",
                    "entity_ref": claim_id,
                    "obligation": "File location certificate with BLM within 90 days of county recording",
                    "regulation": "43 CFR 3833.1",
                    "basis_field": "county_recording_date",
                    "basis_date": basis,
                    "due_date": due,
                    "days_remaining": days_rem,
                    "status": dl_status,
                    "consequence": "Claim deemed abandoned and void if not filed in time",
                })

            # 2. New-claim first maintenance fee within 3 months of location
            if claim.active:
                new_claim_due = self._add_months(claim.location_date, self._policy_windows()["new_claim_fee_months"])
                days_rem = self._days_between(self.config.today, new_claim_due)
                ob = self._obligation_by_year(claim_id, claim.assessment_year_current)
                satisfied = bool(ob and ob.satisfied)
                if satisfied:
                    dl_status = "satisfied"
                elif days_rem < 0:
                    dl_status = "late"
                elif days_rem == 0:
                    dl_status = "due"
                else:
                    dl_status = "open"
                deadlines.append({
                    "deadline_id": local_id(),
                    "category": "new_claim_fee",
                    "entity_ref": claim_id,
                    "obligation": "First maintenance fee due within 3 months of location",
                    "regulation": "43 CFR 3834.11(a)",
                    "basis_field": "location_date",
                    "basis_date": claim.location_date,
                    "due_date": new_claim_due,
                    "days_remaining": days_rem,
                    "status": dl_status,
                    "consequence": "Claim deemed abandoned and void if first fee not paid in time",
                })

            # 3. Maintenance obligations (Sept 1)
            for o in self._obligations_for_claim(claim_id):
                days_rem = self._days_between(self.config.today, o.due_date)
                if o.satisfied:
                    dl_status = "satisfied"
                elif days_rem < 0:
                    dl_status = "late"
                elif days_rem == 0:
                    dl_status = "due"
                else:
                    dl_status = "open"
                obligation_desc = (
                    f"Annual maintenance fee ${int(fee['maintenance_fee'])} (or small-miner waiver + ${int(fee['assessment_work_min'])} work) due"
                )
                deadlines.append({
                    "deadline_id": local_id(),
                    "category": "maintenance_fee",
                    "entity_ref": claim_id,
                    "obligation": obligation_desc,
                    "regulation": "43 CFR 3834.11 / 3835.4",
                    "basis_field": "assessment_year",
                    "basis_date": o.due_date,
                    "due_date": o.due_date,
                    "days_remaining": days_rem,
                    "status": dl_status,
                    "consequence": "Claim deemed abandoned and void on nonpayment",
                })

            # 4. Transfer fee / recording
            for t in sorted([t for t in self.config.transfer_records.values() if t.claim_id == claim_id], key=lambda t: t.transfer_id):
                deadlines.append({
                    "deadline_id": local_id(),
                    "category": "transfer_fee",
                    "entity_ref": claim_id,
                    "obligation": "Transfer recorded at county and filed with BLM with transfer fee",
                    "regulation": "43 CFR 3833.4",
                    "basis_field": "date_of_transfer",
                    "basis_date": t.date_of_transfer,
                    "due_date": t.date_of_transfer,
                    "days_remaining": self._days_between(self.config.today, t.date_of_transfer),
                    "status": "satisfied" if t.status == "completed" else "open",
                    "consequence": "Transfer incomplete / not recorded",
                })

            # 5. Relinquishment effective dates
            for r in sorted([r for r in self.config.relinquishments.values() if r.claim_id == claim_id], key=lambda r: r.relinquishment_id):
                days_rem = self._days_between(self.config.today, r.effective_date)
                if days_rem < 0:
                    dl_status = "closed"
                elif days_rem == 0:
                    dl_status = "due"
                else:
                    dl_status = "open"
                deadlines.append({
                    "deadline_id": local_id(),
                    "category": "relinquishment",
                    "entity_ref": claim_id,
                    "obligation": "Relinquishment effective 90 days after filing",
                    "regulation": "43 CFR 3833.11",
                    "basis_field": "filed_date",
                    "basis_date": r.filed_date,
                    "due_date": r.effective_date,
                    "days_remaining": days_rem,
                    "status": dl_status,
                    "consequence": "Next year's fee may remain due if not effective by Sept 1",
                })

        if category:
            deadlines = [d for d in deadlines if d["category"] == category]
        if status:
            deadlines = [d for d in deadlines if d["status"] == status]
        deadlines.sort(key=lambda d: d["days_remaining"])
        return {"deadlines": deadlines, "total": len(deadlines)}

    @tool
    def check_compliance(self, claim_id: Optional[str] = None) -> dict:
        """Audit one claim or the whole ledger for compliance.

        Args:
            claim_id: Optional: audit a single claim; if None, audit all.

        Returns:
            A list of per-claim compliance results (or a single result when claim_id given).
        """
        if claim_id is not None:
            if claim_id not in self.config.claims:
                return {"error": f"claim {claim_id} not found"}
            ids = [claim_id]
        else:
            ids = sorted(self.config.claims.keys())

        results = []
        for cid in ids:
            claim = self.config.claims[cid]
            violations = []
            warnings = []
            open_obligations = 0
            today_days = self._date_to_days(self.config.today)

            # 1. location_filed_blm_within_90_days
            if claim.county_recording_date and not claim.location_filed_blm:
                if claim.reason_marked_abandoned == "not filed with BLM within 90 days":
                    violations.append({
                        "rule": "location_filed_blm_within_90_days",
                        "state": "breached",
                        "detail": "not filed with BLM within 90 days of county recording",
                    })
                else:
                    due = self._add_days(claim.county_recording_date, self._policy_windows()["location_blm_filing_days"])
                    if self._date_to_days(due) < today_days:
                        violations.append({
                            "rule": "location_filed_blm_within_90_days",
                            "state": "breached",
                            "detail": "not filed with BLM within 90 days of county recording",
                        })
                    else:
                        warnings.append({
                            "rule": "location_filed_blm_within_90_days",
                            "detail": f"must file with BLM by {due}",
                        })

            # 2. new_claim_fee_within_3_months
            if claim.active:
                new_claim_due = self._add_months(claim.location_date, self._policy_windows()["new_claim_fee_months"])
                ob = self._obligation_by_year(cid, claim.assessment_year_current)
                satisfied = bool(ob and ob.satisfied)
                if self._date_to_days(new_claim_due) < today_days and not satisfied:
                    violations.append({
                        "rule": "new_claim_fee_within_3_months",
                        "state": "breached",
                        "detail": f"first maintenance fee was due {new_claim_due} and remains unpaid",
                    })
                elif not satisfied:
                    warnings.append({
                        "rule": "new_claim_fee_within_3_months",
                        "detail": f"first maintenance fee due {new_claim_due}",
                    })

            # 3. maintenance_obligation_satisfied_by_due_date
            for o in self._obligations_for_claim(cid):
                if not o.satisfied:
                    open_obligations += 1
                if self._is_overdue(o):
                    violations.append({
                        "rule": "maintenance_obligation_satisfied_by_due_date",
                        "state": "breached",
                        "detail": f"assessment year {o.assessment_year} obligation (due {o.due_date}) not satisfied",
                    })
                elif not o.satisfied:
                    remaining = self._days_between(self.config.today, o.due_date)
                    if remaining == 0:
                        warnings.append({
                            "rule": "maintenance_obligation_satisfied_by_due_date",
                            "detail": f"obligation due today {o.due_date}",
                        })
                    elif 0 < remaining <= 30:
                        warnings.append({
                            "rule": "maintenance_obligation_satisfied_by_due_date",
                            "detail": f"obligation due {o.due_date} within 30 days",
                        })

            # 4. transfer_recorded_county_and_filed_blm
            for t in self.config.transfer_records.values():
                if t.claim_id == cid and not (t.recorded_county and t.filed_blm):
                    violations.append({
                        "rule": "transfer_recorded_county_and_filed_blm",
                        "state": "breached",
                        "detail": f"transfer {t.transfer_id} not recorded/filed",
                    })

            # 5. survey_acres within caps
            cap = self._acreage_cap(claim.claim_type)
            if claim.survey_acres > cap:
                violations.append({
                    "rule": "survey_acres_cap",
                    "state": "breached",
                    "detail": f"survey_acres {claim.survey_acres} exceeds cap {cap} for {claim.claim_type}",
                })

            # 6. assessment_work_value meets minimum
            for o in self._obligations_for_claim(cid):
                if o.method == "small_miner_waiver" and not o.assessment_complete:
                    remaining_needed = self._fee_schedule()["assessment_work_min"] - o.assessment_work_value
                    warnings.append({
                        "rule": "assessment_work_value_meets_minimum",
                        "detail": f"assessment work incomplete for year {o.assessment_year}; need ${remaining_needed:.2f} more",
                    })

            if violations:
                verdict = "violations"
            elif warnings:
                verdict = "warnings"
            else:
                verdict = "compliant"

            results.append({
                "claim_id": cid,
                "violations": violations,
                "warnings": warnings,
                "open_obligations": open_obligations,
                "verdict": verdict,
            })

        return results[0] if claim_id is not None else {"results": results}


TOOL_CLASS = MiningClaimsDesk