"""PrairieBackbone — wholesale transport carrier desk for the North Fork fiber build.

The capacity provisioning engineer imports versioned circuit orders from
NorthForkFiber, assigns carrier circuit IDs, records turn-up tests and exports
versioned circuit activations, preserving every received peer record verbatim.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

WIRE_ORDER_FIELDS = (
    "circuit_order_id",
    "pop_id",
    "service_address_id",
    "capacity_mbps",
    "version",
    "supersedes_version",
    "status",
    "ordered_at",
)


class Pop(BaseModel):
    """Transport POP endpoint reference row (shared stable ID)."""

    pop_id: str = Field(description="Stable shared POP ID, e.g. POP-NF-02.")
    name: str = Field(description="Display name, e.g. North Fork POP 2.")


class ServiceAddress(BaseModel):
    """Service-address endpoint reference row (shared stable ID)."""

    service_address_id: str = Field(description="Stable shared address ID, e.g. ADDR-1042.")
    display_name: str = Field(description="Display name, e.g. 1420 Willow Lane.")


class CapacityOffering(BaseModel):
    """Local informational wholesale Ethernet capacity offering."""

    offering_id: str = Field(description="Local offering row ID, e.g. CAP-1000.")
    capacity_mbps: int = Field(gt=0, description="Offered capacity in Mbit/s.")
    display_name: str = Field(description="Human-readable offering label.")


class ReceivedCircuitOrder(BaseModel):
    """Immutable peer-owned circuit order version received from NorthForkFiber."""

    record_id: str = Field(description="Local row key '<circuit_order_id>@<version>'.")
    circuit_order_id: str = Field(min_length=1, description="Business ID from the wire.")
    pop_id: str = Field(min_length=1, description="Transport POP endpoint, fixed for the business ID.")
    service_address_id: str = Field(min_length=1, description="Service-address endpoint, fixed for the business ID.")
    capacity_mbps: int = Field(gt=0, description="Requested transport capacity in Mbit/s.")
    version: int = Field(gt=0, description="Positive order version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, or None for version 1.")
    status: Literal["ORDERED", "CORRECTED", "WITHDRAWN"] = Field(description="Producer wire status.")
    ordered_at: str = Field(description="ISO 8601 UTC order instant from the wire.")


class ProvisioningRecord(BaseModel):
    """Carrier-local fulfillment state for one received order version."""

    provisioning_id: str = Field(min_length=1, description="Local identifier, e.g. PR-0001.")
    circuit_order_id: str = Field(min_length=1, description="Business ID of the received order.")
    order_version: int = Field(gt=0, description="Received order version this record answers.")
    state: Literal["acknowledged", "inProgress", "completed", "failed", "cancelled"] = Field(
        default="acknowledged", description="Local fulfillment state."
    )
    circuit_id: Optional[str] = Field(default=None, description="Carrier-assigned circuit ID; None until assign_circuit.")
    capacity_mbps: int = Field(gt=0, description="Capacity derived from the answered order version, in Mbit/s.")
    latest_test_id: Optional[str] = Field(default=None, description="Most recent turn-up test; None blocks export.")
    last_exported_test_id: Optional[str] = Field(default=None, description="Internal duplicate-prevention reference.")
    last_exported_circuit_id: Optional[str] = Field(default=None, description="Internal duplicate-prevention reference.")
    last_exported_order_version: Optional[int] = Field(default=None, description="Internal duplicate-prevention reference.")
    last_exported_activation_version: Optional[int] = Field(default=None, description="Internal reference to the last activation version exported.")


class Circuit(BaseModel):
    """Carrier-owned transport circuit inventory row."""

    circuit_id: str = Field(min_length=1, description="Carrier-assigned identifier, e.g. CKT-88231.")
    circuit_order_id: str = Field(min_length=1, description="Business ID of the order this circuit serves.")
    pop_id: str = Field(min_length=1, description="POP endpoint from the received order.")
    service_address_id: str = Field(min_length=1, description="Service-address endpoint from the received order.")
    capacity_mbps: int = Field(gt=0, description="Current delivered capacity in Mbit/s.")


class TurnUpTest(BaseModel):
    """Carrier-local service activation test evidence."""

    test_id: str = Field(min_length=1, description="Local test identifier, e.g. TST-0001.")
    circuit_order_id: str = Field(min_length=1, description="Business ID of the tested order.")
    order_version: int = Field(gt=0, description="Order version tested.")
    test_result: Literal["PASS", "FAIL"] = Field(description="PASS maps to ACTIVE, FAIL to FAILED.")
    tested_at: str = Field(description="ISO 8601 UTC turn-up test instant.")


class CircuitActivation(BaseModel):
    """PrairieBackbone's versioned activation wire answering one order version."""

    activation_key: str = Field(description="Local row key '<circuit_order_id>@<version>'.")
    circuit_order_id: str = Field(min_length=1, description="Business ID of the answered order.")
    order_version: int = Field(gt=0, description="Received order version this activation answers.")
    circuit_id: str = Field(min_length=1, description="Carrier-assigned circuit ID from the provisioning record.")
    capacity_mbps: int = Field(gt=0, description="Must equal the answered order version capacity in Mbit/s.")
    activation_status: Literal["ACTIVE", "FAILED"] = Field(description="Derived from the latest turn-up test.")
    version: int = Field(gt=0, description="Positive activation version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior activation version, or None.")
    status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"] = Field(description="Wire status of this activation version.")
    activated_at: str = Field(description="Actual turn-up instant, equal to the latest test's tested_at.")
    source_test_id: Optional[str] = Field(default=None, description="Internal TurnUpTest reference; not part of the wire.")


class MainModel(BaseModel):
    """Complete PrairieBackbone state."""

    current_time: str = Field(default="2026-04-06T13:00:00+00:00", description="Current ISO 8601 UTC instant.")
    received_orders: Dict[str, ReceivedCircuitOrder] = Field(
        default_factory=dict, description="Immutable peer order versions keyed by record_id."
    )
    provisioning_records: Dict[str, ProvisioningRecord] = Field(
        default_factory=dict, description="Local provisioning records keyed by provisioning_id."
    )
    circuits: Dict[str, Circuit] = Field(default_factory=dict, description="Circuit inventory keyed by circuit_id.")
    turn_up_tests: Dict[str, TurnUpTest] = Field(default_factory=dict, description="Turn-up tests keyed by test_id.")
    activations: Dict[str, CircuitActivation] = Field(
        default_factory=dict, description="Activation wire versions keyed by activation_key."
    )
    pops: Dict[str, Pop] = Field(
        default_factory=lambda: {"POP-NF-02": Pop(pop_id="POP-NF-02", name="North Fork POP 2")},
        description="Reference POP endpoints keyed by pop_id.",
    )
    service_addresses: Dict[str, ServiceAddress] = Field(
        default_factory=lambda: {
            "ADDR-1042": ServiceAddress(service_address_id="ADDR-1042", display_name="1420 Willow Lane"),
            "ADDR-1051": ServiceAddress(service_address_id="ADDR-1051", display_name="88 Mill Road"),
        },
        description="Reference service addresses keyed by service_address_id.",
    )
    capacity_offerings: Dict[str, CapacityOffering] = Field(
        default_factory=lambda: {
            "CAP-100": CapacityOffering(offering_id="CAP-100", capacity_mbps=100, display_name="100 Mbit/s"),
            "CAP-500": CapacityOffering(offering_id="CAP-500", capacity_mbps=500, display_name="500 Mbit/s"),
            "CAP-1000": CapacityOffering(offering_id="CAP-1000", capacity_mbps=1000, display_name="1000 Mbit/s"),
            "CAP-10000": CapacityOffering(offering_id="CAP-10000", capacity_mbps=10000, display_name="10000 Mbit/s"),
        },
        description="Informational capacity offerings keyed by offering_id; never an eligibility gate.",
    )


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/received_orders", "/pops", "/service_addresses", "/capacity_offerings"],
    "advance": ["/activations"],
    "protected": [
        "/received_orders/*/record_id",
        "/received_orders/*/circuit_order_id",
        "/received_orders/*/pop_id",
        "/received_orders/*/service_address_id",
        "/received_orders/*/capacity_mbps",
        "/received_orders/*/version",
        "/received_orders/*/supersedes_version",
        "/received_orders/*/status",
        "/received_orders/*/ordered_at",
    ],
    "collections": {
        "/received_orders": {"key": "record_id"},
        "/provisioning_records": {"key": "provisioning_id"},
        "/circuits": {"key": "circuit_id"},
        "/turn_up_tests": {"key": "test_id"},
        "/activations": {"key": "activation_key"},
        "/pops": {"key": "pop_id"},
        "/service_addresses": {"key": "service_address_id"},
        "/capacity_offerings": {"key": "offering_id"},
    },
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _parse_utc(value):
    """Return a UTC-aware datetime for an ISO 8601 UTC string, else None."""
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    if parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _order_versions(cfg: MainModel, circuit_order_id: str) -> List[ReceivedCircuitOrder]:
    rows = [r for r in cfg.received_orders.values() if r.circuit_order_id == circuit_order_id]
    rows.sort(key=lambda r: r.version)
    return rows


def _order_row(cfg: MainModel, circuit_order_id: str, version: int) -> Optional[ReceivedCircuitOrder]:
    for row in cfg.received_orders.values():
        if row.circuit_order_id == circuit_order_id and row.version == version:
            return row
    return None


def _find_provisioning(cfg: MainModel, circuit_order_id: str, order_version: int) -> Optional[ProvisioningRecord]:
    for pr in cfg.provisioning_records.values():
        if pr.circuit_order_id == circuit_order_id and pr.order_version == order_version:
            return pr
    return None


def _next_id(existing: List[str], prefix: str, width: int) -> str:
    taken = set(existing)
    max_n = 0
    for ident in taken:
        if isinstance(ident, str) and ident.startswith(prefix):
            suffix = ident[len(prefix):]
            if suffix.isdigit():
                max_n = max(max_n, int(suffix))
    n = max_n + 1
    candidate = prefix + str(n).zfill(width)
    while candidate in taken:
        n += 1
        candidate = prefix + str(n).zfill(width)
    return candidate


def _wire_order(row: ReceivedCircuitOrder) -> dict:
    return {
        "circuit_order_id": row.circuit_order_id,
        "pop_id": row.pop_id,
        "service_address_id": row.service_address_id,
        "capacity_mbps": row.capacity_mbps,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "status": row.status,
        "ordered_at": row.ordered_at,
    }


def _wire_activation(act: CircuitActivation) -> dict:
    return {
        "circuit_order_id": act.circuit_order_id,
        "order_version": act.order_version,
        "circuit_id": act.circuit_id,
        "capacity_mbps": act.capacity_mbps,
        "activation_status": act.activation_status,
        "version": act.version,
        "supersedes_version": act.supersedes_version,
        "status": act.status,
        "activated_at": act.activated_at,
    }


def _provisioning_public(pr: ProvisioningRecord) -> dict:
    return {
        "provisioning_id": pr.provisioning_id,
        "circuit_order_id": pr.circuit_order_id,
        "order_version": pr.order_version,
        "state": pr.state,
        "circuit_id": pr.circuit_id,
        "capacity_mbps": pr.capacity_mbps,
        "latest_test_id": pr.latest_test_id,
    }


def _current_activation(cfg: MainModel, circuit_order_id: str) -> Optional[CircuitActivation]:
    rows = [a for a in cfg.activations.values() if a.circuit_order_id == circuit_order_id]
    if not rows:
        return None
    rows.sort(key=lambda a: a.version)
    return rows[-1]


def _activation_is_stale(cfg: MainModel, act: CircuitActivation, current_version: int) -> bool:
    if act.status == "WITHDRAWN" or act.version != current_version:
        return False
    versions = _order_versions(cfg, act.circuit_order_id)
    if not versions:
        return True
    current_order = versions[-1]
    if current_order.status == "WITHDRAWN":
        return True
    if act.order_version != current_order.version:
        return True
    pr = _find_provisioning(cfg, act.circuit_order_id, act.order_version)
    if pr is None:
        return True
    if pr.latest_test_id != act.source_test_id:
        return True
    if pr.circuit_id != act.circuit_id:
        return True
    return False


# ---------------------------------------------------------------------------
# Authoring validation hook
# ---------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check peer-record immutability and the order/activation version invariants."""
    before_orders = before.get("received_orders") or {}
    after_orders = after.get("received_orders") or {}

    for record_id, old in before_orders.items():
        new = after_orders.get(record_id)
        if new is None:
            raise ValueError(
                "received circuit order %s is a NorthForkFiber wire record and must be retained; "
                "keep its eight wire values instead of deleting it" % record_id
            )
        for field in WIRE_ORDER_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    "received circuit order %s field '%s' is owned by NorthForkFiber (held %r) and cannot be "
                    "rewritten to %r; a peer correction must arrive through import_circuit_order as a new version"
                    % (record_id, field, old.get(field), new.get(field))
                )

    pops = after.get("pops") or {}
    addresses = after.get("service_addresses") or {}
    order_index: Dict[tuple, dict] = {}
    grouped_orders: Dict[str, List[dict]] = {}
    for record_id, row in after_orders.items():
        if row.get("record_id") != record_id:
            raise ValueError(
                "received circuit order row %s must be keyed by its own record_id field (found %r)"
                % (record_id, row.get("record_id"))
            )
        grouped_orders.setdefault(row.get("circuit_order_id"), []).append(row)
        order_index[(row.get("circuit_order_id"), row.get("version"))] = row

    for coid, rows in grouped_orders.items():
        rows.sort(key=lambda r: r.get("version"))
        base = rows[0]
        if base.get("pop_id") not in pops:
            raise ValueError(
                "circuit order %s names POP %r, which is not a reference POP" % (coid, base.get("pop_id"))
            )
        if base.get("service_address_id") not in addresses:
            raise ValueError(
                "circuit order %s names service address %r, which is not a reference address"
                % (coid, base.get("service_address_id"))
            )
        for row in rows:
            if row.get("pop_id") != base.get("pop_id") or row.get("service_address_id") != base.get("service_address_id"):
                raise ValueError(
                    "circuit order %s version %r changes fixed endpoints (POP %r, address %r); keep %r and %r, "
                    "or use a new circuit_order_id"
                    % (
                        coid,
                        row.get("version"),
                        row.get("pop_id"),
                        row.get("service_address_id"),
                        base.get("pop_id"),
                        base.get("service_address_id"),
                    )
                )
            if row.get("version") == 1:
                if row.get("supersedes_version") is not None or row.get("status") != "ORDERED":
                    raise ValueError(
                        "circuit order %s version 1 must have supersedes_version null and status 'ORDERED' "
                        "(found supersedes_version %r, status %r)"
                        % (coid, row.get("supersedes_version"), row.get("status"))
                    )
            else:
                expected = row.get("version") - 1
                if row.get("supersedes_version") != expected:
                    raise ValueError(
                        "circuit order %s version %r must set supersedes_version to %r (found %r)"
                        % (coid, row.get("version"), expected, row.get("supersedes_version"))
                    )
                if row.get("status") not in ("CORRECTED", "WITHDRAWN"):
                    raise ValueError(
                        "circuit order %s version %r must carry status 'CORRECTED' or 'WITHDRAWN' (found %r)"
                        % (coid, row.get("version"), row.get("status"))
                    )

    activations = after.get("activations") or {}
    grouped_acts: Dict[str, List[dict]] = {}
    for key, act in activations.items():
        if act.get("activation_key") != key:
            raise ValueError(
                "activation row %s must be keyed by its own activation_key field (found %r)"
                % (key, act.get("activation_key"))
            )
        grouped_acts.setdefault(act.get("circuit_order_id"), []).append(act)
    for coid, rows in grouped_acts.items():
        rows.sort(key=lambda a: a.get("version"))
        for act in rows:
            version = act.get("version")
            if version == 1:
                if act.get("supersedes_version") is not None:
                    raise ValueError(
                        "activation %s version 1 must have supersedes_version null (found %r)"
                        % (act.get("activation_key"), act.get("supersedes_version"))
                    )
            elif act.get("supersedes_version") != version - 1:
                raise ValueError(
                    "activation %s version %r must set supersedes_version to %r (found %r)"
                    % (act.get("activation_key"), version, version - 1, act.get("supersedes_version"))
                )
            answered = order_index.get((coid, act.get("order_version")))
            if answered is None:
                raise ValueError(
                    "activation %s answers order version %r of %s, which is not held; import that order version first"
                    % (act.get("activation_key"), act.get("order_version"), coid)
                )
            if act.get("capacity_mbps") != answered.get("capacity_mbps"):
                raise ValueError(
                    "activation %s capacity_mbps %r must equal the answered order version capacity %r"
                    % (act.get("activation_key"), act.get("capacity_mbps"), answered.get("capacity_mbps"))
                )

    circuits = after.get("circuits") or {}
    for key, pr in (after.get("provisioning_records") or {}).items():
        answered = order_index.get((pr.get("circuit_order_id"), pr.get("order_version")))
        if answered is None:
            raise ValueError(
                "provisioning record %s answers order version %r of %s, which is not held"
                % (key, pr.get("order_version"), pr.get("circuit_order_id"))
            )
        if pr.get("capacity_mbps") != answered.get("capacity_mbps"):
            raise ValueError(
                "provisioning record %s capacity_mbps %r must equal order version capacity %r"
                % (key, pr.get("capacity_mbps"), answered.get("capacity_mbps"))
            )
        circuit_id = pr.get("circuit_id")
        if circuit_id:
            circuit = circuits.get(circuit_id)
            if circuit is None:
                raise ValueError(
                    "provisioning record %s references circuit %s, which is not in the carrier inventory"
                    % (key, circuit_id)
                )
            if circuit.get("circuit_order_id") != pr.get("circuit_order_id"):
                raise ValueError(
                    "circuit %s serves %s and cannot be assigned to provisioning record %s for %s"
                    % (circuit_id, circuit.get("circuit_order_id"), key, pr.get("circuit_order_id"))
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class PrairieBackbone:
    """Wholesale transport carrier desk for the North Fork fiber build."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- writes ------------------------------------------------------------

    @tool
    def import_circuit_order(
        self,
        circuit_order_id: str,
        pop_id: str,
        service_address_id: str,
        capacity_mbps: int,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["ORDERED", "CORRECTED", "WITHDRAWN"],
        ordered_at: str,
    ) -> dict:
        """Receive one versioned circuit order wire from NorthForkFiber and retain it verbatim.

        The first version of a business ID must be version 1, status ORDERED, no
        predecessor, and name a reference POP and service address. Later versions must set
        supersedes_version to version-1, keep pop_id and service_address_id unchanged, and
        carry status CORRECTED or WITHDRAWN. The highest version becomes current; a current
        version creates an acknowledged provisioning record and cancels earlier open
        provisioning, while a current WITHDRAWN version cancels all provisioning, forbids
        new activation and is terminal. An already-held version, a future ordered_at, an
        unknown endpoint or a broken supersession chain is refused with no write at all.

        Args:
            circuit_order_id: Business ID from the producer wire, e.g. CO-2026-0014.
            pop_id: Transport POP endpoint; must be a reference POP such as POP-NF-02.
            service_address_id: Service-address endpoint; must be a reference address such
                as ADDR-1042 or ADDR-1051.
            capacity_mbps: Requested capacity in Mbit/s; positive integer.
            version: Positive order version; the highest version is current.
            supersedes_version: Immediately prior version, or null for version 1.
            status: ORDERED for version 1; CORRECTED or WITHDRAWN for later versions.
            ordered_at: ISO 8601 UTC order instant, not later than the current time.

        Returns:
            The stored wire dict with its eight keys unchanged, or {"error": {...}} with
            code, message and field when the version is refused.
        """
        if not _is_str(circuit_order_id) or not circuit_order_id:
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a non-empty string.", "circuit_order_id")
        if not _is_str(pop_id) or not pop_id:
            return _err("INVALID_ARGUMENT", "pop_id must be a non-empty string.", "pop_id")
        if not _is_str(service_address_id) or not service_address_id:
            return _err("INVALID_ARGUMENT", "service_address_id must be a non-empty string.", "service_address_id")
        if not _is_int(capacity_mbps) or capacity_mbps <= 0:
            return _err("INVALID_ARGUMENT", "capacity_mbps must be a positive integer number of Mbit/s.", "capacity_mbps")
        if not _is_int(version) or version <= 0:
            return _err("INVALID_ARGUMENT", "version must be a positive integer.", "version")
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version <= 0):
            return _err("INVALID_ARGUMENT", "supersedes_version must be a positive integer or null.", "supersedes_version")
        if not _is_str(status) or status not in ("ORDERED", "CORRECTED", "WITHDRAWN"):
            return _err("INVALID_STATUS", "status must be ORDERED, CORRECTED or WITHDRAWN.", "status")
        ordered_dt = _parse_utc(ordered_at)
        if ordered_dt is None:
            return _err("INVALID_ORDERED_AT", "ordered_at must be an ISO 8601 UTC timestamp.", "ordered_at")
        now_dt = _parse_utc(self.config.current_time)
        if now_dt is None:
            return _err("CLOCK_INVALID", "stored current_time is not an ISO 8601 UTC timestamp.", "current_time")
        if ordered_dt > now_dt:
            return _err(
                "INVALID_ORDERED_AT",
                "ordered_at %s is after the current time %s; an order cannot be received before it is placed."
                % (ordered_at, self.config.current_time),
                "ordered_at",
            )
        if pop_id not in self.config.pops:
            return _err("UNKNOWN_POP", "pop_id %s is not a reference POP." % pop_id, "pop_id")
        if service_address_id not in self.config.service_addresses:
            return _err(
                "UNKNOWN_SERVICE_ADDRESS",
                "service_address_id %s is not a reference service address." % service_address_id,
                "service_address_id",
            )

        cfg = MainModel(**self.config.model_dump())
        existing = _order_versions(cfg, circuit_order_id)

        if any(row.version == version for row in existing):
            return _err(
                "DUPLICATE_VERSION",
                "Version %d of circuit order %s is already held." % (version, circuit_order_id),
                "version",
            )

        if not existing:
            if version != 1:
                return _err(
                    "INVALID_VERSION",
                    "Circuit order %s is not held yet, so its first received version must be 1 (got %d)."
                    % (circuit_order_id, version),
                    "version",
                )
            if supersedes_version is not None:
                return _err(
                    "INVALID_SUPERSESSION",
                    "Version 1 of circuit order %s must have supersedes_version null." % circuit_order_id,
                    "supersedes_version",
                )
            if status != "ORDERED":
                return _err(
                    "INVALID_STATUS",
                    "Version 1 of circuit order %s must carry status ORDERED (got %s)."
                    % (circuit_order_id, status),
                    "status",
                )
        else:
            current = existing[-1]
            if current.status == "WITHDRAWN":
                return _err(
                    "ORDER_WITHDRAWN",
                    "Circuit order %s is withdrawn at version %d and accepts no later version; use a new circuit_order_id."
                    % (circuit_order_id, current.version),
                    "circuit_order_id",
                )
            if supersedes_version != version - 1:
                return _err(
                    "INVALID_SUPERSESSION",
                    "Version %d of circuit order %s must set supersedes_version to %d (got %r)."
                    % (version, circuit_order_id, version - 1, supersedes_version),
                    "supersedes_version",
                )
            if status not in ("CORRECTED", "WITHDRAWN"):
                return _err(
                    "INVALID_STATUS",
                    "Version %d of circuit order %s must carry status CORRECTED or WITHDRAWN (got %s)."
                    % (version, circuit_order_id, status),
                    "status",
                )
            base = existing[0]
            if pop_id != base.pop_id:
                return _err(
                    "FIXED_ENDPOINT_CHANGED",
                    "Circuit order %s keeps pop_id %s under correction; a wrong POP requires a new circuit_order_id."
                    % (circuit_order_id, base.pop_id),
                    "pop_id",
                )
            if service_address_id != base.service_address_id:
                return _err(
                    "FIXED_ENDPOINT_CHANGED",
                    "Circuit order %s keeps service_address_id %s under correction; a wrong address requires a new circuit_order_id."
                    % (circuit_order_id, base.service_address_id),
                    "service_address_id",
                )

        row = ReceivedCircuitOrder(
            record_id="%s@%d" % (circuit_order_id, version),
            circuit_order_id=circuit_order_id,
            pop_id=pop_id,
            service_address_id=service_address_id,
            capacity_mbps=capacity_mbps,
            version=version,
            supersedes_version=supersedes_version,
            status=status,
            ordered_at=ordered_at,
        )
        cfg.received_orders[row.record_id] = row

        becomes_current = (not existing) or version > existing[-1].version
        if becomes_current:
            for pr in cfg.provisioning_records.values():
                if pr.circuit_order_id != circuit_order_id:
                    continue
                if status == "WITHDRAWN":
                    if pr.state != "cancelled":
                        pr.state = "cancelled"
                elif pr.state in ("acknowledged", "inProgress", "failed"):
                    pr.state = "cancelled"
            if status != "WITHDRAWN":
                provisioning_id = _next_id(
                    [p.provisioning_id for p in cfg.provisioning_records.values()], "PR-", 4
                )
                cfg.provisioning_records[provisioning_id] = ProvisioningRecord(
                    provisioning_id=provisioning_id,
                    circuit_order_id=circuit_order_id,
                    order_version=version,
                    state="acknowledged",
                    circuit_id=None,
                    capacity_mbps=capacity_mbps,
                    latest_test_id=None,
                )

        self.config = cfg
        return _wire_order(row)

    @tool
    def assign_circuit(self, circuit_order_id: str, order_version: int, circuit_id: str) -> dict:
        """Assign a carrier circuit ID to the current received order version.

        The order version must be the current version for the business ID and its current
        wire status must not be WITHDRAWN. A circuit ID already serving a different
        circuit_order_id is refused; the same circuit ID already on this provisioning record
        is refused as already assigned. A new circuit ID creates an inventory row with the
        order endpoints, and an existing circuit of the same order has its delivered capacity
        refreshed. The provisioning record moves to inProgress and any earlier latest test is
        cleared, so a fresh turn-up test is required before exporting an activation.

        Args:
            circuit_order_id: Business ID of the received order; obtain from
                list_circuit_orders.
            order_version: Current received order version to provision; obtain from
                list_circuit_orders with current_only true.
            circuit_id: Carrier-assigned circuit identifier, e.g. CKT-88231.

        Returns:
            The provisioning record dict (provisioning_id, circuit_order_id, order_version,
            state, circuit_id, capacity_mbps, latest_test_id) after assignment, or
            {"error": {...}} with code, message and field when refused.
        """
        if not _is_str(circuit_order_id) or not circuit_order_id:
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a non-empty string.", "circuit_order_id")
        if not _is_int(order_version) or order_version <= 0:
            return _err("INVALID_ARGUMENT", "order_version must be a positive integer.", "order_version")
        if not _is_str(circuit_id) or not circuit_id:
            return _err("INVALID_ARGUMENT", "circuit_id must be a non-empty string.", "circuit_id")

        cfg = MainModel(**self.config.model_dump())
        versions = _order_versions(cfg, circuit_order_id)
        if not versions:
            return _err(
                "ORDER_NOT_FOUND",
                "Circuit order %s is not held; import it with import_circuit_order first." % circuit_order_id,
                "circuit_order_id",
            )
        current = versions[-1]
        if order_version != current.version:
            return _err(
                "STALE_ORDER_VERSION",
                "Version %d of circuit order %s is not current; version %d is current."
                % (order_version, circuit_order_id, current.version),
                "order_version",
            )
        if current.status == "WITHDRAWN":
            return _err(
                "ORDER_WITHDRAWN",
                "Circuit order %s is withdrawn at version %d; no circuit can be provisioned for it."
                % (circuit_order_id, current.version),
                "circuit_order_id",
            )
        pr = _find_provisioning(cfg, circuit_order_id, order_version)
        if pr is None:
            return _err(
                "PROVISIONING_NOT_FOUND",
                "No provisioning record exists for version %d of circuit order %s." % (order_version, circuit_order_id),
                "order_version",
            )
        existing_circuit = cfg.circuits.get(circuit_id)
        if existing_circuit is not None and existing_circuit.circuit_order_id != circuit_order_id:
            return _err(
                "CIRCUIT_CONFLICT",
                "Circuit %s already serves circuit order %s; assign a different circuit_id."
                % (circuit_id, existing_circuit.circuit_order_id),
                "circuit_id",
            )
        if pr.circuit_id == circuit_id:
            return _err(
                "ALREADY_ASSIGNED",
                "Circuit %s is already assigned to version %d of circuit order %s."
                % (circuit_id, order_version, circuit_order_id),
                "circuit_id",
            )

        if existing_circuit is not None:
            existing_circuit.capacity_mbps = current.capacity_mbps
        else:
            cfg.circuits[circuit_id] = Circuit(
                circuit_id=circuit_id,
                circuit_order_id=circuit_order_id,
                pop_id=current.pop_id,
                service_address_id=current.service_address_id,
                capacity_mbps=current.capacity_mbps,
            )
        pr.circuit_id = circuit_id
        pr.capacity_mbps = current.capacity_mbps
        pr.state = "inProgress"
        pr.latest_test_id = None

        self.config = cfg
        return _provisioning_public(pr)

    @tool
    def record_turn_up_test(
        self,
        circuit_order_id: str,
        order_version: int,
        test_result: Literal["PASS", "FAIL"],
        tested_at: str,
    ) -> dict:
        """Record a service activation test for a provisioned current order version.

        The order version must be current and not WITHDRAWN, its provisioning record must
        already carry an assigned circuit_id, and tested_at must be an ISO 8601 UTC instant
        at or after that order version's ordered_at and not after the current time. The new
        test becomes the latest evidence: it determines the next exported activation_status
        (PASS to ACTIVE, FAIL to FAILED) and makes any earlier activation of this order
        version stale. Earlier tests stay readable as history, so a mistyped test instant is
        replaced here with the truthful instant on the same circuit; the next export then
        emits a CORRECTED activation version carrying that corrected activated_at.

        Args:
            circuit_order_id: Business ID of the received order; obtain from
                list_circuit_orders.
            order_version: Current received order version being tested; obtain from
                list_circuit_orders with current_only true.
            test_result: PASS or FAIL against the service acceptance criteria.
            tested_at: ISO 8601 UTC turn-up test instant, e.g. 2026-04-06T13:00:00Z.

        Returns:
            The provisioning record dict plus latest_test (test_id, test_result, tested_at),
            or {"error": {...}} with code, message and field when refused.
        """
        if not _is_str(circuit_order_id) or not circuit_order_id:
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a non-empty string.", "circuit_order_id")
        if not _is_int(order_version) or order_version <= 0:
            return _err("INVALID_ARGUMENT", "order_version must be a positive integer.", "order_version")
        if not _is_str(test_result) or test_result not in ("PASS", "FAIL"):
            return _err("INVALID_TEST_RESULT", "test_result must be PASS or FAIL.", "test_result")
        tested_dt = _parse_utc(tested_at)
        if tested_dt is None:
            return _err("INVALID_TESTED_AT", "tested_at must be an ISO 8601 UTC timestamp.", "tested_at")

        cfg = MainModel(**self.config.model_dump())
        versions = _order_versions(cfg, circuit_order_id)
        if not versions:
            return _err(
                "ORDER_NOT_FOUND",
                "Circuit order %s is not held; import it with import_circuit_order first." % circuit_order_id,
                "circuit_order_id",
            )
        order_row = _order_row(cfg, circuit_order_id, order_version)
        if order_row is None:
            return _err(
                "ORDER_VERSION_NOT_FOUND",
                "Version %d of circuit order %s is not held." % (order_version, circuit_order_id),
                "order_version",
            )
        current = versions[-1]
        if order_version != current.version:
            return _err(
                "STALE_ORDER_VERSION",
                "Version %d of circuit order %s is not current; version %d is current."
                % (order_version, circuit_order_id, current.version),
                "order_version",
            )
        if current.status == "WITHDRAWN":
            return _err(
                "ORDER_WITHDRAWN",
                "Circuit order %s is withdrawn at version %d; no turn-up test can be recorded for it."
                % (circuit_order_id, current.version),
                "circuit_order_id",
            )
        pr = _find_provisioning(cfg, circuit_order_id, order_version)
        if pr is None:
            return _err(
                "PROVISIONING_NOT_FOUND",
                "No provisioning record exists for version %d of circuit order %s." % (order_version, circuit_order_id),
                "order_version",
            )
        if not pr.circuit_id:
            return _err(
                "CIRCUIT_NOT_ASSIGNED",
                "Version %d of circuit order %s has no circuit_id yet; call assign_circuit first."
                % (order_version, circuit_order_id),
                "order_version",
            )
        ordered_dt = _parse_utc(order_row.ordered_at)
        if ordered_dt is None or tested_dt < ordered_dt:
            return _err(
                "INVALID_TESTED_AT",
                "tested_at %s precedes the ordered_at %s of version %d of circuit order %s."
                % (tested_at, order_row.ordered_at, order_version, circuit_order_id),
                "tested_at",
            )
        now_dt = _parse_utc(cfg.current_time)
        if now_dt is None or tested_dt > now_dt:
            return _err(
                "INVALID_TESTED_AT",
                "tested_at %s is after the current time %s." % (tested_at, cfg.current_time),
                "tested_at",
            )
        test_id = _next_id([t.test_id for t in cfg.turn_up_tests.values()], "TST-", 4)
        test = TurnUpTest(
            test_id=test_id,
            circuit_order_id=circuit_order_id,
            order_version=order_version,
            test_result=test_result,
            tested_at=tested_at,
        )
        cfg.turn_up_tests[test_id] = test
        pr.latest_test_id = test_id
        pr.state = "failed" if test_result == "FAIL" else "inProgress"

        self.config = cfg
        result = _provisioning_public(pr)
        result["latest_test"] = {
            "test_id": test.test_id,
            "test_result": test.test_result,
            "tested_at": test.tested_at,
        }
        return result

    @tool
    def export_circuit_activation(
        self, circuit_order_id: str, order_version: int, withdraw: bool = False
    ) -> dict:
        """Export PrairieBackbone's versioned circuit activation wire to NorthForkFiber.

        A normal export answers the current, non-WITHDRAWN order version and requires an
        assigned circuit_id plus a recorded turn-up test whose time falls inside the order
        and clock window. activation_status comes only from that latest test (PASS to ACTIVE,
        FAIL to FAILED), activated_at equals its tested_at, and capacity_mbps equals the
        answered order version capacity. Each export is the next activation version with
        supersedes_version set to the immediately prior version and stays publicly readable
        thereafter; when the answered order version and outcome are unchanged but the latest
        test corrects activated_at, the new version is CORRECTED. A repeated export of the
        same test and circuit is refused, as is reusing pre-withdrawal evidence, and a
        WITHDRAWN order version cannot be answered.

        Args:
            circuit_order_id: Business ID of the received order; obtain from
                list_circuit_orders.
            order_version: Current order version to answer normally, or the existing
                activation's order_version when withdrawing.
            withdraw: True to retire the current activation with a WITHDRAWN version (this
                also cancels its provisioning record); omit or False for a create/correct
                export.

        Returns:
            The activation wire dict (circuit_order_id, order_version, circuit_id,
            capacity_mbps, activation_status, version, supersedes_version, status,
            activated_at), or {"error": {...}} with code, message and field when refused.
        """
        if not _is_str(circuit_order_id) or not circuit_order_id:
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a non-empty string.", "circuit_order_id")
        if not _is_int(order_version) or order_version <= 0:
            return _err("INVALID_ARGUMENT", "order_version must be a positive integer.", "order_version")
        if withdraw is None:
            withdraw = False
        if not isinstance(withdraw, bool):
            return _err("INVALID_ARGUMENT", "withdraw must be a boolean.", "withdraw")

        cfg = MainModel(**self.config.model_dump())
        versions = _order_versions(cfg, circuit_order_id)
        if not versions:
            return _err(
                "ORDER_NOT_FOUND",
                "Circuit order %s is not held; import it with import_circuit_order first." % circuit_order_id,
                "circuit_order_id",
            )
        current = versions[-1]
        current_act = _current_activation(cfg, circuit_order_id)

        if withdraw:
            if current_act is None:
                return _err(
                    "NO_ACTIVATION",
                    "Circuit order %s has no activation to withdraw." % circuit_order_id,
                    "circuit_order_id",
                )
            if current_act.order_version != order_version:
                return _err(
                    "ACTIVATION_NOT_FOUND",
                    "The current activation of circuit order %s answers order version %d, not %d."
                    % (circuit_order_id, current_act.order_version, order_version),
                    "order_version",
                )
            if current_act.status == "WITHDRAWN":
                return _err(
                    "ALREADY_WITHDRAWN",
                    "The current activation of circuit order %s (version %d) is already withdrawn."
                    % (circuit_order_id, current_act.version),
                    "circuit_order_id",
                )
            new_version = current_act.version + 1
            retired = CircuitActivation(
                activation_key="%s@%d" % (circuit_order_id, new_version),
                circuit_order_id=circuit_order_id,
                order_version=current_act.order_version,
                circuit_id=current_act.circuit_id,
                capacity_mbps=current_act.capacity_mbps,
                activation_status=current_act.activation_status,
                version=new_version,
                supersedes_version=current_act.version,
                status="WITHDRAWN",
                activated_at=current_act.activated_at,
                source_test_id=current_act.source_test_id,
            )
            cfg.activations[retired.activation_key] = retired
            pr = _find_provisioning(cfg, circuit_order_id, current_act.order_version)
            if pr is not None:
                pr.state = "cancelled"
            self.config = cfg
            return _wire_activation(retired)

        if order_version != current.version:
            return _err(
                "STALE_ORDER_VERSION",
                "Version %d of circuit order %s is not current; version %d is current, so only it can be answered."
                % (order_version, circuit_order_id, current.version),
                "order_version",
            )
        if current.status == "WITHDRAWN":
            return _err(
                "ORDER_WITHDRAWN",
                "Circuit order %s is withdrawn at version %d; no activation can answer it, retire any prior activation instead."
                % (circuit_order_id, current.version),
                "circuit_order_id",
            )
        pr = _find_provisioning(cfg, circuit_order_id, order_version)
        if pr is None:
            return _err(
                "PROVISIONING_NOT_FOUND",
                "No provisioning record exists for version %d of circuit order %s." % (order_version, circuit_order_id),
                "order_version",
            )
        if not pr.circuit_id:
            return _err(
                "CIRCUIT_NOT_ASSIGNED",
                "Version %d of circuit order %s has no circuit_id yet; call assign_circuit first."
                % (order_version, circuit_order_id),
                "order_version",
            )
        test = cfg.turn_up_tests.get(pr.latest_test_id) if pr.latest_test_id else None
        if test is None:
            return _err(
                "TEST_REQUIRED",
                "Version %d of circuit order %s has no recorded turn-up test; call record_turn_up_test first."
                % (order_version, circuit_order_id),
                "order_version",
            )
        tested_dt = _parse_utc(test.tested_at)
        ordered_dt = _parse_utc(current.ordered_at)
        now_dt = _parse_utc(cfg.current_time)
        if tested_dt is None or ordered_dt is None or now_dt is None or tested_dt < ordered_dt or tested_dt > now_dt:
            return _err(
                "INVALID_TEST_TIME",
                "Test %s at %s is outside the window between ordered_at %s and the current time %s."
                % (test.test_id, test.tested_at, current.ordered_at, cfg.current_time),
                "order_version",
            )
        new_status = "ACTIVE" if test.test_result == "PASS" else "FAILED"

        if (
            current_act is not None
            and current_act.status != "WITHDRAWN"
            and current_act.order_version == order_version
            and current_act.circuit_id == pr.circuit_id
            and current_act.source_test_id == test.test_id
        ):
            return _err(
                "DUPLICATE_EXPORT",
                "Activation version %d of circuit order %s already exports test %s with circuit %s."
                % (current_act.version, circuit_order_id, test.test_id, pr.circuit_id),
                "order_version",
            )
        if (
            current_act is not None
            and current_act.status == "WITHDRAWN"
            and pr.last_exported_test_id == test.test_id
            and pr.last_exported_circuit_id == pr.circuit_id
        ):
            return _err(
                "PRE_WITHDRAWAL_EVIDENCE",
                "Test %s and circuit %s already backed the withdrawn activation %d of circuit order %s; record a new test or assign a new circuit."
                % (test.test_id, pr.circuit_id, current_act.version, circuit_order_id),
                "order_version",
            )

        if current_act is None or current_act.status == "WITHDRAWN":
            wire_status = "COMPLETE"
        elif current_act.order_version != order_version or current_act.activation_status != new_status:
            wire_status = "COMPLETE"
        elif current_act.circuit_id != pr.circuit_id or current_act.activated_at != test.tested_at:
            wire_status = "CORRECTED"
        else:
            return _err(
                "DUPLICATE_EXPORT",
                "Activation version %d of circuit order %s already carries these values."
                % (current_act.version, circuit_order_id),
                "order_version",
            )

        new_version = current_act.version + 1 if current_act is not None else 1
        supersedes = current_act.version if current_act is not None else None
        activation = CircuitActivation(
            activation_key="%s@%d" % (circuit_order_id, new_version),
            circuit_order_id=circuit_order_id,
            order_version=order_version,
            circuit_id=pr.circuit_id,
            capacity_mbps=current.capacity_mbps,
            activation_status=new_status,
            version=new_version,
            supersedes_version=supersedes,
            status=wire_status,
            activated_at=test.tested_at,
            source_test_id=test.test_id,
        )
        cfg.activations[activation.activation_key] = activation
        pr.capacity_mbps = current.capacity_mbps
        pr.state = "completed" if new_status == "ACTIVE" else "failed"
        pr.last_exported_test_id = test.test_id
        pr.last_exported_circuit_id = pr.circuit_id
        pr.last_exported_order_version = order_version
        pr.last_exported_activation_version = new_version

        self.config = cfg
        return _wire_activation(activation)

    # -- reads -------------------------------------------------------------

    @tool
    def list_circuit_orders(
        self,
        circuit_order_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List received circuit order versions with every wire field preserved.

        Pure read over the peer records held locally: nothing is created or changed. Rows are
        sorted by circuit_order_id then version, and is_current marks the highest held version
        of each business ID regardless of ordered_at.

        Args:
            circuit_order_id: Optional business ID filter, e.g. CO-2026-0014.
            version: Optional exact order version filter.
            current_only: If true, return only the highest version per circuit_order_id;
                defaults to false (all held versions, including history).

        Returns:
            {"orders": [...]} of eight wire fields plus is_current, and "count" of returned
            rows; empty lists when nothing matches.
        """
        if circuit_order_id is not None and not _is_str(circuit_order_id):
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a string when supplied.", "circuit_order_id")
        if version is not None and (not _is_int(version) or version <= 0):
            return _err("INVALID_ARGUMENT", "version must be a positive integer when supplied.", "version")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        highest: Dict[str, int] = {}
        for row in self.config.received_orders.values():
            if row.version > highest.get(row.circuit_order_id, 0):
                highest[row.circuit_order_id] = row.version

        rows = sorted(
            self.config.received_orders.values(), key=lambda r: (r.circuit_order_id, r.version)
        )
        out: List[dict] = []
        for row in rows:
            if circuit_order_id is not None and row.circuit_order_id != circuit_order_id:
                continue
            if version is not None and row.version != version:
                continue
            is_current = row.version == highest.get(row.circuit_order_id)
            if current_only and not is_current:
                continue
            item = _wire_order(row)
            item["is_current"] = is_current
            out.append(item)
        return {"orders": out, "count": len(out)}

    @tool
    def list_provisioning_records(
        self, circuit_order_id: Optional[str] = None, order_version: Optional[int] = None
    ) -> dict:
        """List local fulfillment records with assigned circuit, capacity and test history.

        Pure read: results are computed from the current state and nothing is written. Each
        row exposes the provisioning_id, the answered order version, the local state, the
        carrier circuit, the capacity derived from that order version, the latest test pointer
        and every turn-up test for that order version in creation order. Internal
        duplicate-prevention references are not exposed.

        Args:
            circuit_order_id: Optional business ID filter, e.g. CO-2026-0014.
            order_version: Optional exact answered order version filter.

        Returns:
            {"provisioning_records": [...]} each with a "tests" array of test_id,
            test_result and tested_at, plus "count" of returned rows.
        """
        if circuit_order_id is not None and not _is_str(circuit_order_id):
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a string when supplied.", "circuit_order_id")
        if order_version is not None and (not _is_int(order_version) or order_version <= 0):
            return _err("INVALID_ARGUMENT", "order_version must be a positive integer when supplied.", "order_version")

        tests = sorted(self.config.turn_up_tests.values(), key=lambda t: t.test_id)
        out: List[dict] = []
        for pr in sorted(self.config.provisioning_records.values(), key=lambda p: p.provisioning_id):
            if circuit_order_id is not None and pr.circuit_order_id != circuit_order_id:
                continue
            if order_version is not None and pr.order_version != order_version:
                continue
            item = _provisioning_public(pr)
            item["tests"] = [
                {"test_id": t.test_id, "test_result": t.test_result, "tested_at": t.tested_at}
                for t in tests
                if t.circuit_order_id == pr.circuit_order_id and t.order_version == pr.order_version
            ]
            out.append(item)
        return {"provisioning_records": out, "count": len(out)}

    @tool
    def list_circuits(
        self, circuit_order_id: Optional[str] = None, circuit_id: Optional[str] = None
    ) -> dict:
        """List carrier-owned transport circuits created by circuit assignment.

        Pure read: nothing is written. Each row shows the carrier circuit identifier, the
        order business ID it serves, the POP and service-address endpoints taken from the
        received order, and the current delivered capacity in Mbit/s.

        Args:
            circuit_order_id: Optional business ID filter, e.g. CO-2026-0014.
            circuit_id: Optional carrier circuit ID filter, e.g. CKT-88231.

        Returns:
            {"circuits": [...]} of circuit_id, circuit_order_id, pop_id,
            service_address_id and capacity_mbps, plus "count" of returned rows.
        """
        if circuit_order_id is not None and not _is_str(circuit_order_id):
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a string when supplied.", "circuit_order_id")
        if circuit_id is not None and not _is_str(circuit_id):
            return _err("INVALID_ARGUMENT", "circuit_id must be a string when supplied.", "circuit_id")

        out: List[dict] = []
        for circuit in sorted(self.config.circuits.values(), key=lambda c: c.circuit_id):
            if circuit_order_id is not None and circuit.circuit_order_id != circuit_order_id:
                continue
            if circuit_id is not None and circuit.circuit_id != circuit_id:
                continue
            out.append(
                {
                    "circuit_id": circuit.circuit_id,
                    "circuit_order_id": circuit.circuit_order_id,
                    "pop_id": circuit.pop_id,
                    "service_address_id": circuit.service_address_id,
                    "capacity_mbps": circuit.capacity_mbps,
                }
            )
        return {"circuits": out, "count": len(out)}

    @tool
    def list_circuit_activations(
        self,
        circuit_order_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List activation wire versions with every wire field plus currentness and staleness.

        Pure read: currentness and staleness are derived on the fly and never persisted. The
        highest version per business ID is current; a current, non-withdrawn activation is
        stale when it answers an order version that is no longer current, when the current
        order status is WITHDRAWN, or when the provisioning record's latest test or circuit
        differs from what the activation exported.

        Args:
            circuit_order_id: Optional business ID filter, e.g. CO-2026-0014.
            version: Optional exact activation version filter.
            current_only: If true, return only the highest activation version per
                circuit_order_id; defaults to false.

        Returns:
            {"activations": [...]} of the nine wire fields plus is_current and is_stale, and
            "count" of returned rows.
        """
        if circuit_order_id is not None and not _is_str(circuit_order_id):
            return _err("INVALID_ARGUMENT", "circuit_order_id must be a string when supplied.", "circuit_order_id")
        if version is not None and (not _is_int(version) or version <= 0):
            return _err("INVALID_ARGUMENT", "version must be a positive integer when supplied.", "version")
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        highest: Dict[str, int] = {}
        for act in self.config.activations.values():
            if act.version > highest.get(act.circuit_order_id, 0):
                highest[act.circuit_order_id] = act.version

        rows = sorted(self.config.activations.values(), key=lambda a: (a.circuit_order_id, a.version))
        out: List[dict] = []
        for act in rows:
            if circuit_order_id is not None and act.circuit_order_id != circuit_order_id:
                continue
            if version is not None and act.version != version:
                continue
            is_current = act.version == highest.get(act.circuit_order_id)
            if current_only and not is_current:
                continue
            item = _wire_activation(act)
            item["is_current"] = is_current
            item["is_stale"] = _activation_is_stale(
                self.config, act, highest.get(act.circuit_order_id, 0)
            )
            out.append(item)
        return {"activations": out, "count": len(out)}

    @tool
    def list_reference_data(self) -> dict:
        """List the shared POP, service-address and capacity-offering reference rows.

        Pure read used to resolve the endpoints named by circuit order wires and to describe
        the standard wholesale capacities PrairieBackbone offers. Capacity offerings are
        informational only and never gate import or activation.

        Returns:
            {"pops": [...], "service_addresses": [...], "capacity_offerings": [...]} sorted by
            identifier, each row carrying its shared ID and display name (offerings also carry
            capacity_mbps).
        """
        pops = [
            {"pop_id": p.pop_id, "name": p.name}
            for p in sorted(self.config.pops.values(), key=lambda p: p.pop_id)
        ]
        addresses = [
            {"service_address_id": a.service_address_id, "display_name": a.display_name}
            for a in sorted(self.config.service_addresses.values(), key=lambda a: a.service_address_id)
        ]
        offerings = [
            {
                "capacity_mbps": o.capacity_mbps,
                "display_name": o.display_name,
            }
            for o in sorted(self.config.capacity_offerings.values(), key=lambda o: o.capacity_mbps)
        ]
        return {
            "pops": pops,
            "service_addresses": addresses,
            "capacity_offerings": offerings,
        }


DATABASE_SCHEMA = [
    Pop,
    ServiceAddress,
    CapacityOffering,
    ReceivedCircuitOrder,
    ProvisioningRecord,
    Circuit,
    TurnUpTest,
    CircuitActivation,
    MainModel,
]

TOOL_CLASS = PrairieBackbone
