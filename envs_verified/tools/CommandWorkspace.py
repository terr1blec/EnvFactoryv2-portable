"""CommandWorkspace: an offline, JSON-backed virtual file and command console.

Everything persistent (files, directories, cwd, run records, export snapshots) lives in
the Pydantic state model below and survives JSON serialisation. No host filesystem,
subprocess, network, import or Python evaluation is performed anywhere in this module:
`execute_command` runs a documented finite text-processing pipeline implemented with
plain string operations.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

WORKSPACE_ROOT = "/workspace"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

MAX_FILE_BYTES = 262144
MAX_FILE_LINES = 20000
MAX_COMMAND_CHARS = 4096
MAX_STAGES = 4
MAX_CAPTURE_BYTES = 65536
MAX_CAPTURE_LINES = 5000
MAX_SEARCH_HITS = 200
MAX_PATH_CHARS = 1024

MEDIA_TYPES = ("text/plain", "text/csv", "application/json")

SHA_EMPTY = hashlib.sha256(b"").hexdigest()


# --------------------------------------------------------------------------- text helpers
def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_count(text: str) -> int:
    """LF terminators when the text ends with LF, else terminators + 1, and 0 when empty."""
    if text == "":
        return 0
    terminators = text.count("\n")
    if text.endswith("\n"):
        return terminators
    return terminators + 1


def _line_spans(text: str) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        newline = text.find("\n", index)
        if newline == -1:
            spans.append((index, length))
            break
        spans.append((index, newline + 1))
        index = newline + 1
    return spans


def _split_lines(text: str) -> List[str]:
    lines: List[str] = []
    for start, end in _line_spans(text):
        segment = text[start:end]
        if segment.endswith("\n"):
            segment = segment[:-1]
        lines.append(segment)
    return lines


def _slice_lines(text: str, start_index: int, count: int) -> str:
    spans = _line_spans(text)
    if count <= 0 or start_index >= len(spans) or start_index < 0:
        return ""
    end_index = min(start_index + count, len(spans))
    return text[spans[start_index][0]: spans[end_index - 1][1]]


def _join_lines(lines: List[str]) -> str:
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def _capture(text: str) -> Tuple[str, int, int, str, bool]:
    byte_count = len(text.encode("utf-8"))
    line_count = _line_count(text)
    digest = _sha256(text)
    truncated = False
    captured = text
    spans = _line_spans(text)
    if len(spans) > MAX_CAPTURE_LINES:
        captured = text[spans[0][0]: spans[MAX_CAPTURE_LINES - 1][1]]
        truncated = True
    encoded = captured.encode("utf-8")
    if len(encoded) > MAX_CAPTURE_BYTES:
        captured = encoded[:MAX_CAPTURE_BYTES].decode("utf-8", "ignore")
        truncated = True
    return captured, byte_count, line_count, digest, truncated


def _parent(path: str) -> Optional[str]:
    if path == WORKSPACE_ROOT or path == "/":
        return None
    head = path.rsplit("/", 1)[0]
    return head or "/"


def _name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def _workspace_relative(path: str) -> str:
    if path == WORKSPACE_ROOT:
        return ""
    if path.startswith(WORKSPACE_ROOT + "/"):
        return path[len(WORKSPACE_ROOT) + 1:]
    return path


def _glob_to_regex(pattern: str, allow_slash: bool = True) -> "re.Pattern[str]":
    out: List[str] = []
    index = 0
    length = len(pattern)
    while index < length:
        char = pattern[index]
        if char == "*":
            if index + 1 < length and pattern[index + 1] == "*":
                index += 2
                if index < length and pattern[index] == "/":
                    out.append("(?:.*/)?")
                    index += 1
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
            index += 1
            continue
        if char == "?":
            out.append("[^/]")
            index += 1
            continue
        if char == "[":
            cursor = index + 1
            if cursor < length and pattern[cursor] in "!^":
                cursor += 1
            if cursor < length and pattern[cursor] == "]":
                cursor += 1
            while cursor < length and pattern[cursor] != "]":
                cursor += 1
            if cursor >= length:
                raise ValueError("unterminated character class")
            body = pattern[index + 1:cursor]
            if body.startswith("!"):
                body = "^" + body[1:]
            out.append("[" + body + "]")
            index = cursor + 1
            continue
        out.append(re.escape(char))
        index += 1
    if not allow_slash and "/" in pattern:
        raise ValueError("separator not allowed")
    return re.compile("^" + "".join(out) + "$")


def _parse_ranges(spec: str) -> List[Tuple[int, Optional[int]]]:
    ranges: List[Tuple[int, Optional[int]]] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty range")
        match = re.fullmatch(r"(\d+)-(\d+)", part)
        if match:
            start = int(match.group(1))
            end = int(match.group(2))
            if start < 1 or end < start:
                raise ValueError("bad range")
            ranges.append((start, end))
            continue
        match = re.fullmatch(r"(\d+)-", part)
        if match:
            start = int(match.group(1))
            if start < 1:
                raise ValueError("bad range")
            ranges.append((start, None))
            continue
        match = re.fullmatch(r"-(\d+)", part)
        if match:
            end = int(match.group(1))
            if end < 1:
                raise ValueError("bad range")
            ranges.append((1, end))
            continue
        match = re.fullmatch(r"(\d+)", part)
        if match:
            start = int(match.group(1))
            if start < 1:
                raise ValueError("bad range")
            ranges.append((start, start))
            continue
        raise ValueError("bad range")
    if not ranges:
        raise ValueError("empty list")
    return ranges


# --------------------------------------------------------------------------- seed content
SEED_README = (
    "Bellwether Data Workshop - analyst command workspace\n"
    "===================================================\n"
    "\n"
    "This console is an offline, JSON-backed virtual filesystem. It is not a host\n"
    "shell, not Bash and not Python: there is no subprocess, network connection,\n"
    "import, environment variable or host file behind it.\n"
    "\n"
    "Root: /workspace (fixed). The console starts in /workspace.\n"
    "Opening layout:\n"
    "  README.txt           this orientation note\n"
    "  inputs/sample.csv    generic example rows, not the Halverson client export\n"
    "  config/checks.json   the intended current check rule\n"
    "  work/checks.json     a deliberately outdated copy of that rule\n"
    "  intake/halverson_q2_2026/  fictional raw shipments/stops/terminals bundle\n"
    "    delivery_notes.txt      provenance, source units and explicit intake handoff\n"
    "    correction_notice.txt   row-level evidence for a corrected-input branch\n"
    "    programs/analyze.py     reference text for Workbench fixed simulation\n"
    "These are invented opening inputs, not real client data or final analysis answers.\n"
    "\n"
    "Call get_command_reference for the finite pipeline grammar and the closed\n"
    "utility catalog (cat, grep, wc, head, tail, sort, uniq, cut). Unknown\n"
    "commands, options and syntax fail honestly with a nonzero exit status.\n"
    "\n"
    "Exporting a file only freezes a snapshot inside this console. It never\n"
    "writes into Workbench: pass the returned handoff block to Workbench's own\n"
    "place_file tool yourself.\n"
)

SEED_SAMPLE_CSV = (
    "terminal,reason,dwell_minutes,weight_lb,distance_mi\n"
    "DUL,WX,42,18000,120\n"
    "DUL,,35,16500,118\n"
    "SUP,DRV,58,24000,150\n"
    "SUP,DOCK,61,22000,142\n"
    "CLQ,MECH,27,9000,60\n"
)

SEED_CONFIG_CHECKS = (
    "{\n"
    '  "expected_terminals": ["DUL", "SUP", "CLQ"],\n'
    '  "expected_reason_codes": ["WX", "DRV", "DOCK", "MECH", "CUST"],\n'
    '  "allow_blank_reason": true,\n'
    '  "dwell_reporting_unit": "hours",\n'
    '  "shipment_header": ["terminal", "reason", "dwell_minutes", "weight_lb", "distance_mi"]\n'
    "}\n"
)

SEED_WORK_CHECKS = (
    "{\n"
    '  "expected_terminals": ["DUL", "SUP"],\n'
    '  "expected_reason_codes": ["WX", "DRV", "DOCK", "MECH", "CUST"],\n'
    '  "allow_blank_reason": false,\n'
    '  "dwell_reporting_unit": "minutes",\n'
    '  "shipment_header": ["terminal", "reason", "dwell_minutes", "weight_lb", "distance_mi"]\n'
    "}\n"
)


# Fictional raw intake assets: data literals only; no new runtime API or execution.
SEED_HALVERSON_SHIPMENTS = (
    'shipment_id,terminal_code,reason_code,dwell_minutes,weight_lb,distance_mi,ship_date\n'
    'HFQ2-001,DUL,WX,74,18120,146,2026-04-01\n'
    'HFQ2-002,DUL,DRV,53,12750,109,2026-04-15\n'
    'HFQ2-003,DUL,DOCK,112,24600,202,2026-05-04\n'
    'HFQ2-004,DUL,MECH,189,9200,71,2026-05-21\n'
    'HFQ2-005,DUL,CUST,96,28450,273,2026-06-11\n'
    'HFQ2-006,DUL,,41,15100,128,2026-06-30\n'
    'HFQ2-007,SUP,WX,88,21400,196,2026-04-02\n'
    'HFQ2-008,SUP,DRV,66,13650,116,2026-04-19\n'
    'HFQ2-009,DUL,DOCK,93,30100,254,2026-05-08\n'
    'HFQ2-010,SUP,MECH,204,10750,92,2026-05-26\n'
    'HFQ2-011,SUP,CUST,121,32700,348,2026-06-16\n'
    'HFQ2-012,SUP,,58,17650,164,2026-06-29\n'
    'HFQ2-013,CLQ,WX,62,9900,83,2026-04-03\n'
    'HFQ2-014,CLQ,DRV,47,8450,67,2026-04-23\n'
    'HFQ2-015,CLQ,DOCK,105,19200,181,2026-05-12\n'
    'HFQ2-016,CLQ,MECH,172,7350,55,2026-05-29\n'
    'HFQ2-017,CLQ,CUST,86,23500,226,2026-06-20\n'
    'HFQ2-018,CLQ,,36,11400,97,2026-06-30\n'
    'HFQ2-019,DUL,WX,57,16400,137,2026-03-28\n'
    'HFQ2-020,DUL,,69,15800,142,2026-07-02\n'
    'HFQ2-021,SUP,DRV,81,14300,125,2026-03-31\n'
    'HFQ2-022,SUP,CUST,118,29800,319,2026-07-01\n'
    'HFQ2-023,CLQ,,44,10600,91,2026-03-29\n'
    'HFQ2-024,CLQ,MECH,153,7800,63,2026-07-03\n'
)

SEED_HALVERSON_STOPS = (
    'stop_id,shipment_id,terminal_code,stop_type,stop_at\n'
    'HFST-001,HFQ2-001,DUL,ARRIVE,2026-04-01T13:00:00Z\n'
    'HFST-002,HFQ2-001,DUL,DEPART,2026-04-01T14:14:00Z\n'
    'HFST-003,HFQ2-002,DUL,ARRIVE,2026-04-15T13:00:00Z\n'
    'HFST-004,HFQ2-002,DUL,DEPART,2026-04-15T13:53:00Z\n'
    'HFST-005,HFQ2-003,DUL,ARRIVE,2026-05-04T13:00:00Z\n'
    'HFST-006,HFQ2-003,DUL,DEPART,2026-05-04T14:52:00Z\n'
    'HFST-007,HFQ2-004,DUL,ARRIVE,2026-05-21T13:00:00Z\n'
    'HFST-008,HFQ2-004,DUL,DEPART,2026-05-21T16:09:00Z\n'
    'HFST-009,HFQ2-005,DUL,ARRIVE,2026-06-11T13:00:00Z\n'
    'HFST-010,HFQ2-005,DUL,DEPART,2026-06-11T14:36:00Z\n'
    'HFST-011,HFQ2-006,DUL,ARRIVE,2026-06-30T13:00:00Z\n'
    'HFST-012,HFQ2-006,DUL,DEPART,2026-06-30T13:41:00Z\n'
    'HFST-013,HFQ2-007,SUP,ARRIVE,2026-04-02T13:00:00Z\n'
    'HFST-014,HFQ2-007,SUP,DEPART,2026-04-02T14:28:00Z\n'
    'HFST-015,HFQ2-008,SUP,ARRIVE,2026-04-19T13:00:00Z\n'
    'HFST-016,HFQ2-008,SUP,DEPART,2026-04-19T14:06:00Z\n'
    'HFST-017,HFQ2-009,DUL,ARRIVE,2026-05-08T13:00:00Z\n'
    'HFST-018,HFQ2-009,DUL,DEPART,2026-05-08T14:33:00Z\n'
    'HFST-019,HFQ2-010,SUP,ARRIVE,2026-05-26T13:00:00Z\n'
    'HFST-020,HFQ2-010,SUP,DEPART,2026-05-26T16:24:00Z\n'
    'HFST-021,HFQ2-011,SUP,ARRIVE,2026-06-16T13:00:00Z\n'
    'HFST-022,HFQ2-011,SUP,DEPART,2026-06-16T15:01:00Z\n'
    'HFST-023,HFQ2-012,SUP,ARRIVE,2026-06-29T13:00:00Z\n'
    'HFST-024,HFQ2-012,SUP,DEPART,2026-06-29T13:58:00Z\n'
    'HFST-025,HFQ2-013,CLQ,ARRIVE,2026-04-03T13:00:00Z\n'
    'HFST-026,HFQ2-013,CLQ,DEPART,2026-04-03T14:02:00Z\n'
    'HFST-027,HFQ2-014,CLQ,ARRIVE,2026-04-23T13:00:00Z\n'
    'HFST-028,HFQ2-014,CLQ,DEPART,2026-04-23T13:47:00Z\n'
    'HFST-029,HFQ2-015,CLQ,ARRIVE,2026-05-12T13:00:00Z\n'
    'HFST-030,HFQ2-015,CLQ,DEPART,2026-05-12T14:45:00Z\n'
    'HFST-031,HFQ2-016,CLQ,ARRIVE,2026-05-29T13:00:00Z\n'
    'HFST-032,HFQ2-016,CLQ,DEPART,2026-05-29T15:52:00Z\n'
    'HFST-033,HFQ2-017,CLQ,ARRIVE,2026-06-20T13:00:00Z\n'
    'HFST-034,HFQ2-017,CLQ,DEPART,2026-06-20T14:26:00Z\n'
    'HFST-035,HFQ2-018,CLQ,ARRIVE,2026-06-30T13:00:00Z\n'
    'HFST-036,HFQ2-018,CLQ,DEPART,2026-06-30T13:36:00Z\n'
    'HFST-037,HFQ2-019,DUL,ARRIVE,2026-03-28T13:00:00Z\n'
    'HFST-038,HFQ2-019,DUL,DEPART,2026-03-28T13:57:00Z\n'
    'HFST-039,HFQ2-020,DUL,ARRIVE,2026-07-02T13:00:00Z\n'
    'HFST-040,HFQ2-020,DUL,DEPART,2026-07-02T14:09:00Z\n'
    'HFST-041,HFQ2-021,SUP,ARRIVE,2026-03-31T13:00:00Z\n'
    'HFST-042,HFQ2-021,SUP,DEPART,2026-03-31T14:21:00Z\n'
    'HFST-043,HFQ2-022,SUP,ARRIVE,2026-07-01T13:00:00Z\n'
    'HFST-044,HFQ2-022,SUP,DEPART,2026-07-01T14:58:00Z\n'
    'HFST-045,HFQ2-023,CLQ,ARRIVE,2026-03-29T13:00:00Z\n'
    'HFST-046,HFQ2-023,CLQ,DEPART,2026-03-29T13:44:00Z\n'
    'HFST-047,HFQ2-024,CLQ,ARRIVE,2026-07-03T13:00:00Z\n'
    'HFST-048,HFQ2-024,CLQ,DEPART,2026-07-03T15:33:00Z\n'
)

SEED_HALVERSON_TERMINALS = (
    'terminal_code,terminal_name,time_zone\n'
    'DUL,Duluth,America/Chicago\n'
    'SUP,Superior,America/Chicago\n'
    'CLQ,Cloquet,America/Chicago\n'
)

SEED_HALVERSON_NOTES = (
    'FICTIONAL SEED INPUT - NOT A REAL CLIENT DELIVERY OR AN ANALYSIS RESULT\n'
    'This small Halverson Freight Q2 2026 bundle is invented offline scenario data.\n'
    'It has never been fetched from a client, private system, or external service.\n'
    'The CSV files are raw intake material, not final figures, query receipts, or reports.\n'
    'No dataset/case/query/run reference is pre-issued by these files.\n'
    '\n'
    'Delivery context: received 2026-07-20T08:15:00-05:00, fictional CLIENT_UPLOAD.\n'
    'Analysis window: ship_date from 2026-04-01 through 2026-06-30 inclusive in\n'
    'America/Chicago; the export deliberately also contains dates outside that window.\n'
    'Use the actual BriefDesk-issued case reference; do not mistake this folder name\n'
    'for an issued case, dataset, or approval reference.\n'
    '\n'
    'shipments.csv is one row per shipment, keyed by shipment_id. terminal_code joins\n'
    'terminals.csv. reason_code is the literal client value: WX, DRV, DOCK, MECH, CUST,\n'
    'or the empty string. Preserve the empty-string group; do not turn it into NULL or\n'
    'silently drop it. dwell_minutes is integer minutes; weight_lb is integer pounds;\n'
    'distance_mi is integer miles; ship_date is an ISO calendar date. Source units are\n'
    'not report units. No rows contain dwell_hours or precomputed ton-mile values.\n'
    '\n'
    'stops.csv is a separate raw event table keyed by stop_id, with shipment_id as a\n'
    'foreign key, terminal_code, stop_type ARRIVE/DEPART, and UTC stop_at instants.\n'
    'Each shipment has two stop events. terminals.csv is the three-code master table,\n'
    'keyed by terminal_code, with terminal_name and IANA time_zone.\n'
    '\n'
    'One Superior shipment was miscoded as DUL in both delivered event/source tables;\n'
    'correction_notice.txt identifies the shipment and its two associated stop events.\n'
    'The initial CSVs agree with each other; only the later fictional client notice\n'
    'establishes the corrected SUP label. Preserve delivered bytes as version 1 before\n'
    'recording a correction; the notice is not authority to overwrite a published version.\n'
    '\n'
    'Intake is explicit, not automatic: list/read these files through CommandWorkspace.\n'
    'Parse headers and rows, calculate observed literal values, and carry the returned\n'
    'exact-byte SHA256/size into DataShelf.register_delivery_folder. Register the three\n'
    'CSVs with paths shipments.csv, stops.csv, terminals.csv and table_source or\n'
    'reference_master roles. Document numeric units and publish a real dataset version.\n'
    'DataShelf stores manifests/column inventory, not these file contents. QueryBench\n'
    'therefore needs explicit rows parsed from the same read_file text when mirroring\n'
    'the published version. Map DataShelf integer/min/lb/mi to QueryBench\n'
    'bigint/minutes/pounds/miles; map datetime to timestamp; preserve source hashes.\n'
    '\n'
    'The sibling program programs/analyze.py is a reference program text asset for\n'
    'Workbench.place_file, not an executable available to CommandWorkspace. Workbench\n'
    'runs a fixed simulator under its python3 command; it does not evaluate this text\n'
    'as arbitrary Python. Its expected input columns are terminal,reason_code,\n'
    'dwell_hours,shipment_count. Derive that input only after real window-filtered\n'
    'queries, grouping and unit conversion; it is intentionally absent from this seed.\n'
    'Use CalcDesk for conversions/statistics; do not label minutes as hours.\n'
    '\n'
    'For handoff, call CommandWorkspace.export_file with content_kind=text and the\n'
    'appropriate receiving media type, then pass the returned handoff explicitly to\n'
    'Workbench.place_file. Export changes no sibling state. For analyze.py use\n'
    'suggested_relative_path=analyze.py and media_type=text/x-python; raw CSV may be\n'
    "placed under raw/ as evidence, but is not the simulator's grouped input.\n"
)

SEED_HALVERSON_CORRECTION = (
    'FICTIONAL RAW CORRECTION NOTICE - NOT AN ANALYSIS ANSWER\n'
    'Notice identifier (local document label only): HF-CORR-009\n'
    'Issued: 2026-07-20T08:30:00-05:00 by fictional terminal operations.\n'
    'Superior shipment HFQ2-009 was miscoded as DUL in the delivered export.\n'
    'For shipments.csv shipment_id HFQ2-009, replace terminal_code DUL with SUP.\n'
    'For stops.csv stop_id HFST-017 and HFST-018 (both belonging to HFQ2-009),\n'
    'replace terminal_code DUL with SUP as part of the same source correction.\n'
    'The delivered shipment and stop rows agree on DUL; this fictional client notice\n'
    'supplies the corrected SUP fact. All other fields stay unchanged: reason DOCK,\n'
    'ship_date 2026-05-08, dwell_minutes 93, weight_lb 30100, distance_mi 254, and\n'
    'ARRIVE 13:00:00Z / DEPART 14:33:00Z. No duration correction is requested.\n'
    'This is raw corrected-input evidence, not a stored calculation or aggregate.\n'
    'Do not silently edit a published version. If accepted, preserve original bytes,\n'
    'create corrected copies of both CSVs through public filesystem calls, register\n'
    'both replacement sources in DataShelf, re-inventory, publish one superseding\n'
    'version, mirror it in QueryBench and explicitly rerun the dependent analysis.\n'
    'No corrected CSV or revised group/terminal totals are precomputed in this bundle.\n'
)

SEED_HALVERSON_PROGRAM = (
    '"""Fictional analyst reference program text, not precomputed analysis output.\n'
    '\n'
    'Workbench.run_analysis accepts python3 plus a placed program file, but its runner\n'
    'is a fixed in-memory simulator. It never executes this Python body. This source\n'
    'is a reviewable description of the intended weighted aggregation and contains no\n'
    'case-specific answers. CommandWorkspace cannot execute Python or host commands.\n'
    '\n'
    'Expected downstream-derived CSV: terminal,reason_code,dwell_hours,shipment_count.\n'
    "First filter raw shipments to the issued brief's window; group through QueryBench\n"
    'and convert minutes to hours through CalcDesk. Do not pass raw minutes as hours.\n'
    'The simulator CLI accepts --input, --out-dir and --fail-on-empty. Program placement\n'
    'and input placement must carry their actual upstream source_reference values.\n'
    '"""\n'
    'from decimal import Decimal\n'
    '\n'
    '\n'
    'def summarize(rows):\n'
    '    """Reference-only pure transformation of supplied rows; no I/O or embedded data."""\n'
    '    groups = {}\n'
    '    terminal_totals = {}\n'
    '    for row in rows:\n'
    '        terminal = row["terminal"]\n'
    '        reason = row["reason_code"] or "(blank)"\n'
    '        hours = Decimal(row["dwell_hours"])\n'
    '        count = int(row["shipment_count"])\n'
    '        if not terminal or not hours.is_finite() or count < 0:\n'
    '            raise ValueError("invalid input row")\n'
    '        key = (terminal, reason)\n'
    '        weighted, n = groups.get(key, (Decimal(0), 0))\n'
    '        groups[key] = (weighted + hours * count, n + count)\n'
    '        weighted, n = terminal_totals.get(terminal, (Decimal(0), 0))\n'
    '        terminal_totals[terminal] = (weighted + hours * count, n + count)\n'
    '    result = []\n'
    '    for (terminal, reason), (weighted, count) in sorted(groups.items()):\n'
    '        terminal_weighted, terminal_count = terminal_totals[terminal]\n'
    '        result.append({\n'
    '            "terminal": terminal,\n'
    '            "reason_code": reason,\n'
    '            "dwell_hours": weighted / count if count else Decimal(0),\n'
    '            "shipment_count": count,\n'
    '            "weighted_dwell_hours": terminal_weighted / terminal_count if terminal_count else Decimal(0),\n'
    '        })\n'
    '    return result\n'
)

SEED_FILES: List[Tuple[str, str, str]] = [
    ("/workspace/README.txt", SEED_README, "text/plain"),
    ("/workspace/inputs/sample.csv", SEED_SAMPLE_CSV, "text/csv"),
    ("/workspace/config/checks.json", SEED_CONFIG_CHECKS, "application/json"),
    ("/workspace/work/checks.json", SEED_WORK_CHECKS, "application/json"),
    ("/workspace/intake/halverson_q2_2026/shipments.csv", SEED_HALVERSON_SHIPMENTS, "text/csv"),
    ("/workspace/intake/halverson_q2_2026/stops.csv", SEED_HALVERSON_STOPS, "text/csv"),
    ("/workspace/intake/halverson_q2_2026/terminals.csv", SEED_HALVERSON_TERMINALS, "text/csv"),
    ("/workspace/intake/halverson_q2_2026/delivery_notes.txt", SEED_HALVERSON_NOTES, "text/plain"),
    ("/workspace/intake/halverson_q2_2026/correction_notice.txt", SEED_HALVERSON_CORRECTION, "text/plain"),
    ("/workspace/intake/halverson_q2_2026/programs/analyze.py", SEED_HALVERSON_PROGRAM, "text/plain"),
]

SEED_DIRECTORY_PATHS = [
    "/workspace",
    "/workspace/inputs",
    "/workspace/config",
    "/workspace/work",
    "/workspace/intake",
    "/workspace/intake/halverson_q2_2026",
    "/workspace/intake/halverson_q2_2026/programs",
]


# --------------------------------------------------------------------------- models
class VirtualFile(BaseModel):
    path: str = Field(description="Absolute normalized path at or below /workspace.")
    name: str = Field(description="Final path segment.")
    parent_path: str = Field(description="Absolute path of the containing directory.")
    content: str = Field(description="Exact UTF-8 text, stored byte-identically.")
    media_type: Literal["text/plain", "text/csv", "application/json"] = "text/plain"
    size_bytes: int = Field(default=0, ge=0, description="UTF-8 byte length of content.")
    line_count: int = Field(default=0, ge=0, description="Logical line count of content.")
    sha256: str = Field(default=SHA_EMPTY, description="Lowercase SHA-256 hex over the exact bytes.")
    revision: int = Field(default=1, ge=1, description="Monotonic revision for this path.")
    origin: Literal["seed", "write", "edit", "copy", "move"] = "seed"
    created_at: str = INITIAL_TIME
    updated_at: str = INITIAL_TIME


class VirtualDirectory(BaseModel):
    path: str = Field(description="Absolute normalized path at or below /workspace.")
    name: str = Field(description="Final path segment; the root is named workspace.")
    parent_path: Optional[str] = Field(default=None, description="Absolute parent, null for the root.")
    child_file_count: int = Field(default=0, ge=0)
    child_directory_count: int = Field(default=0, ge=0)
    origin: Literal["seed", "make_directory", "write_file", "move"] = "seed"
    created_at: str = INITIAL_TIME
    updated_at: str = INITIAL_TIME


class ConsoleState(BaseModel):
    root_path: str = WORKSPACE_ROOT
    cwd: str = Field(default=WORKSPACE_ROOT, description="Absolute existing directory used for relative paths.")
    next_run_number: int = Field(default=1, ge=1)
    next_export_number: int = Field(default=1, ge=1)
    updated_at: str = INITIAL_TIME


class RunStage(BaseModel):
    index: int = Field(ge=1)
    utility: str
    options: List[str] = Field(default_factory=list)
    operands: List[str] = Field(default_factory=list)
    exit_status: int = 0
    error_summary: Optional[str] = None


class RunInputFile(BaseModel):
    path: str
    sha256: str
    size_bytes: int = 0
    line_count: int = 0


class CommandRun(BaseModel):
    run_reference: str
    run_number: int = Field(ge=1)
    case_reference: Optional[str] = None
    working_directory: str
    command_line: str
    stages: List[RunStage] = Field(default_factory=list)
    stage_count: int = 0
    status: Literal["succeeded", "failed"] = "failed"
    exit_status: int = 2
    stdout: str = ""
    stdout_byte_count: int = 0
    stdout_line_count: int = 0
    stdout_sha256: str = SHA_EMPTY
    stdout_truncated: bool = False
    stderr: str = ""
    stderr_byte_count: int = 0
    stderr_line_count: int = 0
    stderr_sha256: str = SHA_EMPTY
    stderr_truncated: bool = False
    input_files: List[RunInputFile] = Field(default_factory=list)
    error_summary: Optional[str] = None
    recorded_at: str = INITIAL_TIME


class ExportRecord(BaseModel):
    export_reference: str
    export_number: int = Field(ge=1)
    path: str
    content: str
    sha256: str
    size_bytes: int = 0
    line_count: int = 0
    revision: int = 1
    case_reference: str
    suggested_relative_path: str
    content_kind: str
    media_type: str
    status: Literal["active", "superseded"] = "active"
    superseded_by_export_reference: Optional[str] = None
    created_at: str = INITIAL_TIME


def _seed_files() -> Dict[str, VirtualFile]:
    files: Dict[str, VirtualFile] = {}
    for path, content, media in SEED_FILES:
        parent = _parent(path) or WORKSPACE_ROOT
        files[path] = VirtualFile(
            path=path,
            name=_name(path),
            parent_path=parent,
            content=content,
            media_type=media,
            size_bytes=len(content.encode("utf-8")),
            line_count=_line_count(content),
            sha256=_sha256(content),
            revision=1,
            origin="seed",
            created_at=INITIAL_TIME,
            updated_at=INITIAL_TIME,
        )
    return files


def _seed_directories() -> Dict[str, VirtualDirectory]:
    directories: Dict[str, VirtualDirectory] = {}
    files = _seed_files()
    for path in SEED_DIRECTORY_PATHS:
        directories[path] = VirtualDirectory(
            path=path,
            name=_name(path),
            parent_path=_parent(path),
            child_file_count=0,
            child_directory_count=0,
            origin="seed",
            created_at=INITIAL_TIME,
            updated_at=INITIAL_TIME,
        )
    for path in SEED_DIRECTORY_PATHS:
        directories[path].child_file_count = sum(
            1 for item in files.values() if item.parent_path == path
        )
        directories[path].child_directory_count = sum(
            1 for item in directories.values() if item.parent_path == path
        )
    return directories


class CommandWorkspaceState(BaseModel):
    current_time: str = INITIAL_TIME
    files: Dict[str, VirtualFile] = Field(default_factory=_seed_files)
    directories: Dict[str, VirtualDirectory] = Field(default_factory=_seed_directories)
    console: ConsoleState = Field(default_factory=ConsoleState)
    runs: Dict[str, CommandRun] = Field(default_factory=dict)
    exports: Dict[str, ExportRecord] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    VirtualFile,
    VirtualDirectory,
    ConsoleState,
    RunStage,
    RunInputFile,
    CommandRun,
    ExportRecord,
    CommandWorkspaceState,
]


AUTHORING_POLICY = {
    "seed": ["/files", "/directories", "/console/cwd"],
    "advance": [],
    "protected": [
        "/runs",
        "/exports",
        "/console/next_run_number",
        "/console/next_export_number",
    ],
    "collections": {
        "/files": {"key": "path"},
        "/directories": {"key": "path"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of CommandWorkspace state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode {mode!r} is not 'seed' or 'advance'")

    for table in ("runs", "exports"):
        if before.get(table) != after.get(table):
            raise ValueError(
                f"/{table}: run and export history is produced only by execute_command and "
                f"export_file and cannot be authored in {mode} mode"
            )

    files = after.get("files")
    directories = after.get("directories")
    if not isinstance(files, dict) or not isinstance(directories, dict):
        raise ValueError("/files and /directories must be objects keyed by absolute path")
    if WORKSPACE_ROOT not in directories:
        raise ValueError(f"/directories: the root directory {WORKSPACE_ROOT} is required")

    for path, directory in directories.items():
        if not isinstance(directory, dict):
            raise ValueError(f"/directories/{path}: each row must be an object")
        if directory.get("path") != path:
            raise ValueError(f"/directories/{path}/path: must equal its key {path!r}")
        if path == WORKSPACE_ROOT:
            if directory.get("parent_path") is not None:
                raise ValueError(f"/directories/{path}/parent_path: the root must have parent_path null")
            if directory.get("name") != "workspace":
                raise ValueError(f"/directories/{path}/name: the root directory must be named 'workspace'")
        else:
            parent = directory.get("parent_path")
            if parent not in directories:
                raise ValueError(
                    f"/directories/{path}/parent_path: {parent!r} is not a declared directory; "
                    f"declare the parent first"
                )
            if directory.get("name") != _name(path):
                raise ValueError(f"/directories/{path}/name: must equal the final path segment {_name(path)!r}")
        if path in files:
            raise ValueError(f"/directories/{path}: {path!r} is also declared as a file")

    file_counts: Dict[str, int] = {path: 0 for path in directories}
    directory_counts: Dict[str, int] = {path: 0 for path in directories}
    for path, item in files.items():
        if not isinstance(item, dict):
            raise ValueError(f"/files/{path}: each row must be an object")
        if item.get("path") != path:
            raise ValueError(f"/files/{path}/path: must equal its key {path!r}")
        if item.get("name") != _name(path):
            raise ValueError(f"/files/{path}/name: must equal the final path segment {_name(path)!r}")
        parent = item.get("parent_path")
        if parent not in directories:
            raise ValueError(
                f"/files/{path}/parent_path: {parent!r} is not a declared directory; "
                f"declare the parent directory first"
            )
        content = item.get("content")
        if not isinstance(content, str):
            raise ValueError(f"/files/{path}/content: must be a string")
        expected_sha = _sha256(content)
        if item.get("sha256") != expected_sha:
            raise ValueError(
                f"/files/{path}/sha256: must be the SHA-256 of content ({expected_sha}); "
                f"content and digest must agree"
            )
        expected_size = len(content.encode("utf-8"))
        if item.get("size_bytes") != expected_size:
            raise ValueError(f"/files/{path}/size_bytes: must be {expected_size} for the given content")
        expected_lines = _line_count(content)
        if item.get("line_count") != expected_lines:
            raise ValueError(f"/files/{path}/line_count: must be {expected_lines} for the given content")
        file_counts[parent] += 1

    for directory in directories.values():
        parent = directory.get("parent_path")
        if parent in directory_counts:
            directory_counts[parent] += 1

    for path, directory in directories.items():
        expected_files = file_counts[path]
        expected_dirs = directory_counts[path]
        declared_files = directory.get("child_file_count")
        if declared_files is not None and declared_files != expected_files:
            raise ValueError(
                f"/directories{path}/child_file_count: must be {expected_files} "
                f"(the declared direct child files) or omitted"
            )
        declared_dirs = directory.get("child_directory_count")
        if declared_dirs is not None and declared_dirs != expected_dirs:
            raise ValueError(
                f"/directories{path}/child_directory_count: must be {expected_dirs} "
                f"(the declared direct child directories) or omitted"
            )

    console = after.get("console") or {}
    cwd = console.get("cwd")
    if cwd not in directories:
        raise ValueError(
            f"/console/cwd: {cwd!r} is not a declared directory; cwd must always name an existing directory"
        )


# --------------------------------------------------------------------------- runtime helpers
class WorkspaceError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> Dict[str, Any]:
        error: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


class _SyntaxError(Exception):
    pass


OPTION_SPEC: Dict[str, Dict[str, int]] = {
    "cat": {},
    "grep": {"-i": 0, "-v": 0, "-c": 0, "-n": 0},
    "wc": {"-l": 0, "-w": 0, "-c": 0},
    "head": {"-n": 1},
    "tail": {"-n": 1},
    "sort": {"-n": 0, "-r": 0, "-u": 0, "-k": 1, "-t": 1},
    "uniq": {"-c": 0, "-d": 0, "-u": 0},
    "cut": {"-d": 1, "-f": 1, "-c": 1, "-s": 0},
}

SINGLE_FILE_UTILITIES = ("head", "tail", "sort", "uniq", "cut")


class _StagePlan:
    __slots__ = (
        "index",
        "utility",
        "options",
        "operands",
        "flags",
        "option_values",
        "files",
        "pattern",
        "error_message",
        "error_summary",
        "exit_status",
    )

    def __init__(self, index: int, utility: str):
        self.index = index
        self.utility = utility
        self.options: List[str] = []
        self.operands: List[str] = []
        self.flags: List[str] = []
        self.option_values: Dict[str, str] = {}
        self.files: List[Tuple[str, str]] = []
        self.pattern: Optional[str] = None
        self.error_message: Optional[str] = None
        self.error_summary: Optional[str] = None
        self.exit_status = 0


class CommandWorkspace:
    def __init__(self, config: dict):
        self.config = CommandWorkspaceState(**config)

    # ---------------------------------------------------------------- path plumbing
    def _resolve(self, raw: Optional[str], cwd: str, field: str = "path") -> str:
        if raw is None:
            raise WorkspaceError("invalid_path", "A path is required.", field)
        if not isinstance(raw, str):
            raise WorkspaceError("invalid_path", "The path must be a string.", field)
        text = raw
        if text == "":
            return cwd
        if "\x00" in text or "\\" in text:
            raise WorkspaceError("invalid_path", "A path cannot contain NUL or backslash characters.", field)
        if len(text) > MAX_PATH_CHARS:
            raise WorkspaceError(
                "invalid_path", f"The path is longer than {MAX_PATH_CHARS} characters.", field
            )
        if text.startswith("/"):
            parts: List[str] = []
        else:
            parts = [segment for segment in cwd.split("/") if segment]
        for segment in text.split("/"):
            if segment == "" or segment == ".":
                continue
            if segment == "..":
                if not parts:
                    raise WorkspaceError(
                        "path_outside_workspace", "The path resolves outside /workspace.", field
                    )
                parts.pop()
                continue
            parts.append(segment)
        resolved = "/" + "/".join(parts)
        if resolved != WORKSPACE_ROOT and not resolved.startswith(WORKSPACE_ROOT + "/"):
            raise WorkspaceError(
                "path_outside_workspace", "The path resolves outside /workspace.", field
            )
        return resolved

    def _resolve_optional(self, raw: Optional[str], cwd: str, field: str = "path") -> str:
        if raw is None:
            return cwd
        return self._resolve(raw, cwd, field)

    def _require_file(self, path: str, field: str = "path") -> VirtualFile:
        item = self.config.files.get(path)
        if item is None:
            if path in self.config.directories:
                raise WorkspaceError("not_a_file", "The path names a directory, not a file.", field)
            raise WorkspaceError("path_not_found", "No file exists at this path.", field)
        return item

    def _require_directory(self, path: str, field: str = "path") -> VirtualDirectory:
        item = self.config.directories.get(path)
        if item is None:
            if path in self.config.files:
                raise WorkspaceError("not_a_directory", "The path names a file, not a directory.", field)
            raise WorkspaceError("path_not_found", "No directory exists at this path.", field)
        return item

    def _create_directories(self, target: str, origin: str) -> List[str]:
        if target in self.config.directories:
            return []
        chain: List[str] = []
        cursor: Optional[str] = target
        while cursor is not None and cursor not in self.config.directories:
            chain.append(cursor)
            cursor = _parent(cursor)
        chain.reverse()
        for path in chain:
            if path in self.config.files:
                raise WorkspaceError(
                    "path_exists", f"A file blocks creation of the directory {path}.", "path"
                )
        now = self.config.current_time
        created: List[str] = []
        for path in chain:
            self.config.directories[path] = VirtualDirectory(
                path=path,
                name=_name(path),
                parent_path=_parent(path),
                child_file_count=0,
                child_directory_count=0,
                origin=origin,
                created_at=now,
                updated_at=now,
            )
            created.append(path)
        return created

    def _recount(self) -> None:
        now = self.config.current_time
        file_counts = {path: 0 for path in self.config.directories}
        directory_counts = {path: 0 for path in self.config.directories}
        for item in self.config.files.values():
            if item.parent_path in file_counts:
                file_counts[item.parent_path] += 1
        for item in self.config.directories.values():
            if item.parent_path in directory_counts:
                directory_counts[item.parent_path] += 1
        for path, directory in self.config.directories.items():
            files_here = file_counts[path]
            dirs_here = directory_counts[path]
            if directory.child_file_count != files_here or directory.child_directory_count != dirs_here:
                directory.child_file_count = files_here
                directory.child_directory_count = dirs_here
                directory.updated_at = now

    def _check_content(self, content: Any, field: str = "content") -> str:
        if not isinstance(content, str):
            raise WorkspaceError("invalid_content", "content must be a string.", field)
        if "\x00" in content:
            raise WorkspaceError("invalid_content", "content cannot contain NUL characters.", field)
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise WorkspaceError(
                "content_too_large", f"Content exceeds the {MAX_FILE_BYTES}-byte file limit.", field
            )
        if _line_count(content) > MAX_FILE_LINES:
            raise WorkspaceError(
                "content_too_large", f"Content exceeds the {MAX_FILE_LINES}-line file limit.", field
            )
        return content

    def _check_media_type(self, media_type: Any, field: str = "media_type") -> str:
        if not isinstance(media_type, str) or media_type not in MEDIA_TYPES:
            raise WorkspaceError(
                "invalid_media_type",
                "media_type must be one of text/plain, text/csv or application/json.",
                field,
            )
        return media_type

    @staticmethod
    def _as_bool(value: Any, field: str, default: bool = False) -> bool:
        if value is None:
            return default
        if not isinstance(value, bool):
            raise WorkspaceError("invalid_argument", f"{field} must be a boolean.", field)
        return value

    @staticmethod
    def _as_int(
        value: Any,
        field: str,
        code: str = "invalid_argument",
        minimum: Optional[int] = None,
        maximum: Optional[int] = None,
        default: Optional[int] = None,
    ) -> int:
        if value is None and default is not None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise WorkspaceError(code, f"{field} must be an integer.", field)
        if minimum is not None and value < minimum:
            raise WorkspaceError(code, f"{field} must be at least {minimum}.", field)
        if maximum is not None and value > maximum:
            raise WorkspaceError(code, f"{field} must be at most {maximum}.", field)
        return value

    @staticmethod
    def _as_str(value: Any, field: str, code: str = "invalid_argument") -> str:
        if not isinstance(value, str):
            raise WorkspaceError(code, f"{field} must be a string.", field)
        return value

    def _file_payload(self, item: VirtualFile) -> Dict[str, Any]:
        return {
            "path": item.path,
            "name": item.name,
            "parent_path": item.parent_path,
            "media_type": item.media_type,
            "size_bytes": item.size_bytes,
            "line_count": item.line_count,
            "sha256": item.sha256,
            "revision": item.revision,
            "origin": item.origin,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
        }

    def _live_child_counts(self, path: str) -> Tuple[int, int]:
        files_here = sum(1 for item in self.config.files.values() if item.parent_path == path)
        dirs_here = sum(1 for item in self.config.directories.values() if item.parent_path == path)
        return files_here, dirs_here

    # ================================================================ filesystem tools
    @tool
    def list_directory(self, path: Optional[str] = None) -> Dict[str, Any]:
        """List the console's current directory, or a named directory, with file evidence.

        Args:
            path: Absolute path, or a path relative to the current directory. Omit it (or
                send an empty string) to list the current directory; the result then also
                answers "where am I".

        Returns:
            pwd, the listed path, entry_count and name-sorted entries carrying kind, origin,
            timestamps and, for files, size_bytes, line_count, media_type, sha256, revision,
            or for directories their direct child counts.
        """
        try:
            cwd = self.config.console.cwd
            target = self._resolve_optional(path, cwd, "path")
            self._require_directory(target, "path")
            files_here = sorted(
                (item for item in self.config.files.values() if item.parent_path == target),
                key=lambda item: item.name,
            )
            dirs_here = sorted(
                (item for item in self.config.directories.values() if item.parent_path == target),
                key=lambda item: item.name,
            )
            entries: List[Dict[str, Any]] = []
            for item in files_here:
                entries.append(
                    {
                        "name": item.name,
                        "path": item.path,
                        "kind": "file",
                        "origin": item.origin,
                        "media_type": item.media_type,
                        "size_bytes": item.size_bytes,
                        "line_count": item.line_count,
                        "sha256": item.sha256,
                        "revision": item.revision,
                        "created_at": item.created_at,
                        "updated_at": item.updated_at,
                    }
                )
            for item in dirs_here:
                child_files, child_dirs = self._live_child_counts(item.path)
                entries.append(
                    {
                        "name": item.name,
                        "path": item.path,
                        "kind": "directory",
                        "origin": item.origin,
                        "child_file_count": child_files,
                        "child_directory_count": child_dirs,
                        "created_at": item.created_at,
                        "updated_at": item.updated_at,
                    }
                )
            entries.sort(key=lambda entry: entry["name"])
            return {
                "pwd": cwd,
                "path": target,
                "entry_count": len(entries),
                "entries": entries,
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def change_directory(self, path: str) -> Dict[str, Any]:
        """Set the console's current directory so later relative paths resolve from it.

        Args:
            path: Absolute directory path, or a path relative to the current directory.
                "." and ".." collapse; the result must stay at or below /workspace.

        Returns:
            previous_cwd, cwd and updated_at. A refusal such as path_outside_workspace,
            path_not_found or not_a_directory leaves cwd exactly as it was.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            console = self.config.console
            target = self._resolve(path, console.cwd, "path")
            self._require_directory(target, "path")
            previous = console.cwd
            console.cwd = target
            console.updated_at = self.config.current_time
            return {"previous_cwd": previous, "cwd": target, "updated_at": console.updated_at}
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def make_directory(self, path: str, parents: bool = True) -> Dict[str, Any]:
        """Create a directory, typically the case-specific directory for imported rows.

        Args:
            path: Directory path to create, absolute or relative to the current directory.
            parents: When true (default) missing ancestors are created like mkdir -p; when
                false the immediate parent must already exist.

        Returns:
            The directory record with created, created_paths, origin and timestamps. Creating
            an existing directory returns created=false; a refusal creates nothing.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            flag = self._as_bool(parents, "parents", True)
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            if target in self.config.directories:
                item = self.config.directories[target]
                return {
                    "path": item.path,
                    "name": item.name,
                    "parent_path": item.parent_path,
                    "origin": item.origin,
                    "created": False,
                    "created_paths": [],
                    "created_at": item.created_at,
                    "updated_at": item.updated_at,
                }
            if target in self.config.files:
                raise WorkspaceError("path_exists", "A file already exists at this path.", "path")
            parent = _parent(target)
            if not flag:
                if parent is not None and parent not in self.config.directories:
                    cursor_path: Optional[str] = parent
                    while cursor_path is not None:
                        if cursor_path in self.config.files:
                            raise WorkspaceError(
                                "path_exists",
                                f"A file blocks creation of the directory {cursor_path}.",
                                "path",
                            )
                        cursor_path = _parent(cursor_path)
                    raise WorkspaceError(
                        "path_not_found", "The parent directory does not exist.", "path"
                    )
                created = self._create_directories(target, "make_directory")
            else:
                created = self._create_directories(target, "make_directory")
            self._recount()
            item = self.config.directories[target]
            return {
                "path": item.path,
                "name": item.name,
                "parent_path": item.parent_path,
                "origin": item.origin,
                "created": True,
                "created_paths": created,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def read_file(
        self,
        path: str,
        start_line: int = 1,
        max_lines: int = 2000,
    ) -> Dict[str, Any]:
        """Read a text file by 1-based line range and return the whole-file digest.

        Args:
            path: File path, absolute or relative to the current directory.
            start_line: 1-based first line to return; defaults to 1.
            max_lines: Maximum lines to return, capped at 20000; defaults to 2000.

        Returns:
            The exact selected text with start_line, end_line, lines_returned, truncated, and
            the whole-file sha256, size_bytes, line_count, media_type and revision used for
            guarded edits and run evidence.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            start = self._as_int(start_line, "start_line", "invalid_line_range", minimum=1, default=1)
            count = self._as_int(max_lines, "max_lines", "invalid_line_range", minimum=1, default=2000)
            if count > MAX_FILE_LINES:
                count = MAX_FILE_LINES
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            item = self._require_file(target, "path")
            selected = _slice_lines(item.content, start - 1, count)
            returned = _line_count(selected)
            if returned > count:
                returned = count
            end_line = start - 1 + returned
            return {
                "path": item.path,
                "content": selected,
                "start_line": start,
                "end_line": end_line,
                "lines_returned": returned,
                "line_count": item.line_count,
                "size_bytes": item.size_bytes,
                "sha256": item.sha256,
                "media_type": item.media_type,
                "revision": item.revision,
                "truncated": end_line < item.line_count,
                "updated_at": item.updated_at,
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def write_file(
        self,
        path: str,
        content: str,
        media_type: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Create a text file, or explicitly replace one, and return its stored digest.

        Args:
            path: File path, absolute or relative to the current directory; missing parent
                directories are created.
            content: Exact UTF-8 text to store. LF is data, NUL is refused, and the limits are
                256 KiB and 20000 lines.
            media_type: One of text/plain, text/csv or application/json. Omit it to store
                text/plain when creating and to keep the existing type when overwriting.
            overwrite: When false (default) an existing file is refused; when true the content
                is replaced and the revision increments.

        Returns:
            The stored file record: path, size_bytes, line_count, sha256, revision, origin and
            timestamps for readback and later execute_command or export_file evidence.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            flag = self._as_bool(overwrite, "overwrite", False)
            body = self._check_content(content, "content")
            now = self.config.current_time
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            if target == WORKSPACE_ROOT or target in self.config.directories:
                raise WorkspaceError("not_a_file", "The path names a directory, not a file.", "path")
            existing = self.config.files.get(target)
            if existing is not None and not flag:
                raise WorkspaceError(
                    "path_exists",
                    "A file already exists at this path; pass overwrite=true to replace it.",
                    "path",
                )
            if existing is not None:
                effective_media = existing.media_type if media_type is None else self._check_media_type(media_type)
            else:
                parent = _parent(target)
                if parent is None:
                    raise WorkspaceError("invalid_path", "A file needs a parent directory.", "path")
                if parent not in self.config.directories and parent in self.config.files:
                    raise WorkspaceError(
                        "path_exists", f"A file blocks creation of the directory {parent}.", "path"
                    )
                effective_media = (
                    "text/plain" if media_type is None else self._check_media_type(media_type)
                )
                created_parents = self._create_directories(parent, "write_file")
                if created_parents:
                    self._recount()
            size_bytes = len(body.encode("utf-8"))
            line_count = _line_count(body)
            digest = _sha256(body)
            if existing is not None:
                existing.content = body
                existing.size_bytes = size_bytes
                existing.line_count = line_count
                existing.sha256 = digest
                existing.media_type = effective_media
                existing.revision = existing.revision + 1
                existing.origin = "write"
                existing.updated_at = now
                stored = existing
            else:
                stored = VirtualFile(
                    path=target,
                    name=_name(target),
                    parent_path=_parent(target) or WORKSPACE_ROOT,
                    content=body,
                    media_type=effective_media,
                    size_bytes=size_bytes,
                    line_count=line_count,
                    sha256=digest,
                    revision=1,
                    origin="write",
                    created_at=now,
                    updated_at=now,
                )
                self.config.files[target] = stored
                self._recount()
            return self._file_payload(stored)
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def edit_file(
        self,
        path: str,
        old_text: str,
        new_text: str,
        expected_sha256: Optional[str] = None,
        replace_all: bool = False,
    ) -> Dict[str, Any]:
        """Replace one exact literal string in a file, guarded by uniqueness and a digest.

        Args:
            path: File path, absolute or relative to the current directory.
            old_text: Exact literal text to find; it must be non-empty and must occur exactly
                once unless replace_all is true.
            new_text: Exact literal replacement; an empty string deletes the match.
            expected_sha256: Optional 64-character digest from read_file; when supplied and it
                does not equal the current whole-file digest the call refuses.
            replace_all: When true every occurrence is replaced instead of requiring uniqueness.

        Returns:
            occurrences_replaced plus the resulting sha256, size_bytes, line_count, revision
            and origin. An ambiguous match, a stale digest or a limit breach writes nothing.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            flag = self._as_bool(replace_all, "replace_all", False)
            if not isinstance(old_text, str) or old_text == "":
                raise WorkspaceError(
                    "invalid_old_text", "old_text must be a non-empty string.", "old_text"
                )
            if not isinstance(new_text, str):
                raise WorkspaceError("invalid_old_text", "new_text must be a string.", "new_text")
            digest_guard: Optional[str] = None
            if expected_sha256 is not None:
                if not isinstance(expected_sha256, str) or not re.fullmatch(
                    r"[0-9a-fA-F]{64}", expected_sha256
                ):
                    raise WorkspaceError(
                        "invalid_digest",
                        "expected_sha256 must be a 64-character hexadecimal SHA-256 digest.",
                        "expected_sha256",
                    )
                digest_guard = expected_sha256.lower()
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            item = self._require_file(target, "path")
            if digest_guard is not None and digest_guard != item.sha256:
                raise WorkspaceError(
                    "digest_mismatch",
                    "expected_sha256 does not match the current file digest; re-read the file first.",
                    "expected_sha256",
                )
            occurrences = item.content.count(old_text)
            if occurrences == 0:
                raise WorkspaceError(
                    "old_text_not_found", "old_text does not occur in the file.", "old_text"
                )
            if occurrences > 1 and not flag:
                raise WorkspaceError(
                    "old_text_not_unique",
                    f"old_text occurs {occurrences} times; widen it or pass replace_all=true.",
                    "old_text",
                )
            if flag:
                updated = item.content.replace(old_text, new_text)
                replaced = occurrences
            else:
                updated = item.content.replace(old_text, new_text, 1)
                replaced = 1
            body = self._check_content(updated, "new_text")
            now = self.config.current_time
            item.content = body
            item.size_bytes = len(body.encode("utf-8"))
            item.line_count = _line_count(body)
            item.sha256 = _sha256(body)
            item.revision = item.revision + 1
            item.origin = "edit"
            item.updated_at = now
            payload = self._file_payload(item)
            payload["occurrences_replaced"] = replaced
            return payload
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def copy_file(
        self,
        source_path: str,
        destination_path: str,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Copy one text file to a new path, preserving its exact bytes and digest.

        Args:
            source_path: Existing file to copy, absolute or relative to the current directory.
            destination_path: Full new file path, not a directory-into form; the destination
                parent must already exist.
            overwrite: When true an existing destination file is replaced and its revision
                increments; when false (default) an existing destination is refused.

        Returns:
            The destination file record with identical sha256, size_bytes and content, origin
            copy, revision 1 for a new destination, and the destination created_at.
        """
        try:
            if not isinstance(source_path, str):
                raise WorkspaceError("invalid_path", "source_path must be a string.", "source_path")
            if not isinstance(destination_path, str):
                raise WorkspaceError(
                    "invalid_path", "destination_path must be a string.", "destination_path"
                )
            flag = self._as_bool(overwrite, "overwrite", False)
            cwd = self.config.console.cwd
            source = self._resolve(source_path, cwd, "source_path")
            destination = self._resolve(destination_path, cwd, "destination_path")
            if source in self.config.directories and source not in self.config.files:
                raise WorkspaceError(
                    "unsupported_operation", "copy_file accepts files only.", "source_path"
                )
            item = self._require_file(source, "source_path")
            if source == destination:
                raise WorkspaceError(
                    "invalid_copy", "Source and destination are the same path.", "destination_path"
                )
            parent = _parent(destination)
            if parent is None or parent not in self.config.directories:
                raise WorkspaceError(
                    "path_not_found",
                    "The destination parent directory does not exist.",
                    "destination_path",
                )
            if destination == WORKSPACE_ROOT or destination in self.config.directories:
                raise WorkspaceError(
                    "path_exists", "The destination names a directory.", "destination_path"
                )
            now = self.config.current_time
            existing = self.config.files.get(destination)
            if existing is not None and not flag:
                raise WorkspaceError(
                    "path_exists",
                    "A file already exists at the destination; pass overwrite=true to replace it.",
                    "destination_path",
                )
            if existing is not None:
                existing.content = item.content
                existing.media_type = item.media_type
                existing.size_bytes = item.size_bytes
                existing.line_count = item.line_count
                existing.sha256 = item.sha256
                existing.revision = existing.revision + 1
                existing.origin = "copy"
                existing.updated_at = now
                stored = existing
            else:
                stored = VirtualFile(
                    path=destination,
                    name=_name(destination),
                    parent_path=parent,
                    content=item.content,
                    media_type=item.media_type,
                    size_bytes=item.size_bytes,
                    line_count=item.line_count,
                    sha256=item.sha256,
                    revision=1,
                    origin="copy",
                    created_at=now,
                    updated_at=now,
                )
                self.config.files[destination] = stored
                self._recount()
            payload = self._file_payload(stored)
            payload["source_path"] = item.path
            return payload
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def move_file(self, source_path: str, destination_path: str) -> Dict[str, Any]:
        """Move a file or directory to a full new path, keeping bytes, digests and cwd valid.

        Args:
            source_path: Existing file or directory to move, absolute or relative to the
                current directory.
            destination_path: Full new path; the destination parent must already exist and the
                destination itself must not exist.

        Returns:
            source_path, the new path, kind, moved_file_count, moved_directory_count, the
            resulting cwd and cwd_changed, and for a file its sha256, revision and origin.
        """
        try:
            if not isinstance(source_path, str):
                raise WorkspaceError("invalid_path", "source_path must be a string.", "source_path")
            if not isinstance(destination_path, str):
                raise WorkspaceError(
                    "invalid_path", "destination_path must be a string.", "destination_path"
                )
            cwd = self.config.console.cwd
            source = self._resolve(source_path, cwd, "source_path")
            destination = self._resolve(destination_path, cwd, "destination_path")
            if source == WORKSPACE_ROOT:
                raise WorkspaceError("path_protected", "The workspace root cannot be moved.", "source_path")
            if source == destination:
                raise WorkspaceError(
                    "invalid_move", "Source and destination are the same path.", "destination_path"
                )
            is_file = source in self.config.files
            is_directory = source in self.config.directories
            if not is_file and not is_directory:
                raise WorkspaceError("path_not_found", "No file or directory exists at this path.", "source_path")
            if is_directory and destination.startswith(source + "/"):
                raise WorkspaceError(
                    "invalid_move",
                    "A directory cannot move into its own descendant.",
                    "destination_path",
                )
            parent = _parent(destination)
            if parent is None or parent not in self.config.directories:
                raise WorkspaceError(
                    "path_not_found",
                    "The destination parent directory does not exist.",
                    "destination_path",
                )
            if destination in self.config.files or destination in self.config.directories:
                raise WorkspaceError("path_exists", "The destination already exists.", "destination_path")
            now = self.config.current_time
            moved_files = 0
            moved_dirs = 0
            new_files: Dict[str, VirtualFile] = {}
            for path, item in self.config.files.items():
                if path == source or path.startswith(source + "/"):
                    new_path = destination + path[len(source):]
                    item.path = new_path
                    item.name = _name(new_path)
                    item.parent_path = _parent(new_path) or WORKSPACE_ROOT
                    item.origin = "move"
                    item.updated_at = now
                    new_files[new_path] = item
                    moved_files += 1
                else:
                    new_files[path] = item
            new_dirs: Dict[str, VirtualDirectory] = {}
            for path, item in self.config.directories.items():
                if path == source or path.startswith(source + "/"):
                    new_path = destination + path[len(source):]
                    item.path = new_path
                    item.name = _name(new_path)
                    item.parent_path = _parent(new_path)
                    item.origin = "move"
                    item.updated_at = now
                    new_dirs[new_path] = item
                    moved_dirs += 1
                else:
                    new_dirs[path] = item
            console = self.config.console
            cwd_changed = False
            if console.cwd == source or console.cwd.startswith(source + "/"):
                console.cwd = destination + console.cwd[len(source):]
                console.updated_at = now
                cwd_changed = True
            self.config.files = new_files
            self.config.directories = new_dirs
            self._recount()
            payload: Dict[str, Any] = {
                "source_path": source,
                "path": destination,
                "kind": "file" if is_file else "directory",
                "moved_file_count": moved_files,
                "moved_directory_count": moved_dirs,
                "cwd": console.cwd,
                "cwd_changed": cwd_changed,
                "updated_at": now,
            }
            if is_file:
                moved = self.config.files[destination]
                payload["sha256"] = moved.sha256
                payload["revision"] = moved.revision
                payload["origin"] = moved.origin
            else:
                payload["origin"] = "move"
            return payload
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def remove_path(self, path: str, recursive: bool = False) -> Dict[str, Any]:
        """Remove a file or a directory subtree without ever deleting the console's cwd.

        Args:
            path: File or directory to remove, absolute or relative to the current directory.
            recursive: When true a non-empty directory and its whole subtree are removed; when
                false (default) a non-empty directory is refused.

        Returns:
            path, kind, removed, removed_file_count, removed_directory_count and the unchanged
            cwd. /workspace and cwd or any ancestor of cwd are always refused.
        """
        try:
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            flag = self._as_bool(recursive, "recursive", False)
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            if target == WORKSPACE_ROOT:
                raise WorkspaceError("path_protected", "The workspace root cannot be removed.", "path")
            if cwd == target or cwd.startswith(target + "/"):
                raise WorkspaceError(
                    "cwd_protected",
                    "The current directory or an ancestor of it cannot be removed.",
                    "path",
                )
            if target in self.config.files:
                del self.config.files[target]
                self._recount()
                return {
                    "path": target,
                    "kind": "file",
                    "removed": True,
                    "removed_file_count": 1,
                    "removed_directory_count": 0,
                    "cwd": cwd,
                }
            if target in self.config.directories:
                descendant_files = [
                    key
                    for key in self.config.files
                    if key == target or key.startswith(target + "/")
                ]
                descendant_dirs = [
                    key
                    for key in self.config.directories
                    if key == target or key.startswith(target + "/")
                ]
                if not flag and (len(descendant_files) > 0 or len(descendant_dirs) > 1):
                    raise WorkspaceError(
                        "directory_not_empty",
                        "The directory is not empty; pass recursive=true to remove the subtree.",
                        "path",
                    )
                for key in descendant_files:
                    del self.config.files[key]
                for key in descendant_dirs:
                    del self.config.directories[key]
                self._recount()
                return {
                    "path": target,
                    "kind": "directory",
                    "removed": True,
                    "removed_file_count": len(descendant_files),
                    "removed_directory_count": len(descendant_dirs),
                    "cwd": cwd,
                }
            raise WorkspaceError("path_not_found", "No file or directory exists at this path.", "path")
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def find_files(
        self,
        pattern: str,
        path: Optional[str] = None,
        kind: Literal["file", "directory", "any"] = "any",
        max_results: int = 200,
    ) -> Dict[str, Any]:
        """Discover files and directories by a path glob relative to the search root.

        Args:
            pattern: Relative glob such as "**/*.csv". "*" and "?" do not cross "/", "**" does,
                and "[abc]" classes are supported; absolute patterns and ".." are refused.
            path: Directory to search, absolute or relative to the current directory; omit it
                to search the current directory.
            kind: One of file, directory or any; defaults to any.
            max_results: Maximum returned hits, 1 to 200; defaults to 200.

        Returns:
            root, pattern, path-sorted hits (each with kind and, for files, size_bytes,
            line_count and sha256), match_count, returned_count and truncated.
        """
        try:
            if not isinstance(pattern, str) or pattern == "":
                raise WorkspaceError("invalid_pattern", "pattern must be a non-empty string.", "pattern")
            if pattern.startswith("/") or any(segment == ".." for segment in pattern.split("/")):
                raise WorkspaceError(
                    "invalid_pattern", "pattern must be relative and cannot contain '..'.", "pattern"
                )
            if kind not in ("file", "directory", "any"):
                raise WorkspaceError(
                    "invalid_kind", "kind must be file, directory or any.", "kind"
                )
            limit = self._as_int(
                max_results, "max_results", "invalid_limit", minimum=1, maximum=MAX_SEARCH_HITS, default=200
            )
            cwd = self.config.console.cwd
            root = self._resolve_optional(path, cwd, "path")
            self._require_directory(root, "path")
            try:
                regex = _glob_to_regex(pattern)
            except ValueError:
                raise WorkspaceError("invalid_pattern", "The glob pattern is not valid.", "pattern")
            prefix = root + "/"
            hits: List[Dict[str, Any]] = []
            for candidate_path, item in self.config.files.items():
                if not candidate_path.startswith(prefix):
                    continue
                relative = candidate_path[len(prefix):]
                if not regex.match(relative):
                    continue
                if kind == "directory":
                    continue
                hits.append(
                    {
                        "path": candidate_path,
                        "kind": "file",
                        "size_bytes": item.size_bytes,
                        "line_count": item.line_count,
                        "sha256": item.sha256,
                        "media_type": item.media_type,
                        "revision": item.revision,
                        "origin": item.origin,
                        "updated_at": item.updated_at,
                    }
                )
            for candidate_path, item in self.config.directories.items():
                if candidate_path == root or not candidate_path.startswith(prefix):
                    continue
                relative = candidate_path[len(prefix):]
                if not regex.match(relative):
                    continue
                if kind == "file":
                    continue
                child_files, child_dirs = self._live_child_counts(candidate_path)
                hits.append(
                    {
                        "path": candidate_path,
                        "kind": "directory",
                        "child_file_count": child_files,
                        "child_directory_count": child_dirs,
                        "origin": item.origin,
                        "updated_at": item.updated_at,
                    }
                )
            hits.sort(key=lambda entry: entry["path"])
            total = len(hits)
            returned = hits[:limit]
            return {
                "root": root,
                "pattern": pattern,
                "hits": returned,
                "match_count": total,
                "returned_count": len(returned),
                "truncated": total > len(returned),
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def grep_files(
        self,
        pattern: str,
        path: Optional[str] = None,
        ignore_case: bool = False,
        invert: bool = False,
        include: Optional[str] = None,
        max_results: int = 200,
    ) -> Dict[str, Any]:
        """Search current file contents for a literal substring and return matching lines.

        Args:
            pattern: Literal substring matched against each logical line; an empty string
                matches every line.
            path: Directory to search recursively, or a single file; omit it to search the
                current directory.
            ignore_case: Match case-insensitively when true; defaults to false.
            invert: Select non-matching lines when true; defaults to false.
            include: Optional basename glob such as "*.csv" restricting which files are read.
            max_results: Maximum returned matches, 1 to 200; defaults to 200.

        Returns:
            root, pattern, path-then-line sorted matches with line_number, line_text and
            file_sha256, plus match_count, returned_count, files_searched and truncated. No
            match is a successful call with match_count 0.
        """
        try:
            if not isinstance(pattern, str):
                raise WorkspaceError("invalid_pattern", "pattern must be a string.", "pattern")
            case_flag = self._as_bool(ignore_case, "ignore_case", False)
            invert_flag = self._as_bool(invert, "invert", False)
            limit = self._as_int(
                max_results, "max_results", "invalid_limit", minimum=1, maximum=MAX_SEARCH_HITS, default=200
            )
            include_regex = None
            if include is not None:
                if not isinstance(include, str) or include == "":
                    raise WorkspaceError(
                        "invalid_pattern", "include must be a non-empty basename glob.", "include"
                    )
                try:
                    include_regex = _glob_to_regex(include, allow_slash=False)
                except ValueError:
                    raise WorkspaceError(
                        "invalid_pattern", "include must be a basename glob without '/'.", "include"
                    )
            cwd = self.config.console.cwd
            root = self._resolve_optional(path, cwd, "path")
            targets: List[VirtualFile] = []
            if root in self.config.files:
                targets.append(self.config.files[root])
            elif root in self.config.directories:
                prefix = root + "/"
                for candidate, item in self.config.files.items():
                    if candidate.startswith(prefix):
                        targets.append(item)
            else:
                raise WorkspaceError("path_not_found", "The search path does not exist.", "path")
            needle = pattern.lower() if case_flag else pattern
            files_searched = 0
            matches: List[Dict[str, Any]] = []
            for item in targets:
                if include_regex is not None and not include_regex.match(item.name):
                    continue
                files_searched += 1
                for index, line in enumerate(_split_lines(item.content), start=1):
                    haystack = line.lower() if case_flag else line
                    matched = needle in haystack
                    if invert_flag:
                        matched = not matched
                    if matched:
                        matches.append(
                            {
                                "path": item.path,
                                "line_number": index,
                                "line_text": line,
                                "file_sha256": item.sha256,
                            }
                        )
            matches.sort(key=lambda entry: (entry["path"], entry["line_number"]))
            total = len(matches)
            returned = matches[:limit]
            return {
                "root": root,
                "pattern": pattern,
                "matches": returned,
                "match_count": total,
                "returned_count": len(returned),
                "files_searched": files_searched,
                "truncated": total > len(returned),
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def diff_files(
        self,
        left_path: str,
        right_path: str,
        context_lines: int = 3,
    ) -> Dict[str, Any]:
        """Compare two current files and return a deterministic unified-style diff.

        Args:
            left_path: First file to compare, absolute or relative to the current directory.
            right_path: Second file to compare, absolute or relative to the current directory.
            context_lines: Unchanged context lines around each hunk, 0 to 20; defaults to 3.

        Returns:
            left_path, right_path, status identical or different, exit_status 0 or 1,
            added_count, removed_count, both whole-file sha256 values and the diff text with
            --- and +++ headers and no timestamps.
        """
        try:
            if not isinstance(left_path, str):
                raise WorkspaceError("invalid_path", "left_path must be a string.", "left_path")
            if not isinstance(right_path, str):
                raise WorkspaceError("invalid_path", "right_path must be a string.", "right_path")
            context = self._as_int(
                context_lines, "context_lines", "invalid_line_range", minimum=0, maximum=20, default=3
            )
            cwd = self.config.console.cwd
            left = self._require_file(self._resolve(left_path, cwd, "left_path"), "left_path")
            right = self._require_file(self._resolve(right_path, cwd, "right_path"), "right_path")
            left_lines = _split_lines(left.content)
            right_lines = _split_lines(right.content)
            raw = list(
                difflib.unified_diff(
                    left_lines,
                    right_lines,
                    fromfile=left.path,
                    tofile=right.path,
                    n=context,
                    lineterm="",
                )
            )
            diff_text = "\n".join(raw) + "\n" if raw else ""
            body = [line for line in raw[2:] if not line.startswith("@@")]
            added = sum(1 for line in body if line.startswith("+"))
            removed = sum(1 for line in body if line.startswith("-"))
            identical = left.sha256 == right.sha256 and left.content == right.content
            return {
                "left_path": left.path,
                "right_path": right.path,
                "status": "identical" if identical else "different",
                "exit_status": 0 if identical else 1,
                "left_sha256": left.sha256,
                "right_sha256": right.sha256,
                "added_count": 0 if identical else added,
                "removed_count": 0 if identical else removed,
                "diff": "" if identical else diff_text,
            }
        except WorkspaceError as exc:
            return exc.envelope()

    # ================================================================ interpreter
    @staticmethod
    def _tokenize(command_line: str) -> List[List[str]]:
        stages: List[List[str]] = []
        current_stage: List[str] = []
        current: List[str] = []
        started = False
        in_quote = False
        index = 0
        length = len(command_line)
        while index < length:
            char = command_line[index]
            if in_quote:
                if char == "\\" and index + 1 < length and command_line[index + 1] in ('"', "\\"):
                    current.append(command_line[index + 1])
                    started = True
                    index += 2
                    continue
                if char == '"':
                    in_quote = False
                    started = True
                    index += 1
                    continue
                current.append(char)
                started = True
                index += 1
                continue
            if char == '"':
                in_quote = True
                started = True
                index += 1
                continue
            if char in " \t":
                if started:
                    current_stage.append("".join(current))
                    current = []
                    started = False
                index += 1
                continue
            if char == "|":
                if started:
                    current_stage.append("".join(current))
                    current = []
                    started = False
                stages.append(current_stage)
                current_stage = []
                index += 1
                continue
            current.append(char)
            started = True
            index += 1
        if in_quote:
            raise _SyntaxError("unterminated double quote")
        if started:
            current_stage.append("".join(current))
        stages.append(current_stage)
        return stages

    def _parse_stage(self, tokens: List[str], index: int) -> _StagePlan:
        plan = _StagePlan(index, tokens[0])
        utility = tokens[0]
        spec = OPTION_SPEC.get(utility)
        if spec is None:
            plan.error_message = f"unsupported command {utility!r}; see get_command_reference"
            plan.error_summary = "unknown_command"
            plan.exit_status = 127
            plan.operands = tokens[1:]
            return plan
        operands: List[str] = []
        cursor = 1
        while cursor < len(tokens):
            token = tokens[cursor]
            if len(token) > 1 and token.startswith("-"):
                if token not in spec:
                    if plan.error_summary is None:
                        plan.error_message = (
                            f"{utility}: unsupported option {token!r}; see get_command_reference"
                        )
                        plan.error_summary = "bad_option"
                        plan.exit_status = 2
                    cursor += 1
                    continue
                value_count = spec[token]
                if value_count == 0:
                    plan.flags.append(token)
                    plan.options.append(token)
                    cursor += 1
                    continue
                if cursor + value_count >= len(tokens):
                    if plan.error_summary is None:
                        plan.error_message = f"{utility}: option {token} requires a value"
                        plan.error_summary = "bad_option"
                        plan.exit_status = 2
                    cursor += 1
                    continue
                values = tokens[cursor + 1: cursor + 1 + value_count]
                plan.option_values[token] = values[0]
                plan.options.append(token)
                plan.options.extend(values)
                cursor += 1 + value_count
                continue
            operands.append(token)
            cursor += 1
        plan.operands = operands
        if plan.error_summary is not None:
            return plan
        if utility == "grep":
            if not operands:
                plan.error_message = "grep: a PATTERN operand is required"
                plan.error_summary = "bad_option"
                plan.exit_status = 2
                return plan
            plan.pattern = operands[0]
            file_operands = operands[1:]
        else:
            file_operands = operands
        if utility in SINGLE_FILE_UTILITIES and len(file_operands) > 1:
            plan.error_message = f"{utility}: accepts at most one file operand"
            plan.error_summary = "bad_option"
            plan.exit_status = 2
            return plan
        if utility == "cut":
            has_fields = "-f" in plan.option_values
            has_chars = "-c" in plan.option_values
            if has_fields == has_chars:
                plan.error_message = "cut: exactly one of -f or -c is required"
                plan.error_summary = "bad_option"
                plan.exit_status = 2
                return plan
        return plan

    def _attach_files(self, plan: _StagePlan, cwd: str) -> None:
        file_operands = plan.operands[1:] if plan.utility == "grep" else plan.operands
        for given in file_operands:
            resolved = self._resolve(given, cwd, "command_line")
            plan.files.append((given, resolved))

    @staticmethod
    def _single_source(
        environment: "CommandWorkspace", plan: _StagePlan, stdin_text: str, read_paths: List[str]
    ) -> Tuple[Optional[str], Optional[str], Optional[Tuple[str, str]]]:
        if plan.files:
            given, resolved = plan.files[0]
            item = environment.config.files.get(resolved)
            if item is None:
                return None, None, (f"{plan.utility}: {given}: no such file", "missing_file")
            read_paths.append(resolved)
            return item.content, item.media_type, None
        return stdin_text, None, None

    def _stage_cat(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        if not plan.files:
            return stdin_text, None, 0, None
        chunks: List[str] = []
        for given, resolved in plan.files:
            item = self.config.files.get(resolved)
            if item is None:
                return "", f"cat: {given}: no such file", 2, "missing_file"
            read_paths.append(resolved)
            chunks.append(item.content)
        return "".join(chunks), None, 0, None

    def _stage_grep(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        case_flag = "-i" in plan.flags
        invert_flag = "-v" in plan.flags
        count_flag = "-c" in plan.flags
        number_flag = "-n" in plan.flags
        sources: List[Tuple[Optional[str], str]] = []
        for given, resolved in plan.files:
            item = self.config.files.get(resolved)
            if item is None:
                return "", f"grep: {given}: no such file", 2, "missing_file"
            read_paths.append(resolved)
            sources.append((given, item.content))
        if not plan.files:
            sources.append((None, stdin_text))
        multiple = len(plan.files) > 1
        needle = (plan.pattern or "").lower() if case_flag else (plan.pattern or "")
        out: List[str] = []
        selected_total = 0
        for display, text in sources:
            selected: List[Tuple[int, str]] = []
            for index, line in enumerate(_split_lines(text), start=1):
                haystack = line.lower() if case_flag else line
                matched = needle in haystack
                if invert_flag:
                    matched = not matched
                if matched:
                    selected.append((index, line))
            selected_total += len(selected)
            if count_flag:
                prefix = f"{display}:" if multiple and display else ""
                out.append(f"{prefix}{len(selected)}")
            else:
                for index, line in selected:
                    prefix = ""
                    if multiple and display:
                        prefix += f"{display}:"
                    if number_flag:
                        prefix += f"{index}:"
                    out.append(prefix + line)
        if selected_total == 0:
            return _join_lines(out), None, 1, "no_selected_lines"
        return _join_lines(out), None, 0, None

    def _stage_wc(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        order = [flag for flag in ("-l", "-w", "-c") if flag in plan.flags] or ["-l", "-w", "-c"]
        sources: List[Tuple[Optional[str], str]] = []
        for given, resolved in plan.files:
            item = self.config.files.get(resolved)
            if item is None:
                return "", f"wc: {given}: no such file", 2, "missing_file"
            read_paths.append(resolved)
            sources.append((given, item.content))
        if not plan.files:
            sources.append((None, stdin_text))
        rows: List[List[int]] = []
        out: List[str] = []
        for display, text in sources:
            values: List[int] = []
            for flag in order:
                if flag == "-l":
                    values.append(_line_count(text))
                elif flag == "-w":
                    values.append(len(text.split()))
                else:
                    values.append(len(text.encode("utf-8")))
            rows.append(values)
            parts = [str(value) for value in values]
            if display is not None:
                parts.append(display)
            out.append(" ".join(parts))
        if len(rows) > 1:
            totals = [sum(row[index] for row in rows) for index in range(len(order))]
            out.append(" ".join([str(value) for value in totals] + ["total"]))
        return _join_lines(out), None, 0, None

    def _stage_head(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        return self._head_or_tail(plan, stdin_text, read_paths, tail=False)

    def _stage_tail(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        return self._head_or_tail(plan, stdin_text, read_paths, tail=True)

    def _head_or_tail(
        self, plan: _StagePlan, stdin_text: str, read_paths: List[str], tail: bool
    ) -> Tuple[str, Optional[str], int, Optional[str]]:
        raw_value = plan.option_values.get("-n", "10")
        from_start = False
        digits = raw_value
        if tail and raw_value.startswith("+"):
            from_start = True
            digits = raw_value[1:]
        try:
            count = int(digits)
            if count < 0 or str(count) != digits:
                raise ValueError
        except ValueError:
            return "", f"{plan.utility}: invalid line count {raw_value!r}", 2, "bad_option"
        text, _media, error = self._single_source(self, plan, stdin_text, read_paths)
        if error is not None:
            return "", f"{plan.utility}: {error[0]}", 2, error[1]
        assert text is not None
        total = len(_line_spans(text))
        if tail and from_start:
            start_index = count - 1
            selected = max(total - start_index, 0)
            if selected < 0:
                selected = 0
            output = _slice_lines(text, start_index, selected)
        elif tail:
            start_index = max(total - count, 0)
            output = _slice_lines(text, start_index, total - start_index)
        else:
            output = _slice_lines(text, 0, count)
        return output, None, 0, None

    def _stage_sort(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        text, _media, error = self._single_source(self, plan, stdin_text, read_paths)
        if error is not None:
            return "", f"sort: {error[0]}", 2, error[1]
        assert text is not None
        numeric = "-n" in plan.flags
        reverse = "-r" in plan.flags
        unique = "-u" in plan.flags
        separator = plan.option_values.get("-t")
        if separator is not None and len(separator) != 1:
            return "", "sort: -t requires a single-character separator", 2, "bad_option"
        key_spec = plan.option_values.get("-k")
        start_field = 1
        end_field = 1
        if key_spec is not None:
            match = re.fullmatch(r"(\d+)(?:,(\d+))?", key_spec)
            if not match:
                return "", f"sort: invalid key specification {key_spec!r}", 2, "bad_option"
            start_field = int(match.group(1))
            end_field = int(match.group(2)) if match.group(2) is not None else start_field
            if start_field < 1 or end_field < start_field:
                return "", f"sort: invalid key specification {key_spec!r}", 2, "bad_option"
        lines = _split_lines(text)

        def key_string(line: str) -> str:
            if key_spec is None:
                return line
            fields = line.split(separator) if separator is not None else line.split()
            return " ".join(fields[start_field - 1: end_field])

        if numeric:
            def sort_key(line: str) -> Any:
                raw = key_string(line).strip()
                token = raw.split()[0] if raw else ""
                try:
                    return Decimal(token)
                except (InvalidOperation, ValueError):
                    return Decimal(0)
        else:
            def sort_key(line: str) -> Any:
                return key_string(line)

        ordered = sorted(lines, key=sort_key, reverse=reverse)
        if unique:
            deduped: List[str] = []
            for line in ordered:
                if deduped and sort_key(deduped[-1]) == sort_key(line):
                    continue
                deduped.append(line)
            ordered = deduped
        return _join_lines(ordered), None, 0, None

    def _stage_uniq(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        text, _media, error = self._single_source(self, plan, stdin_text, read_paths)
        if error is not None:
            return "", f"uniq: {error[0]}", 2, error[1]
        assert text is not None
        count_flag = "-c" in plan.flags
        only_duplicates = "-d" in plan.flags
        only_unique = "-u" in plan.flags
        runs: List[List[Any]] = []
        for line in _split_lines(text):
            if runs and runs[-1][0] == line:
                runs[-1][1] = int(runs[-1][1]) + 1
            else:
                runs.append([line, 1])
        out: List[str] = []
        for line, count in runs:
            if only_duplicates and count < 2:
                continue
            if only_unique and count != 1:
                continue
            out.append(f"{count} {line}" if count_flag else str(line))
        return _join_lines(out), None, 0, None

    def _stage_cut(self, plan: _StagePlan, stdin_text: str, read_paths: List[str]) -> Tuple[str, Optional[str], int, Optional[str]]:
        separator = plan.option_values.get("-d", "\t")
        if len(separator) != 1:
            return "", "cut: -d requires a single-character delimiter", 2, "bad_option"
        field_spec = plan.option_values.get("-f")
        char_spec = plan.option_values.get("-c")
        if (field_spec is None) == (char_spec is None):
            return "", "cut: exactly one of -f or -c is required", 2, "bad_option"
        try:
            ranges = _parse_ranges(field_spec if field_spec is not None else (char_spec or ""))
        except ValueError:
            return "", f"cut: invalid column list {field_spec or char_spec!r}", 2, "bad_option"
        suppress = "-s" in plan.flags
        sources: List[Tuple[Optional[str], str, Optional[str]]] = []
        for given, resolved in plan.files:
            item = self.config.files.get(resolved)
            if item is None:
                return "", f"cut: {given}: no such file", 2, "missing_file"
            read_paths.append(resolved)
            sources.append((given, item.content, item.media_type))
        if not plan.files:
            sources.append((None, stdin_text, None))
        out: List[str] = []
        for display, text, media in sources:
            lines = _split_lines(text)
            if field_spec is not None and media == "text/csv" and lines:
                column_count = len(lines[0].split(separator))
                for start, end in ranges:
                    requested = end if end is not None else start
                    if requested > column_count or start > column_count:
                        offending = requested if requested > column_count else start
                        return (
                            "",
                            f"cut: {display}: field {offending} requested but the file has "
                            f"{column_count} columns",
                            2,
                            "column_out_of_range",
                        )
            for line in lines:
                if field_spec is not None:
                    if separator in line:
                        parts = line.split(separator)
                        picked: List[str] = []
                        for start, end in ranges:
                            stop = end if end is not None else len(parts)
                            picked.extend(parts[start - 1: stop])
                        out.append(separator.join(picked))
                    else:
                        if suppress:
                            continue
                        out.append(line)
                else:
                    pieces: List[str] = []
                    for start, end in ranges:
                        stop = end if end is not None else len(line)
                        pieces.append(line[start - 1: stop])
                    out.append("".join(pieces))
        return _join_lines(out), None, 0, None

    def _run_stage(
        self, plan: _StagePlan, stdin_text: str, read_paths: List[str]
    ) -> Tuple[str, Optional[str], int, Optional[str]]:
        if plan.error_summary is not None:
            return "", plan.error_message, plan.exit_status, plan.error_summary
        if plan.utility == "cat":
            return self._stage_cat(plan, stdin_text, read_paths)
        if plan.utility == "grep":
            return self._stage_grep(plan, stdin_text, read_paths)
        if plan.utility == "wc":
            return self._stage_wc(plan, stdin_text, read_paths)
        if plan.utility == "head":
            return self._stage_head(plan, stdin_text, read_paths)
        if plan.utility == "tail":
            return self._stage_tail(plan, stdin_text, read_paths)
        if plan.utility == "sort":
            return self._stage_sort(plan, stdin_text, read_paths)
        if plan.utility == "uniq":
            return self._stage_uniq(plan, stdin_text, read_paths)
        return self._stage_cut(plan, stdin_text, read_paths)

    def _next_run_reference(self) -> Tuple[str, int]:
        console = self.config.console
        number = console.next_run_number
        while f"RUN-{number:06d}" in self.config.runs:
            number += 1
        reference = f"RUN-{number:06d}"
        console.next_run_number = number + 1
        console.updated_at = self.config.current_time
        return reference, number

    @tool
    def execute_command(self, command_line: str, case_reference: Optional[str] = None) -> Dict[str, Any]:
        """Run one documented finite text pipeline over current workspace files and record it.

        Args:
            command_line: One pipeline of at most four stages separated by "|", for example
                "cut -d , -f 1,3 inputs/sample.csv | sort -t , -k 2 -n". Utilities are cat,
                grep, wc, head, tail, sort, uniq and cut, with the exact options listed by
                get_command_reference; whitespace separates tokens and double quotes group
                spaces. Redirection, ;, &&, $, backticks, glob expansion, Python or shell are
                not available. File operands resolve against the current directory.
            case_reference: Optional opaque BriefDesk case reference stamped onto the run; it is
                stored verbatim and never validated or reissued here.

        Returns:
            The recorded run: run_reference, stage evidence with per-stage exit_status,
            exit_status (last stage), status, stdout and stderr with counts and sha256,
            input_files digests and error_summary. Domain negatives such as an unknown command
            (127), bad syntax (2) or grep with no match (1) are recorded runs, not refusals.
        """
        try:
            if not isinstance(command_line, str):
                raise WorkspaceError("empty_command", "command_line must be a string.", "command_line")
            if command_line.strip() == "":
                raise WorkspaceError("empty_command", "command_line is empty; no run was recorded.", "command_line")
            if len(command_line) > MAX_COMMAND_CHARS:
                raise WorkspaceError(
                    "command_too_long",
                    f"command_line exceeds {MAX_COMMAND_CHARS} characters; no run was recorded.",
                    "command_line",
                )
            if case_reference is not None and not isinstance(case_reference, str):
                raise WorkspaceError(
                    "invalid_argument", "case_reference must be a string or omitted.", "case_reference"
                )
            cwd = self.config.console.cwd
            plans: List[_StagePlan] = []
            syntax_message: Optional[str] = None
            try:
                stages = self._tokenize(command_line)
            except _SyntaxError as exc:
                stages = []
                syntax_message = str(exc)
            if syntax_message is None:
                if len(stages) > MAX_STAGES:
                    raise WorkspaceError(
                        "too_many_stages",
                        f"A pipeline may have at most {MAX_STAGES} stages; no run was recorded.",
                        "command_line",
                    )
                if any(len(stage) == 0 for stage in stages):
                    syntax_message = "empty pipeline stage"
            if syntax_message is None:
                for index, tokens in enumerate(stages, start=1):
                    plan = self._parse_stage(tokens, index)
                    self._attach_files(plan, cwd)
                    plans.append(plan)
                read_paths: List[str] = []
                stdin_text = ""
                stage_records: List[RunStage] = []
                stderr_parts: List[str] = []
                stdout_text = ""
                last_exit = 0
                last_summary: Optional[str] = None
                for plan in plans:
                    out, error_message, exit_status, error_summary = self._run_stage(
                        plan, stdin_text, read_paths
                    )
                    if error_summary is not None and error_message:
                        stderr_parts.append(f"stage {plan.index}: {error_message}\n")
                    stage_records.append(
                        RunStage(
                            index=plan.index,
                            utility=plan.utility,
                            options=list(plan.options),
                            operands=list(plan.operands),
                            exit_status=exit_status,
                            error_summary=error_summary,
                        )
                    )
                    stdin_text = out if exit_status == 0 else ""
                    stdout_text = out if exit_status == 0 else ""
                    last_exit = exit_status
                    last_summary = error_summary
                stderr_text = "".join(stderr_parts)
                manifest: Dict[str, RunInputFile] = {}
                for path in read_paths:
                    item = self.config.files.get(path)
                    if item is None or path in manifest:
                        continue
                    manifest[path] = RunInputFile(
                        path=item.path,
                        sha256=item.sha256,
                        size_bytes=item.size_bytes,
                        line_count=item.line_count,
                    )
                capture_out = _capture(stdout_text)
                capture_err = _capture(stderr_text)
                reference, number = self._next_run_reference()
                run = CommandRun(
                    run_reference=reference,
                    run_number=number,
                    case_reference=case_reference,
                    working_directory=cwd,
                    command_line=command_line,
                    stages=stage_records,
                    stage_count=len(stage_records),
                    status="succeeded" if last_exit == 0 else "failed",
                    exit_status=last_exit,
                    stdout=capture_out[0],
                    stdout_byte_count=capture_out[1],
                    stdout_line_count=capture_out[2],
                    stdout_sha256=capture_out[3],
                    stdout_truncated=capture_out[4],
                    stderr=capture_err[0],
                    stderr_byte_count=capture_err[1],
                    stderr_line_count=capture_err[2],
                    stderr_sha256=capture_err[3],
                    stderr_truncated=capture_err[4],
                    input_files=[manifest[key] for key in sorted(manifest)],
                    error_summary=last_summary,
                    recorded_at=self.config.current_time,
                )
            else:
                stderr_text = f"syntax error: {syntax_message}; no stage was executed\n"
                capture_out = _capture("")
                capture_err = _capture(stderr_text)
                reference, number = self._next_run_reference()
                run = CommandRun(
                    run_reference=reference,
                    run_number=number,
                    case_reference=case_reference,
                    working_directory=cwd,
                    command_line=command_line,
                    stages=[],
                    stage_count=0,
                    status="failed",
                    exit_status=2,
                    stdout=capture_out[0],
                    stdout_byte_count=capture_out[1],
                    stdout_line_count=capture_out[2],
                    stdout_sha256=capture_out[3],
                    stdout_truncated=capture_out[4],
                    stderr=capture_err[0],
                    stderr_byte_count=capture_err[1],
                    stderr_line_count=capture_err[2],
                    stderr_sha256=capture_err[3],
                    stderr_truncated=capture_err[4],
                    input_files=[],
                    error_summary="syntax_error",
                    recorded_at=self.config.current_time,
                )
            self.config.runs[run.run_reference] = run
            return self._run_payload(run, include_streams=True)
        except WorkspaceError as exc:
            return exc.envelope()

    def _run_payload(self, run: CommandRun, include_streams: bool, stale_map: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "run_reference": run.run_reference,
            "run_number": run.run_number,
            "case_reference": run.case_reference,
            "working_directory": run.working_directory,
            "command_line": run.command_line,
            "stages": [
                {
                    "index": stage.index,
                    "utility": stage.utility,
                    "options": list(stage.options),
                    "operands": list(stage.operands),
                    "exit_status": stage.exit_status,
                    "error_summary": stage.error_summary,
                }
                for stage in run.stages
            ],
            "stage_count": run.stage_count,
            "status": run.status,
            "exit_status": run.exit_status,
            "stdout_byte_count": run.stdout_byte_count,
            "stdout_line_count": run.stdout_line_count,
            "stdout_sha256": run.stdout_sha256,
            "stdout_truncated": run.stdout_truncated,
            "stderr_byte_count": run.stderr_byte_count,
            "stderr_line_count": run.stderr_line_count,
            "stderr_sha256": run.stderr_sha256,
            "stderr_truncated": run.stderr_truncated,
            "error_summary": run.error_summary,
            "recorded_at": run.recorded_at,
            "stale_input_count": 0,
        }
        if include_streams:
            payload["stdout"] = run.stdout
            payload["stderr"] = run.stderr
        entries: List[Dict[str, Any]] = []
        stale_count = 0
        for item in run.input_files:
            current_sha = None
            current = self.config.files.get(item.path)
            if current is not None:
                current_sha = current.sha256
            stale = current_sha != item.sha256
            if stale:
                stale_count += 1
            entry: Dict[str, Any] = {
                "path": item.path,
                "sha256": item.sha256,
                "size_bytes": item.size_bytes,
                "line_count": item.line_count,
            }
            if stale_map is not None:
                entry["current_sha256"] = current_sha
                entry["stale"] = stale
            entries.append(entry)
        payload["input_files"] = entries
        payload["stale_input_count"] = stale_count
        return payload

    @tool
    def list_runs(
        self,
        case_reference: Optional[str] = None,
        working_directory: Optional[str] = None,
        status: Optional[Literal["succeeded", "failed"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """List recorded runs newest-first with optional case, directory and status filters.

        Args:
            case_reference: Optional exact BriefDesk case reference filter.
            working_directory: Optional working-directory filter, absolute or relative to the
                current directory; it need not still exist.
            status: Optional filter, either "succeeded" or "failed".
            limit: Page size from 1 to 100; defaults to 20.
            offset: Zero-based row offset into the filtered, newest-first list; defaults to 0.

        Returns:
            runs with run_reference, working_directory, command_line, status, exit_status,
            stage_count, input_file_count and recorded_at, plus total, limit, offset and
            has_more for paging.
        """
        try:
            page = self._as_int(limit, "limit", "invalid_limit", minimum=1, maximum=100, default=20)
            start = self._as_int(offset, "offset", "invalid_limit", minimum=0, default=0)
            if status is not None and status not in ("succeeded", "failed"):
                raise WorkspaceError(
                    "invalid_status", "status must be succeeded or failed.", "status"
                )
            if case_reference is not None and not isinstance(case_reference, str):
                raise WorkspaceError(
                    "invalid_argument", "case_reference must be a string or omitted.", "case_reference"
                )
            directory_filter: Optional[str] = None
            if working_directory is not None:
                directory_filter = self._resolve_optional(
                    working_directory, self.config.console.cwd, "working_directory"
                )
            rows = sorted(self.config.runs.values(), key=lambda run: run.run_number, reverse=True)
            filtered = []
            for run in rows:
                if case_reference is not None and run.case_reference != case_reference:
                    continue
                if directory_filter is not None and run.working_directory != directory_filter:
                    continue
                if status is not None and run.status != status:
                    continue
                filtered.append(run)
            window = filtered[start: start + page]
            return {
                "runs": [
                    {
                        "run_reference": run.run_reference,
                        "run_number": run.run_number,
                        "case_reference": run.case_reference,
                        "working_directory": run.working_directory,
                        "command_line": run.command_line,
                        "status": run.status,
                        "exit_status": run.exit_status,
                        "stage_count": run.stage_count,
                        "input_file_count": len(run.input_files),
                        "error_summary": run.error_summary,
                        "recorded_at": run.recorded_at,
                    }
                    for run in window
                ],
                "total": len(filtered),
                "limit": page,
                "offset": start,
                "has_more": start + len(window) < len(filtered),
            }
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def get_run(self, run_reference: str) -> Dict[str, Any]:
        """Read a run's full immutable evidence record and flag inputs that changed since.

        Args:
            run_reference: Run identifier such as RUN-000001 from execute_command or list_runs.

        Returns:
            The run metadata, stages with per-stage exit_status, status, exit_status, stdout and
            stderr counts, digests and truncation flags, and input_files with current_sha256,
            stale and stale_input_count. Stream bodies come from read_run_output.
        """
        try:
            if not isinstance(run_reference, str):
                raise WorkspaceError(
                    "run_not_found", "run_reference must be a string.", "run_reference"
                )
            run = self.config.runs.get(run_reference)
            if run is None:
                raise WorkspaceError(
                    "run_not_found", "No run has that reference.", "run_reference"
                )
            return self._run_payload(run, include_streams=False, stale_map={})
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def read_run_output(
        self,
        run_reference: str,
        stream: Literal["stdout", "stderr"],
        start_line: int = 1,
        max_lines: int = 2000,
    ) -> Dict[str, Any]:
        """Read a recorded run's stdout or stderr lines, independent of current file contents.

        Args:
            run_reference: Run identifier such as RUN-000001 from execute_command or list_runs.
            stream: Either "stdout" or "stderr".
            start_line: 1-based first captured line to return; defaults to 1.
            max_lines: Maximum captured lines to return, 1 to 5000; defaults to 2000.

        Returns:
            The selected text with start_line, end_line, lines_returned, captured_line_count,
            stream_line_count, stream_byte_count, stream_sha256, capture_truncated,
            range_truncated and truncated, so a failed run's error text stays quotable.
        """
        try:
            if not isinstance(run_reference, str):
                raise WorkspaceError(
                    "run_not_found", "run_reference must be a string.", "run_reference"
                )
            if stream not in ("stdout", "stderr"):
                raise WorkspaceError("invalid_stream", "stream must be stdout or stderr.", "stream")
            start = self._as_int(start_line, "start_line", "invalid_line_range", minimum=1, default=1)
            count = self._as_int(
                max_lines, "max_lines", "invalid_line_range", minimum=1, maximum=MAX_CAPTURE_LINES, default=2000
            )
            run = self.config.runs.get(run_reference)
            if run is None:
                raise WorkspaceError(
                    "run_not_found", "No run has that reference.", "run_reference"
                )
            if stream == "stdout":
                text = run.stdout
                full_line_count = run.stdout_line_count
                full_byte_count = run.stdout_byte_count
                full_digest = run.stdout_sha256
                capture_truncated = run.stdout_truncated
            else:
                text = run.stderr
                full_line_count = run.stderr_line_count
                full_byte_count = run.stderr_byte_count
                full_digest = run.stderr_sha256
                capture_truncated = run.stderr_truncated
            captured_line_count = len(_line_spans(text))
            selected = _slice_lines(text, start - 1, count)
            lines_returned = min(count, max(captured_line_count - (start - 1), 0))
            end_line = start - 1 + lines_returned
            range_truncated = end_line < captured_line_count
            return {
                "run_reference": run.run_reference,
                "stream": stream,
                "text": selected,
                "start_line": start,
                "end_line": end_line,
                "lines_returned": lines_returned,
                "captured_line_count": captured_line_count,
                "stream_line_count": full_line_count,
                "stream_byte_count": full_byte_count,
                "stream_sha256": full_digest,
                "capture_truncated": capture_truncated,
                "range_truncated": range_truncated,
                "truncated": capture_truncated or range_truncated,
            }
        except WorkspaceError as exc:
            return exc.envelope()

    # ================================================================ export
    def _next_export_reference(self) -> Tuple[str, int]:
        console = self.config.console
        number = console.next_export_number
        while f"EXP-{number:06d}" in self.config.exports:
            number += 1
        reference = f"EXP-{number:06d}"
        console.next_export_number = number + 1
        console.updated_at = self.config.current_time
        return reference, number

    @staticmethod
    def _export_payload(item: ExportRecord) -> Dict[str, Any]:
        return {
            "export_reference": item.export_reference,
            "export_number": item.export_number,
            "path": item.path,
            "sha256": item.sha256,
            "size_bytes": item.size_bytes,
            "line_count": item.line_count,
            "revision": item.revision,
            "case_reference": item.case_reference,
            "suggested_relative_path": item.suggested_relative_path,
            "content_kind": item.content_kind,
            "media_type": item.media_type,
            "status": item.status,
            "superseded_by_export_reference": item.superseded_by_export_reference,
            "content": item.content,
            "created_at": item.created_at,
            "handoff": {
                "case_reference": item.case_reference,
                "relative_path": item.suggested_relative_path,
                "content": item.content,
                "content_kind": item.content_kind,
                "media_type": item.media_type,
                "source_reference": item.export_reference,
            },
            "peer_state_changed": False,
        }

    @staticmethod
    def _validate_relative(value: Any) -> str:
        if not isinstance(value, str) or value == "":
            raise WorkspaceError(
                "invalid_relative_path", "suggested_relative_path must be a non-empty string.", "suggested_relative_path"
            )
        if value.startswith("/") or "\\" in value or "\x00" in value:
            raise WorkspaceError(
                "invalid_relative_path",
                "suggested_relative_path must be relative with no leading '/' or backslash.",
                "suggested_relative_path",
            )
        if any(segment in ("", ".", "..") for segment in value.split("/")):
            raise WorkspaceError(
                "invalid_relative_path",
                "suggested_relative_path cannot contain empty, '.' or '..' segments.",
                "suggested_relative_path",
            )
        return value

    @tool
    def export_file(
        self,
        path: Optional[str] = None,
        case_reference: Optional[str] = None,
        content_kind: Optional[str] = None,
        media_type: Optional[str] = None,
        suggested_relative_path: Optional[str] = None,
        export_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Freeze a file's current text and return the exact Workbench.place_file handoff.

        Args:
            path: File to freeze, absolute or relative to the current directory; required for a
                new export and omitted when reading an existing export back.
            case_reference: Opaque BriefDesk case reference, stored verbatim and echoed into
                handoff.case_reference; required for a new export.
            content_kind: Opaque receiving-system content-kind string, echoed unchanged;
                required for a new export.
            media_type: Opaque receiving-system media-type string, echoed unchanged; required
                for a new export.
            suggested_relative_path: Optional safe relative path for handoff.relative_path; it
                defaults to the file's path relative to /workspace.
            export_reference: Existing EXP-NNNNNN to read back; when supplied nothing is created
                and the other new-export arguments must be omitted.

        Returns:
            The snapshot (export_reference, path, content, sha256, size_bytes, line_count,
            revision, status) and handoff with exactly case_reference, relative_path, content,
            content_kind, media_type and source_reference. peer_state_changed is always false:
            call Workbench.place_file yourself. A newer export of the same path supersedes the
            earlier record, whose content stays readable.
        """
        try:
            if export_reference is not None:
                if not isinstance(export_reference, str):
                    raise WorkspaceError(
                        "export_not_found", "export_reference must be a string.", "export_reference"
                    )
                if any(value is not None for value in (path, case_reference, content_kind, media_type, suggested_relative_path)):
                    raise WorkspaceError(
                        "invalid_export_request",
                        "Readback mode takes only export_reference; omit the new-export arguments.",
                        "export_reference",
                    )
                item = self.config.exports.get(export_reference)
                if item is None:
                    raise WorkspaceError(
                        "export_not_found", "No export has that reference.", "export_reference"
                    )
                return self._export_payload(item)
            if path is None:
                raise WorkspaceError(
                    "invalid_export_request",
                    "path is required for a new export (or pass export_reference to read one back).",
                    "path",
                )
            if not isinstance(path, str):
                raise WorkspaceError("invalid_path", "path must be a string.", "path")
            for name, value in (
                ("case_reference", case_reference),
                ("content_kind", content_kind),
                ("media_type", media_type),
            ):
                if not isinstance(value, str) or value == "":
                    raise WorkspaceError(
                        "invalid_export_request",
                        f"{name} is required for a new export and must be a non-empty string.",
                        name,
                    )
            relative = (
                _workspace_relative(self._resolve(path, self.config.console.cwd, "path"))
                if suggested_relative_path is None
                else self._validate_relative(suggested_relative_path)
            )
            cwd = self.config.console.cwd
            target = self._resolve(path, cwd, "path")
            item = self._require_file(target, "path")
            if len(item.content.encode("utf-8")) > MAX_FILE_BYTES:
                raise WorkspaceError(
                    "content_too_large",
                    f"The snapshot exceeds the {MAX_FILE_BYTES}-byte export limit.",
                    "path",
                )
            reference, number = self._next_export_reference()
            now = self.config.current_time
            for existing in self.config.exports.values():
                if existing.path == item.path and existing.status == "active":
                    existing.status = "superseded"
                    existing.superseded_by_export_reference = reference
            record = ExportRecord(
                export_reference=reference,
                export_number=number,
                path=item.path,
                content=item.content,
                sha256=item.sha256,
                size_bytes=item.size_bytes,
                line_count=item.line_count,
                revision=item.revision,
                case_reference=case_reference or "",
                suggested_relative_path=relative,
                content_kind=content_kind or "",
                media_type=media_type or "",
                status="active",
                superseded_by_export_reference=None,
                created_at=now,
            )
            self.config.exports[reference] = record
            return self._export_payload(record)
        except WorkspaceError as exc:
            return exc.envelope()

    @tool
    def get_command_reference(self) -> Dict[str, Any]:
        """Return the finite command grammar, utility catalog, exit statuses and limits.

        Returns:
            Static discoverability data: the pipeline and token grammar, the eight supported
            utilities with their exact option sets, exit statuses 0/1/2/127, size, stage and
            capture limits, path-resolution rules and the public refusal codes. It reads and
            writes no state.
        """
        return {
            "grammar": (
                "pipeline := stage ( '|' stage ){0,3}; stage := utility ( whitespace token )*; "
                "token := bare | quoted. Whitespace separates tokens; double quotes group spaces "
                "and only \\\" and \\\\ are escapes inside quotes. Options and their values are "
                "separate tokens (no combined short flags). Redirection, ';', '&&', '||', '$', "
                "backticks, command substitution, glob expansion, subshells, arithmetic, Python "
                "and multiple pipelines are not available."
            ),
            "utilities": [
                {"name": "cat", "syntax": "cat [FILE ...]", "options": []},
                {"name": "grep", "syntax": "grep [-i] [-v] [-c] [-n] PATTERN [FILE ...]", "options": ["-i", "-v", "-c", "-n"]},
                {"name": "wc", "syntax": "wc [-l] [-w] [-c] [FILE ...]", "options": ["-l", "-w", "-c"]},
                {"name": "head", "syntax": "head [-n N] [FILE]", "options": ["-n"]},
                {"name": "tail", "syntax": "tail [-n N|+N] [FILE]", "options": ["-n"]},
                {"name": "sort", "syntax": "sort [-n] [-r] [-u] [-k N[,M]] [-t SEP] [FILE]", "options": ["-n", "-r", "-u", "-k", "-t"]},
                {"name": "uniq", "syntax": "uniq [-c] [-d] [-u] [FILE]", "options": ["-c", "-d", "-u"]},
                {"name": "cut", "syntax": "cut -d SEP -f LIST [-s] [FILE] | cut -c LIST [FILE]", "options": ["-d", "-f", "-c", "-s"]},
            ],
            "utility_notes": [
                "cat, grep, wc accept several file operands; head, tail, sort, uniq, cut accept at most one.",
                "A stage with no file operand reads the previous stage's stdout, or empty input for stage 1.",
                "grep is literal (no regular expressions); a stage with no match exits 1.",
                "sort is stable and compares code points with no locale collation; -k fields are 1-based.",
                "uniq compares adjacent lines only; use sort | uniq -c for grouped counts.",
                "cut -f on a text/csv file validates the requested fields against the header field count.",
                "Pipeline exit_status is the last stage's status; earlier stage failures stay in stages[].",
            ],
            "exit_statuses": [
                {"code": 0, "meaning": "success, selected lines found, or no pipeline error"},
                {"code": 1, "meaning": "grep selected no lines"},
                {"code": 2, "meaning": "syntax, usage, missing file, bad option or the text/csv column guard"},
                {"code": 127, "meaning": "unknown utility"},
            ],
            "limits": {
                "max_file_bytes": MAX_FILE_BYTES,
                "max_file_lines": MAX_FILE_LINES,
                "max_command_characters": MAX_COMMAND_CHARS,
                "max_pipeline_stages": MAX_STAGES,
                "max_capture_bytes": MAX_CAPTURE_BYTES,
                "max_capture_lines": MAX_CAPTURE_LINES,
                "max_search_hits": MAX_SEARCH_HITS,
                "max_path_characters": MAX_PATH_CHARS,
            },
            "path_rules": (
                "Root is /workspace. Relative paths resolve against the current directory; '.' and "
                "'..' collapse; a leading '/' is accepted only for /workspace or a descendant. No "
                "symlinks, host filesystem, NUL or backslash characters. An operand that would "
                "escape /workspace refuses the whole execute_command call and records no run."
            ),
            "line_count_definition": (
                "LF terminators when the text ends with LF, otherwise terminators + 1 for "
                "non-empty text and 0 for empty text; read_file and wc -l use this definition."
            ),
            "refusal_codes": [
                "invalid_path", "path_outside_workspace", "path_not_found", "not_a_directory",
                "not_a_file", "path_exists", "directory_not_empty", "cwd_protected",
                "path_protected", "invalid_move", "invalid_copy", "unsupported_operation",
                "invalid_content", "content_too_large", "invalid_media_type", "invalid_old_text",
                "old_text_not_found", "old_text_not_unique", "invalid_digest", "digest_mismatch",
                "invalid_pattern", "invalid_limit", "invalid_status", "invalid_stream",
                "invalid_line_range", "invalid_kind", "invalid_argument", "run_not_found",
                "export_not_found", "invalid_export_request", "invalid_relative_path",
                "empty_command", "command_too_long", "too_many_stages",
            ],
            "handoff_note": (
                "export_file freezes a snapshot here and returns the six place_file arguments. It "
                "does not modify Workbench; the operator calls Workbench.place_file itself."
            ),
        }


TOOL_CLASS = CommandWorkspace
