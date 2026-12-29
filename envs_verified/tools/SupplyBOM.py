"""SupplyBOM - restricted where-used registry at Kestrel Aerostructures' Wichita configuration desk."""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ProcessCode = Literal["casting", "machining", "heat-treat", "plating", "assembly"]
AssemblyType = Literal["subassembly", "parent-assembly"]
SiteRole = Literal["supplier-source", "process-site", "kestrel-site"]

NO_RECORD_MESSAGE = "No current where-used record exists for the supplied composite."
INVALID_COMPOSITE_MESSAGE = (
    "Exactly one item number, revision and supplier site are required per request; "
    "blank, pattern, list and batch values are not accepted."
)
INVALID_ASSEMBLY_MESSAGE = (
    "Exactly one assembly number, item number and revision are required per request; "
    "blank, pattern, list and batch values are not accepted."
)
UNAUTHORIZED_ASSEMBLY_MESSAGE = (
    "No current where-used record authorizes this assembly for the supplied item number "
    "and revision."
)

_CLASSIFICATION = "RESTRICTED - Kestrel internal, need-to-know, technical data"

_SCALAR_RE = re.compile(r"^[^\s,*?%_]{1,32}$")
_REVISION_RE = re.compile(r"^[A-Z]$")
_BLOCK_RE = re.compile(r"^([0-9]{1,6})-([0-9]{1,6})$")


# --------------------------------------------------------------------------- models


class WhereUsedAssembly(BaseModel):
    """One assembly position in an as-built where-used chain."""

    assembly_number: str = Field(description="Assembly identifier, for example HSG-44.")
    assembly_name: str = Field(description="Local display name of the assembly.")
    assembly_type: AssemblyType = Field(description="subassembly or parent-assembly.")
    level: int = Field(ge=1, description="1 = immediate assembly, 2 = next higher assembly.")
    serials: str = Field(description="Inclusive 'first-last' serial block applying to this assembly.")
    parent_assembly: Optional[str] = Field(
        default=None, description="Next-higher assembly number, or null at the top of the chain."
    )


class ProcessSite(BaseModel):
    """A contributing supplier process site for one where-used exposure."""

    site_code: str = Field(description="Verbatim supplier or process site code.")
    process_code: ProcessCode = Field(description="Process the site performed for this exposure.")
    serials: str = Field(description="Inclusive 'first-last' serial block the process applies to.")


class WhereUsedRecord(BaseModel):
    """Access-restricted as-built installation link for one exact item/revision/supplier-site composite."""

    record_id: str = Field(description="Stable local key derived from the composite.")
    item_number: str = Field(description="Exact hyphenated item number echoed from the matched key.")
    revision: str = Field(description="Single uppercase revision letter echoed from the matched key.")
    supplier_site: str = Field(
        description="Manufacturing source site code whose hardware is installed; never a process site."
    )
    assemblies: List[WhereUsedAssembly] = Field(
        description="Assemblies holding the affected hardware, ordered lowest level first."
    )
    affected_sites: List[str] = Field(
        description="Sorted verbatim contributing supplier process site codes."
    )
    process_sites: List[ProcessSite] = Field(
        description="Contributing process sites with process code and serial block."
    )
    serials: str = Field(description="Inclusive manufacturer serial block for this composite.")
    serial_count: int = Field(ge=0, description="Inclusive count of the serial block at this version.")
    revision_effective_on: str = Field(description="Revision effective date (YYYY-MM-DD) from the change notice.")
    record_version: int = Field(ge=1, description="Monotonic reissue counter.")
    last_verified_at: str = Field(description="ISO-8601 UTC verification timestamp.")
    classification: str = Field(description="Restricted-access marking returned with the record.")


class RoutingOperation(BaseModel):
    """One routing operation of an assembly configuration."""

    operation_sequence: int = Field(ge=1, description="Routing sequence number.")
    process_code: ProcessCode = Field(description="Process performed at this operation.")
    site_code: str = Field(description="Site code that performed the operation.")
    site_name: str = Field(description="Display name for the site.")
    serial_ranges: List[str] = Field(
        description="Inclusive 'first-last' serial ranges this operation applies to."
    )


class AssemblyConfiguration(BaseModel):
    """Per-assembly configuration view showing process sites against serial applicability."""

    assembly_number: str = Field(description="Assembly identifier as returned by a where-used record.")
    assembly_name: str = Field(description="Local display name (housing subassembly, parent assembly).")
    assembly_type: AssemblyType = Field(description="subassembly or parent-assembly.")
    item_number: str = Field(description="Item number the read is filtered to.")
    revision: str = Field(description="Revision the read is filtered to.")
    serial_block: str = Field(description="Inclusive serial block of the addressed part at this assembly.")
    routing: List[RoutingOperation] = Field(description="Ordered routing operations with serial applicability.")
    parent_assembly: Optional[str] = Field(
        default=None, description="Next-higher assembly number, or null at the top of the chain."
    )


class SiteReference(BaseModel):
    """Static in-memory site reference used only to label routing operations."""

    site_code: str = Field(description="Site code; supplier and process sites use the S-xxxxx form.")
    site_name: str = Field(description="Display name rendered into routing operations.")
    site_role: SiteRole = Field(description="supplier-source, process-site or kestrel-site.")
    location: str = Field(description="City and state, display only.")


# ------------------------------------------------------------------------- fixtures


_OPENING_SITE_REFERENCES = {
    "S-10392": {
        "site_code": "S-10392",
        "site_name": "Meridian Castings LLC",
        "site_role": "supplier-source",
        "location": "Wichita, KS",
    },
    "S-30418": {
        "site_code": "S-30418",
        "site_name": "Apex Heat Treat",
        "site_role": "process-site",
        "location": "Tulsa, OK",
    },
    "S-20771": {
        "site_code": "S-20771",
        "site_name": "Calder Precision",
        "site_role": "supplier-source",
        "location": "Newton, KS",
    },
    "S-11902": {
        "site_code": "S-11902",
        "site_name": "Meridian Castings Ltd.",
        "site_role": "supplier-source",
        "location": "Springfield, MO",
    },
    "S-45011": {
        "site_code": "S-45011",
        "site_name": "Northline Plating",
        "site_role": "process-site",
        "location": "Wichita, KS",
    },
    "WIC-01": {
        "site_code": "WIC-01",
        "site_name": "Kestrel Aerostructures Wichita",
        "site_role": "kestrel-site",
        "location": "Wichita, KS",
    },
}

_OPENING_WHERE_USED_RECORDS = {
    "WU-2204-4412-03-C-S-10392": {
        "record_id": "WU-2204-4412-03-C-S-10392",
        "item_number": "2204-4412-03",
        "revision": "C",
        "supplier_site": "S-10392",
        "assemblies": [
            {
                "assembly_number": "HSG-44",
                "assembly_name": "housing subassembly",
                "assembly_type": "subassembly",
                "level": 1,
                "serials": "1042-1057",
                "parent_assembly": "FB-2200",
            },
            {
                "assembly_number": "FB-2200",
                "assembly_name": "parent assembly",
                "assembly_type": "parent-assembly",
                "level": 2,
                "serials": "1042-1057",
                "parent_assembly": None,
            },
        ],
        "affected_sites": ["S-10392", "S-30418"],
        "process_sites": [
            {"site_code": "S-10392", "process_code": "casting", "serials": "1042-1057"},
            {"site_code": "S-10392", "process_code": "machining", "serials": "1042-1057"},
            {"site_code": "S-30418", "process_code": "heat-treat", "serials": "1042-1057"},
        ],
        "serials": "1042-1057",
        "serial_count": 16,
        "revision_effective_on": "2026-07-15",
        "record_version": 4,
        "last_verified_at": "2026-07-17T21:15:00Z",
        "classification": _CLASSIFICATION,
    }
}

_OPENING_ASSEMBLY_CONFIGURATIONS = {
    "HSG-44": {
        "assembly_number": "HSG-44",
        "assembly_name": "housing subassembly",
        "assembly_type": "subassembly",
        "item_number": "2204-4412-03",
        "revision": "C",
        "serial_block": "1042-1057",
        "routing": [
            {
                "operation_sequence": 10,
                "process_code": "casting",
                "site_code": "S-10392",
                "site_name": "Meridian Castings LLC",
                "serial_ranges": ["1042-1057"],
            },
            {
                "operation_sequence": 20,
                "process_code": "machining",
                "site_code": "S-10392",
                "site_name": "Meridian Castings LLC",
                "serial_ranges": ["1042-1057"],
            },
            {
                "operation_sequence": 30,
                "process_code": "heat-treat",
                "site_code": "S-30418",
                "site_name": "Apex Heat Treat",
                "serial_ranges": ["1042-1057"],
            },
            {
                "operation_sequence": 40,
                "process_code": "plating",
                "site_code": "S-45011",
                "site_name": "Northline Plating",
                "serial_ranges": ["900-941"],
            },
        ],
        "parent_assembly": "FB-2200",
    },
    "FB-2200": {
        "assembly_number": "FB-2200",
        "assembly_name": "parent assembly",
        "assembly_type": "parent-assembly",
        "item_number": "2204-4412-03",
        "revision": "C",
        "serial_block": "1042-1057",
        "routing": [
            {
                "operation_sequence": 10,
                "process_code": "assembly",
                "site_code": "WIC-01",
                "site_name": "Kestrel Aerostructures Wichita",
                "serial_ranges": ["1042-1057"],
            }
        ],
        "parent_assembly": None,
    },
}


# ----------------------------------------------------------------------- main model


class MainModel(BaseModel):
    """Complete opening world of the restricted where-used registry."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant (ISO-8601 UTC); runtime-owned clock, read but never advanced by tools.",
    )
    where_used_records: Dict[str, WhereUsedRecord] = Field(
        default_factory=lambda: {
            key: WhereUsedRecord(**row) for key, row in _OPENING_WHERE_USED_RECORDS.items()
        },
        description="Restricted where-used records keyed by record_id.",
    )
    assembly_configurations: Dict[str, AssemblyConfiguration] = Field(
        default_factory=lambda: {
            key: AssemblyConfiguration(**row)
            for key, row in _OPENING_ASSEMBLY_CONFIGURATIONS.items()
        },
        description="Assembly configuration views keyed by assembly_number.",
    )
    site_references: Dict[str, SiteReference] = Field(
        default_factory=lambda: {
            key: SiteReference(**row) for key, row in _OPENING_SITE_REFERENCES.items()
        },
        description="Static site reference data keyed by site_code; internal, never enumerated.",
    )


# -------------------------------------------------------------------------- helpers


def _parse_block(value: object) -> Optional[Tuple[int, int]]:
    """Return the inclusive (first, last) serial numbers of a 'first-last' block, or None."""
    if not isinstance(value, str):
        return None
    match = _BLOCK_RE.match(value)
    if match is None:
        return None
    first, last = int(match.group(1)), int(match.group(2))
    if first > last:
        return None
    return first, last


def _clean_scalar(value: object) -> Optional[str]:
    """Trim a single exact scalar string; return None when it is not one."""
    if type(value) is not str:
        return None
    trimmed = value.strip()
    if _SCALAR_RE.match(trimmed) is None:
        return None
    return trimmed


def _clean_revision(value: object) -> Optional[str]:
    """Trim a single uppercase revision letter; return None otherwise."""
    if type(value) is not str:
        return None
    trimmed = value.strip()
    if _REVISION_RE.match(trimmed) is None:
        return None
    return trimmed


def _composite_refusal(field_name: str) -> dict:
    """Uniform refusal envelope for a malformed composite request."""
    return {
        "error": {
            "code": "invalid_composite_key",
            "message": INVALID_COMPOSITE_MESSAGE,
            "field": field_name,
        }
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authoring edits to the restricted registry; raise ValueError when unsafe."""
    records = after.get("where_used_records") or {}
    configs = after.get("assembly_configurations") or {}
    site_refs = after.get("site_references") or {}
    prev_records = before.get("where_used_records") or {}

    seen_composites: Dict[Tuple[str, str, str], str] = {}
    authorized: List[Tuple[str, str, str]] = []

    for key in sorted(records):
        row = records[key]
        item = row.get("item_number")
        rev = row.get("revision")
        site = row.get("supplier_site")
        expected = "WU-{}-{}-{}".format(item, rev, site)
        if row.get("record_id") != key or key != expected:
            raise ValueError(
                "where-used record {!r}: record_id must equal the derived composite key {!r}.".format(key, expected)
            )
        composite = (item, rev, site)
        if composite in seen_composites:
            raise ValueError(
                "where-used record {!r}: composite {} is already held by {!r}; only one current record is "
                "accepted per item number, revision and supplier site.".format(
                    key, list(composite), seen_composites[composite]
                )
            )
        seen_composites[composite] = key

        role = (site_refs.get(site) or {}).get("site_role")
        if role != "supplier-source":
            raise ValueError(
                "where-used record {!r}: supplier_site {!r} must be a site whose site_role is "
                "'supplier-source'; 'process-site' and 'kestrel-site' codes are not manufacturing sources.".format(key, site)
            )

        process_codes = sorted({ps.get("site_code") for ps in row.get("process_sites") or []})
        if list(row.get("affected_sites") or []) != process_codes:
            raise ValueError(
                "where-used record {!r}: affected_sites must be the sorted unique process-site codes {}, "
                "got {}.".format(key, process_codes, row.get("affected_sites"))
            )
        if site not in process_codes:
            raise ValueError(
                "where-used record {!r}: supplier_site {!r} must also appear among the contributing process "
                "sites {}.".format(key, site, process_codes)
            )
        for ps in row.get("process_sites") or []:
            ps_site = ps.get("site_code")
            ps_role = (site_refs.get(ps_site) or {}).get("site_role")
            if ps_role not in ("supplier-source", "process-site"):
                raise ValueError(
                    "where-used record {!r}: process site {!r} must be a known 'supplier-source' or "
                    "'process-site' code.".format(key, ps_site)
                )
            if _parse_block(ps.get("serials")) is None:
                raise ValueError(
                    "where-used record {!r}: process site {!r} serials must be an inclusive 'first-last' "
                    "block with first <= last.".format(key, ps_site)
                )

        block = _parse_block(row.get("serials"))
        if block is None:
            raise ValueError(
                "where-used record {!r}: serials must be an inclusive 'first-last' block with first <= last, "
                "got {!r}.".format(key, row.get("serials"))
            )
        count = block[1] - block[0] + 1
        if row.get("serial_count") != count:
            raise ValueError(
                "where-used record {!r}: serial_count must be the inclusive count {} of serials {!r}, got "
                "{}.".format(key, count, row.get("serials"), row.get("serial_count"))
            )

        for asm in row.get("assemblies") or []:
            asm_number = asm.get("assembly_number")
            if _parse_block(asm.get("serials")) is None:
                raise ValueError(
                    "where-used record {!r}: assembly {!r} serials must be an inclusive 'first-last' "
                    "block.".format(key, asm_number)
                )
            cfg = configs.get(asm_number)
            if cfg is None or cfg.get("item_number") != item or cfg.get("revision") != rev:
                raise ValueError(
                    "where-used record {!r}: assembly {!r} needs an assembly_configurations row for item "
                    "{!r} revision {!r}.".format(key, asm_number, item, rev)
                )
            authorized.append((item, rev, asm_number))

        prev = prev_records.get(key)
        if prev is not None and prev.get("record_version", 0) > row.get("record_version", 0):
            raise ValueError(
                "where-used record {!r}: record_version must not decrease; predecessor had {} and the edit "
                "supplies {}.".format(key, prev.get("record_version"), row.get("record_version"))
            )

    for key in sorted(configs):
        cfg = configs[key]
        if cfg.get("assembly_number") != key:
            raise ValueError(
                "assembly configuration {!r}: assembly_number must equal the row key.".format(key)
            )
        if _parse_block(cfg.get("serial_block")) is None:
            raise ValueError(
                "assembly configuration {!r}: serial_block must be an inclusive 'first-last' block.".format(key)
            )
        scope = (cfg.get("item_number"), cfg.get("revision"), key)
        if scope not in authorized:
            raise ValueError(
                "assembly configuration {!r}: item {!r} revision {!r} has no where-used record listing this "
                "assembly; assemblies are addressable only through a current item, revision and supplier-site "
                "record.".format(key, scope[0], scope[1])
            )
        for op in cfg.get("routing") or []:
            op_site = op.get("site_code")
            if op_site not in site_refs:
                raise ValueError(
                    "assembly configuration {!r}: routing site {!r} must exist in site_references.".format(key, op_site)
                )
            for serial_range in op.get("serial_ranges") or []:
                if _parse_block(serial_range) is None:
                    raise ValueError(
                        "assembly configuration {!r}: routing serial range {!r} must be an inclusive "
                        "'first-last' block.".format(key, serial_range)
                    )


AUTHORING_POLICY = {
    "seed": ["/where_used_records", "/assembly_configurations", "/site_references"],
    "advance": [],
    "protected": [
        "/where_used_records/*/record_id",
        "/where_used_records/*/item_number",
        "/where_used_records/*/revision",
        "/where_used_records/*/supplier_site",
        "/assembly_configurations/*/assembly_number",
        "/site_references/*/site_code",
    ],
    "collections": {
        "/where_used_records": {"key": "record_id"},
        "/assembly_configurations": {"key": "assembly_number"},
        "/site_references": {"key": "site_code"},
    },
}


# ----------------------------------------------------------------------- environment


class SupplyBOM:
    """Restricted where-used registry at Kestrel Aerostructures' Wichita configuration desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # -- public tools -------------------------------------------------------

    @tool
    def lookup_where_used(self, item_number: str, revision: str, supplier_site: str) -> dict:
        """Resolve one exact item number, revision and supplier site to its as-built where-used record.

        Args:
            item_number: Exact hyphenated item number published by the change desk for the revision in
                question; blank, wildcard, pattern, list and batch values are refused.
            revision: Single uppercase revision letter A-Z published as current by the change desk; never
                a free-text suspect configuration, and lowercase or multi-character values are refused.
            supplier_site: Manufacturing source site code read from the quality alert or the receiving
                inspection record; process and Kestrel internal sites are never valid sources.

        Returns:
            `{"result": "where_used_found", "record": {...}}` carrying assemblies, affected_sites (verbatim
            supplier-mailbox keys), serials (verbatim receipt-desk scope), process_sites and record_version.
            A well-formed composite with no current record returns one generic no-record body; malformed
            input returns a generic error envelope. Reads only, never writes.
        """
        item = _clean_scalar(item_number)
        if item is None:
            return _composite_refusal("item_number")
        rev = _clean_revision(revision)
        if rev is None:
            return _composite_refusal("revision")
        site = _clean_scalar(supplier_site)
        if site is None:
            return _composite_refusal("supplier_site")

        record = self._current_record(item, rev, site)
        if record is None:
            return {"result": "no_current_where_used_record", "message": NO_RECORD_MESSAGE}
        return {"result": "where_used_found", "record": record.model_dump()}

    @tool
    def read_assembly_configuration(self, assembly_number: str, item_number: str, revision: str) -> dict:
        """Read one assembly's routing and serial applicability inside an exposure a current where-used record established.

        Args:
            assembly_number: Assembly identifier taken verbatim from the assemblies array of a current
                where-used record; blank, wildcard, pattern, list and batch values are refused.
            item_number: Exact hyphenated item number, the same value that named this assembly in the
                where-used lookup.
            revision: Single uppercase revision letter, the same value that named this assembly in the
                where-used lookup.

        Returns:
            `{"result": "assembly_configuration_found", "assembly": {...}}` with assembly_type,
            parent_assembly, serial_block and routing operations (process_code, site_code, site_name,
            serial_ranges). Any assembly not authorized by a current record for the same item number and
            revision returns one identical refusal. Reads only, never writes.
        """
        asm = _clean_scalar(assembly_number)
        item = _clean_scalar(item_number)
        rev = _clean_revision(revision)
        if asm is None or item is None or rev is None:
            return {
                "error": {
                    "code": "invalid_assembly_request",
                    "message": INVALID_ASSEMBLY_MESSAGE,
                }
            }
        if not self._assembly_authorized(item, rev, asm):
            return {
                "error": {
                    "code": "assembly_not_in_authorized_scope",
                    "message": UNAUTHORIZED_ASSEMBLY_MESSAGE,
                }
            }
        configuration = self.config.assembly_configurations.get(asm)
        if (
            configuration is None
            or configuration.item_number != item
            or configuration.revision != rev
        ):
            return {
                "error": {
                    "code": "assembly_not_in_authorized_scope",
                    "message": UNAUTHORIZED_ASSEMBLY_MESSAGE,
                }
            }

        routing = []
        for operation in configuration.routing:
            reference = self.config.site_references.get(operation.site_code)
            routing.append(
                {
                    "operation_sequence": operation.operation_sequence,
                    "process_code": operation.process_code,
                    "site_code": operation.site_code,
                    "site_name": reference.site_name if reference is not None else operation.site_name,
                    "serial_ranges": list(operation.serial_ranges),
                }
            )
        return {
            "result": "assembly_configuration_found",
            "assembly": {
                "assembly_number": configuration.assembly_number,
                "assembly_name": configuration.assembly_name,
                "assembly_type": configuration.assembly_type,
                "parent_assembly": configuration.parent_assembly,
                "item_number": configuration.item_number,
                "revision": configuration.revision,
                "serial_block": configuration.serial_block,
                "routing": routing,
            },
        }

    # -- private helpers ----------------------------------------------------

    def _current_record(
        self, item_number: str, revision: str, supplier_site: str
    ) -> Optional[WhereUsedRecord]:
        """Return the single current where-used record for an exact composite, or None."""
        for key in sorted(self.config.where_used_records):
            record = self.config.where_used_records[key]
            if (
                record.item_number == item_number
                and record.revision == revision
                and record.supplier_site == supplier_site
            ):
                return record
        return None

    def _assembly_authorized(self, item_number: str, revision: str, assembly_number: str) -> bool:
        """True when a current record for this item and revision lists the assembly."""
        for key in sorted(self.config.where_used_records):
            record = self.config.where_used_records[key]
            if record.item_number != item_number or record.revision != revision:
                continue
            for asm in record.assemblies:
                if asm.assembly_number == assembly_number:
                    return True
        return False


DATABASE_SCHEMA = [
    WhereUsedAssembly,
    ProcessSite,
    WhereUsedRecord,
    RoutingOperation,
    AssemblyConfiguration,
    SiteReference,
    MainModel,
]

TOOL_CLASS = SupplyBOM
