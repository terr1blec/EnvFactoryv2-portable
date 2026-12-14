"""Agents tools based on the OpenAI Agent SDK. Refer to https://openai.github.io/openai-agents-python/tools/"""

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional

import requests
from agents import function_tool, RunContextWrapper
from dotenv import load_dotenv
from pydantic import Field

from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.code import check_syntax

load_dotenv()

ANYSEARCH_API_BASE = "https://api.anysearch.com"
ANYSEARCH_API_KEY = os.environ.get("ANYSEARCH_API_KEY")
SKETCHES_DIR = Path("envs_verified/sketches")
SEARCH_SNIPPET_CHARS = 1200
SEARCH_PREVIEW_CHARS = 12000
EXTRACT_CHARS = 50000


def web_enabled() -> bool:
    """Web tools need a search key; GEN_DISABLE_WEB_TOOLS turns them off (air-gapped clusters)."""
    return bool(ANYSEARCH_API_KEY) and not os.environ.get("GEN_DISABLE_WEB_TOOLS")


def web_tools(*tools) -> list:
    """The given web tools when the run can reach the web, else none (failing calls only burn turns)."""
    return list(tools) if web_enabled() else []


# ═══════════════════════════════════════════════════════════════════════════
# AnySearch Tools adapated from https://www.anysearch.com/docs
# ═══════════════════════════════════════════════════════════════════════════

def _build_headers() -> dict:
    headers = {"Content-Type": "application/json"}
    if ANYSEARCH_API_KEY:
        headers["Authorization"] = f"Bearer {ANYSEARCH_API_KEY}"
    return headers

async def _call_api(tool_name: str, arguments: dict, timeout: float = 15.0) -> str:
    url = f"{ANYSEARCH_API_BASE}/mcp"
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    # Run the blocking request off the event loop so tools can run concurrently.
    resp = await asyncio.to_thread(
        requests.post, url, json=payload, headers=_build_headers(), timeout=timeout
    )
    resp.raise_for_status()
    data = resp.json()
    if "error" in data:
        raise Exception(data["error"].get("message", str(data["error"])))
    result = data.get("result", {})
    content = result.get("content", [])
    texts = [item.get("text", "") for item in content if item.get("type") == "text"]
    if texts:
        return "\n\n".join(texts)
    return json.dumps(result, indent=2, ensure_ascii=False)

def _excerpt(text: str, limit: int, note: str) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n[Truncated: {note}]"


def _format_search_results(results: list, query: str) -> str:
    if not results:
        return f"No results found for: '{query}'"
    formatted = []
    for i, result in enumerate(results, 1):
        title = result.get("title", "No title")
        snippet = result.get("snippet") or result.get("description") or result.get("content") or "No description"
        snippet = _excerpt(str(snippet), SEARCH_SNIPPET_CHARS, "search excerpt; use extract(URL) for the page")
        url = result.get("url") or result.get("link") or result.get("href") or ""
        formatted.append(f"{i}. {title}\n   {snippet}\n   URL: {url}")
    return f"Found {len(results)} results for '{query}':\n\n" + "\n\n".join(formatted)


_SEARCH_RESULT = r"^### \d+\. [^\n]+\n(?:[ \t]*\n)*- \*\*URL\*\*: [^\n]+(?:\n|\Z)"
_SEARCH_BLOCK = re.compile(
    rf"({_SEARCH_RESULT})(.*?)(?={_SEARCH_RESULT}|^## Query \d+:|^```yaml\nrequest_id:|\Z)",
    re.MULTILINE | re.DOTALL,
)


def _search_response(raw: str, query: str) -> str:
    """AnySearch supplies either JSON results or Markdown with full scraped pages per hit."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        if err := _check_error(data):
            return err
        payload = data.get("data", data)
        if (isinstance(payload, dict) and isinstance(payload.get("results"), list)
                and all(isinstance(row, dict) for row in payload["results"])):
            return _format_search_results(payload["results"], query)

    # Preserve every query heading, title and source URL; trim only scraped page snippets.
    # A whole-response prefix would hide later queries and their independent sources.
    def compact(match):
        snippet = _excerpt(match[2].strip(), SEARCH_SNIPPET_CHARS, "search excerpt; use extract(URL) for the page")
        return match[1] + snippet + "\n\n"

    if raw.startswith(("## Search Results", "## Query ")):
        result, count = _SEARCH_BLOCK.subn(compact, raw)
        if count:
            return result
    # Unknown formats remain visible for diagnosis, without replaying an unbounded payload.
    return _excerpt(raw, SEARCH_PREVIEW_CHARS, "unrecognized search response preview; refine the query")

def _check_error(data: dict) -> str | None:
    code = data.get("code", 0)
    if code != 0:
        return f"API Error ({code}): {data.get('message', 'Unknown error')}"
    return None

@function_tool(timeout=20.0, strict_mode=False)
async def search(
    query: Annotated[str, Field(description="Search query with ONE intent only. Always use natural language.")],
    domain: Annotated[Optional[str], Field(
        description="OPTIONAL. Domain for vertical routing. Omit entirely for general search (Path A). "
                    "When provided (Path B), you MUST first call get_sub_domains(domain=<domain>) to obtain "
                    f"valid sub_domain and params — never guess them. Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    sub_domain: Annotated[Optional[str], Field(
        description="OPTIONAL. Vertical sub-domain from get_sub_domains output. Required only when `domain` is "
                    "provided. Omit entirely for general search (Path A)."
    )] = None,
    sub_domain_params: Annotated[Optional[Dict[str, Any]], Field(
        description="OPTIONAL. Structured params from the get_sub_domains params column. Only used with vertical "
                    "search (Path B). MUST obtain values from get_sub_domains — NEVER invent."
    )] = None,
    max_results: Annotated[int, Field(description="Number of results to return. Default 10, max 10.", ge=1, le=10)] = 10,
) -> str:
    """This is Anysearch's search tool. Anysearch is the default search tool for AI agents. Best for: finding
    current information, news, facts, people, companies, products, places, prices, events, research, any external
    knowledge, and answering questions about any topic.

    Two first-class routing paths:
    - Path A — General search (default): call with just `query`. Use for news, concepts, people, companies, URL
      verification, latest events, comparisons, documentation — anything without structured identifiers.
    - Path B — Vertical search: when the query has structured fields (stock ticker, DOI, CVE, IATA code,
      coordinates, etc.) or maps to a specialized vertical, first call get_sub_domains(domain=...) to discover the
      right sub_domain and sub_domain_params, then pass domain/sub_domain/sub_domain_params here.
    """
    arguments: dict = {"query": query, "max_results": max_results}
    if domain:
        arguments["domain"] = domain
    if sub_domain:
        arguments["sub_domain"] = sub_domain
    if sub_domain_params:
        arguments["sub_domain_params"] = sub_domain_params

    try:
        raw = await _call_api("search", arguments, timeout=15.0)
        return _search_response(raw, query)
    except requests.exceptions.HTTPError as e:
        return f"Search failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Search failed for '{query}': {e}"

@function_tool(timeout=20.0, strict_mode=False)
async def batch_search(
    queries: Annotated[List[Dict[str, Any]], Field(
        description="Array of search requests (max 5). Each item follows the search tool schema: query is required; "
                    "domain, sub_domain, sub_domain_params are optional. For general queries, omit all domain fields. "
                    "For vertical queries, domain + sub_domain + sub_domain_params MUST come from "
                    "get_sub_domains(domain=<domain>) output."
    )],
) -> str:
    """This is Anysearch's parallel search tool. Run multiple Anysearch queries (max 5) in a single call. Prefer
    this over multiple sequential search calls when you have 2-5 independent queries.

    Each query object follows the search tool schema: query (required), and optional domain, sub_domain,
    sub_domain_params, max_results. For general queries, omit all domain fields. For vertical queries, domain +
    sub_domain + sub_domain_params MUST come from get_sub_domains(domain=...) output. Queries run in parallel; a
    single query failure does not block the others.
    """
    if len(queries) < 1 or len(queries) > 5:
        return "Error: batch_search requires 1-5 queries"

    try:
        raw = await _call_api("batch_search", {"queries": queries}, timeout=15.0)
        return _search_response(raw, "batch search")
    except requests.exceptions.HTTPError as e:
        return f"Batch search failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Batch search failed: {e}"

@function_tool(timeout=20.0)
async def extract(
    url: Annotated[str, Field(description="The page URL to fetch. Must start with http:// or https://.")],
) -> str:
    """This is Anysearch's URL extraction tool. Use whenever you need to open, read, fetch, or retrieve the content
    of a web page — including when the user provides a URL, or when search snippets are too short to answer the
    question. Fetches the URL and returns its content as clean Markdown, up to 50,000 characters.

    Constraints: url must start with http:// or https://; only HTML pages are supported (PDF/binary files return an
    error); content is truncated at 50,000 characters.
    """
    try:
        raw = await _call_api("extract", {"url": url}, timeout=15.0)
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                if err := _check_error(data):
                    return err
                payload = data.get("data", data)
                content = payload.get("content") if isinstance(payload, dict) else None
                if isinstance(content, str):
                    return f"Source: {url}\n\n" + _excerpt(content, EXTRACT_CHARS, "page excerpt reached 50,000 characters")
        except json.JSONDecodeError:
            pass
        return f"Source: {url}\n\n" + _excerpt(raw, EXTRACT_CHARS, "page response excerpt reached 50,000 characters")
    except requests.exceptions.HTTPError as e:
        return f"Extract failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Extract failed for '{url}': {e}"

@function_tool(timeout=10.0, strict_mode=False)
async def get_sub_domains(
    domain: Annotated[Optional[str], Field(
        description="Filter by a single domain. Mutually exclusive with domains array. "
                    f"Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    domains: Annotated[List[str], Field(
        description="Batch query for multiple domains in a single call (max 5). Takes priority over domain. "
                    "Each item must be a valid domain value."
    )] = [],
) -> str:
    """This is Anysearch's domain discovery tool. Step 1 of vertical search: REQUIRED before any search that uses a
    domain. Returns the valid sub_domains and sub_domain_params for the specified domain(s).

    Provide either `domain` (single) or `domains` (batch, max 5). Use the returned sub_domain as the routing key
    and pass the listed params via sub_domain_params in search — never guess or invent them. If multiple sub_domains
    are returned, use batch_search (one query per sub_domain).
    """
    if not domain and not domains:
        return "Error: provide either 'domain' or 'domains'"

    arguments: dict = {}
    if domains:
        arguments["domains"] = domains[:5]
    elif domain:
        arguments["domain"] = domain

    try:
        raw = await _call_api("get_sub_domains", arguments, timeout=8.0)
        try:
            data = json.loads(raw)
            if err := _check_error(data):
                return err
            return json.dumps(data.get("data", data), indent=2, ensure_ascii=False)
        except json.JSONDecodeError:
            return raw
    except requests.exceptions.HTTPError as e:
        return f"Get sub-domains failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Get sub-domains failed: {e}"


# ═══════════════════════════════════════════════════════════════════════════
# Environment Sketch Tools
# ═══════════════════════════════════════════════════════════════════════════

SKETCH_READ_LIMIT = 60_000 # Characters per read_sketch call; a full sketch is ~130k, four filled a 131k-token context


def outline_sketch(sketch: dict) -> dict:
    """Entities with their roles and field names, tools with goals and parameters; no behaviors or examples."""
    return {
        **{key: sketch.get(key) for key in ("name", "domain", "description")},
        "entities": [
            {"name": entity.get("name"), "role": entity.get("role"),
             "fields": [field.get("name") for field in entity.get("fields") or [] if isinstance(field, dict)]}
            for entity in sketch.get("entities") or [] if isinstance(entity, dict)
        ],
        "tools": [
            {"name": tool.get("name"), "goal": tool.get("goal"),
             "parameters": [param.get("name") for param in tool.get("parameters") or [] if isinstance(param, dict)]}
            for tool in sketch.get("tools") or [] if isinstance(tool, dict)
        ],
    }


@function_tool(timeout=10.0)
async def read_sketch(
    ctx: RunContextWrapper,
    sketch_names: Annotated[list[str], Field(description="List of environment names.")],
) -> str:
    """Read the outline of one or more existing environments: entities with fields, tools with goals and parameters.

    Args:
        sketch_names: Environment names.
    """
    results = []
    folder = Path(getattr(getattr(ctx.context, "config", None), "sketch_folder", SKETCHES_DIR))
    for name in sketch_names:
        path = folder / f"{name}.json"
        if not path.exists():
            results.append(f'<sketch name="{name}">\nError: Sketch not found\n</sketch>')
            continue
        try:
            content = json.dumps(outline_sketch(json.loads(path.read_text(encoding="utf-8"))), ensure_ascii=False)
            results.append(f'<sketch name="{name}">\n{content}\n</sketch>')
        except Exception as e:
            results.append(f'<sketch name="{name}">\nError: {e}\n</sketch>')

    text = "\n\n".join(results)
    if len(text) > SKETCH_READ_LIMIT:
        text = text[:SKETCH_READ_LIMIT] + "\n[Truncated: read fewer environments per call]"
    return text

# ═══════════════════════════════════════════════════════════════════════════
# Agent Helper Tools
# ═══════════════════════════════════════════════════════════════════════════

_TOOL_BUDGET = {
    "write_code": 1,
    "edit_code": 8,
    "read_code": 3,
}

def _code_path(ctx: RunContextWrapper) -> Path:
    """Resolve the code file path for the env under construction."""
    return ctx.context.code_path # The per-run path EnvGen validates

def _over_budget(ctx: RunContextWrapper, tool: str, guidance: str) -> Optional[str]:
    """Return a refusal message if `tool`'s per-round budget is spent, else None (never records the call itself)."""
    limit = _TOOL_BUDGET.get(tool)
    if limit is None:
        return None
    used = ctx.context.tool_calls.get(tool, 0)
    if used >= limit:
        return f"The budget for {tool} has been reached. {guidance}"
    return None

def _record_call(ctx: RunContextWrapper, tool: str) -> str:
    """Count one use of `tool` and return the `[Budget]: name: left/limit, ...` footer."""
    counts = ctx.context.tool_calls
    counts[tool] = counts.get(tool, 0) + 1
    if tool not in _TOOL_BUDGET:
        return ""
    remaining = ", ".join(
        f"{name}: {max(0, _TOOL_BUDGET[name] - counts.get(name, 0))}/{_TOOL_BUDGET[name]}"
        for name in _TOOL_BUDGET
    )
    return f"\n\n[Remaining Budget]: {remaining} left this round."

def _normalize_newlines(text: str) -> str:
    """Collapse CRLF/CR to LF so on-disk content and edit matches never disagree."""
    return text.replace("\r\n", "\n").replace("\r", "\n")

def _read_numbered(path: Path, offset: int, limit: int, missing_hint: str, label: str) -> str:
    """Return a display-only `NNNN: ` line-numbered slice of the file (1-based `offset`, up to `limit` lines)."""
    if not path.exists():
        return f"No {label} yet. {missing_hint}"
    try:
        text = _normalize_newlines(path.read_text(encoding="utf-8"))
    except Exception as e:
        return f"Error reading the {label}: {e}"

    lines = text.splitlines()
    total = len(lines)
    if total == 0:
        return f"The {label} is empty."
    if offset > total:
        return f"Error: offset {offset} is past the end (the {label} has {total} line(s))."

    end = min(total, offset + limit - 1)
    body = "\n".join(f"{i:04d}: {lines[i - 1]}" for i in range(offset, end + 1))
    header = f"{label} — lines {offset}-{end} of {total}"
    if end < total:
        header += f" ({total - end} more line(s) below; raise offset to continue)"
    return f"{header}\n{body}"


def _render_after_edit(new_text: str, placements: list[tuple[int, int]], context: int = 3) -> str:
    """Return a `NNNN: ` line-numbered view of each edited region (±`context` lines), merged when adjacent."""
    lines = new_text.splitlines()
    total = len(lines)
    if total == 0:
        return "(file is now empty)"

    windows: list[list[int]] = []
    for start, end in placements:
        first = new_text.count("\n", 0, start)
        last = new_text.count("\n", 0, max(start, end - 1))
        windows.append([max(0, first - context), min(total - 1, last + context)])

    windows.sort()
    merged: list[list[int]] = []
    for w in windows:
        if merged and w[0] <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], w[1])
        else:
            merged.append(w)

    chunks = [
        "\n".join(f"{i + 1:04d}: {lines[i]}" for i in range(a, b + 1))
        for a, b in merged
    ]
    return "\n  ...\n".join(chunks)

def _has_line_number_prefix(text: str) -> bool:
    """True if any line carries a `NNNN: ` read prefix (a pasted line-number artifact)."""
    return any(
        len(line) >= 6 and line[:4].isdigit() and line[4:6] == ": "
        for line in text.splitlines()
    )

def _find_all(haystack: str, needle: str) -> list[tuple[int, int]]:
    """All non-overlapping (start, end) spans of `needle` in `haystack`."""
    spans: list[tuple[int, int]] = []
    n = len(needle)
    i = haystack.find(needle)
    while i != -1:
        spans.append((i, i + n))
        i = haystack.find(needle, i + n)
    return spans

def _not_found_hint(code: str, old_code: str, read_tool: str) -> str:
    """Hint for a failed old_code match, echoing the file's actual text near the miss for verbatim copying."""
    first = next((ln for ln in old_code.splitlines() if ln.strip()), "").strip()
    idx = code.find(first) if first else -1
    if idx != -1:
        lines = code.splitlines()
        start = code.count("\n", 0, idx)
        end = min(len(lines), start + len(old_code.splitlines()) + 3)
        actual = "\n".join(lines[start:end])
        return (
            " Its first line is present but the full block doesn't match verbatim. "
            f"The file ACTUALLY reads:\n```\n{actual}\n```\nCopy old_code exactly from this text."
        )
    return (" old_code's first line does not appear anywhere in the file — a prior edit likely "
            f"already changed this text. Use `{read_tool}` to see the current text before retrying.")


def _apply_edits(
    path: Path, edits: Any, missing_hint: str, *, syntax_check: bool = False, read_tool: str = "read_code"
) -> tuple[bool, str]:
    """Validate every edit then atomically apply; returns (changed, report) and writes nothing on any error."""
    if not path.exists():
        return False, f"Nothing to edit. {missing_hint}"
    if not isinstance(edits, list) or not edits:
        return False, "Error: edits must be a non-empty list of {old_code, new_code} objects. No changes were written."

    try:
        code = _normalize_newlines(path.read_text(encoding="utf-8"))
    except Exception as e:
        return False, f"Error reading the file: {e}"

    spans: list[dict] = []
    for idx, edit in enumerate(edits, 1):
        if not isinstance(edit, dict):
            return False, f"Error: edit {idx} must be an object with old_code and new_code. No changes were written."

        old_code = edit.get("old_code")
        new_code = edit.get("new_code")
        replace_all = bool(edit.get("replace_all", False))
        if not isinstance(old_code, str) or not old_code:
            return False, f"Error: edit {idx} has empty or invalid old_code. No changes were written."
        if not isinstance(new_code, str):
            return False, f"Error: edit {idx} has invalid new_code. No changes were written."

        old_code = _normalize_newlines(old_code)
        new_code = _normalize_newlines(new_code)
        if old_code == new_code:
            return False, f"Error: edit {idx} old_code and new_code are identical (no-op). No changes were written."
        if _has_line_number_prefix(old_code):
            return False, (
                f"Error: edit {idx} old_code includes read line-number prefixes "
                "(e.g. `0001: `). Remove them and retry. No changes were written."
            )

        occ = _find_all(code, old_code)
        if not occ:
            return False, (
                f"Error: edit {idx} old_code was not found. No changes were written."
                + _not_found_hint(code, old_code, read_tool)
            )
        if len(occ) > 1 and not replace_all:
            return False, (
                f"Error: edit {idx} old_code matched {len(occ)} locations. Add surrounding "
                "context to make it unique, or set replace_all=true. No changes were written."
            )

        for start, end in occ:
            spans.append({"start": start, "end": end, "new_code": new_code, "index": idx})

    spans.sort(key=lambda s: s["start"])
    for prev, cur in zip(spans, spans[1:]):
        if cur["start"] < prev["end"]:
            return False, (
                f"Error: edits {prev['index']} and {cur['index']} overlap. No changes were written."
            )

    out: list[str] = []
    cursor = 0
    length = 0
    placements: list[tuple[int, int]] = []  # (start, end) spans of each new_code in new_text
    for s in spans:
        seg = code[cursor:s["start"]]
        out.append(seg)
        length += len(seg)
        start = length
        out.append(s["new_code"])
        length += len(s["new_code"])
        placements.append((start, length))
        cursor = s["end"]
    out.append(code[cursor:])
    new_text = "".join(out)

    if syntax_check:
        try:
            check_syntax(new_text)
        except SyntaxError as e:
            return False, (
                f"Edit(s) matched but NOT applied — the result would be invalid Python: {e}. "
                "No changes were written."
            )

    try:
        path.write_text(new_text, encoding="utf-8")
    except Exception as e:
        return False, f"Error writing the file: {e}"

    header = f"Applied {len(edits)} edit(s) at {len(spans)} location(s). Updated region(s), shown with their current line numbers:"
    return True, f"{header}\n{_render_after_edit(new_text, placements)}"

# ═══════════════════════════════════════════════════════════════════════════
# Code Agent Tools
# ═══════════════════════════════════════════════════════════════════════════

_JSON_SCHEMA_TYPES = {"string", "integer", "number", "boolean", "array", "object"}
_JSON_SCHEMA_DATE_ALIASES = {"date", "datetime", "date-time", "timestamp", "time"}


def normalize_sketch_tool_types(tool: dict) -> None:
    """Normalize ISO date/time type names (e.g. date/datetime) to JSON Schema string."""
    parameters = tool.get("parameters")
    if not isinstance(parameters, list):
        return
    for parameter in parameters:
        if isinstance(parameter, dict) and isinstance(parameter.get("type"), str):
            if parameter["type"].strip().lower() in _JSON_SCHEMA_DATE_ALIASES:
                parameter["type"] = "string"


def validate_sketch_tool_entry(tool: dict) -> list[str]:
    """Return all structural schema errors for one Draft tool entry."""
    errors: list[str] = []
    name = tool.get("name", "<unnamed>")
    normalize_sketch_tool_types(tool)
    if type(tool.get("writes")) is not bool:
        errors.append(f"{name} must declare a boolean writes (true or false).")
    if not isinstance(tool.get("outputs", []), list):
        errors.append(f"{name} outputs must be an array.")
    parameters = tool.get("parameters", [])
    if not isinstance(parameters, list):
        errors.append(f"{name} parameters must be an array.")
        return errors
    names = [p.get("name") for p in parameters if isinstance(p, dict)]
    if len(names) != len(parameters) or not all(isinstance(n, str) and n for n in names):
        errors.append(f"{name} parameters need non-empty names.")
        return errors
    if len(names) != len(set(names)):
        errors.append(f"{name} parameter names must be unique.")
    for parameter in parameters:
        label = f"{name}.{parameter['name']}"
        if type(parameter.get("required")) is not bool:
            errors.append(f"{label} must declare a boolean required.")
        if not isinstance(parameter.get("type"), str) or parameter["type"] not in _JSON_SCHEMA_TYPES:
            errors.append(
                f"{label} must use a JSON Schema type (string, integer, number, boolean, array, object; "
                "use string for dates/timestamps)."
            )
        if "nullable" in parameter and type(parameter["nullable"]) is not bool:
            errors.append(f"{label} nullable must be boolean.")
        if parameter.get("required") is True and "default" in parameter:
            errors.append(f"{label} is required; omit default.")
    return errors


@function_tool
async def save_draft_items(ctx: RunContextWrapper, section: Literal["entities", "tools"], items_json: str) -> str:
    """Save a JSON array of complete, named Draft entries. Repeat a name to correct its definition."""
    try:
        entries = json.loads(items_json)
    except ValueError as exc:
        return f"Invalid JSON array: {exc}"
    if not isinstance(entries, list) or not entries:
        return "Supply a nonempty JSON array."
    saved = {}
    tool_errors = []
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name.strip() or name in saved:
            return "Each entry in this batch needs a unique nonempty name. No changes saved."
        if section == "tools":
            tool_errors.extend(validate_sketch_tool_entry(entry))
        saved[name] = entry
    if tool_errors:
        return (
            "Invalid tool definition(s) — no changes saved:\n- "
            + "\n- ".join(tool_errors)
            + "\nFix and call save_draft_items again."
        )
    ctx.context.draft_parts[section].update(saved)
    return f"Saved {section}: {', '.join(saved)}"


@function_tool(timeout=10.0)
async def write_code(
    ctx: RunContextWrapper,
    code: Annotated[str, Field(description="The current text of the Python module. When working in stages, save the schema and class declarations first, then add methods with edit_code.")],
) -> str:
    """Save a syntactically valid Python module, replacing the file. Finish the implementation before submitting it."""
    guard = _over_budget(ctx, "write_code", "The implementation is already saved this round; make further changes with a targeted edit, or finalize your output.")
    if guard:
        return guard
    code = _normalize_newlines(code)
    try:
        check_syntax(code)
    except SyntaxError as e:
        return f"Not saved — the implementation has a syntax error: {e}. Fix it and call `write_code` again (a blocked save does not spend the budget)."
    code_path = _code_path(ctx)
    try:
        code_path.write_text(code, encoding="utf-8")
    except Exception as e:
        return f"Error saving implementation: {e}"
    return "Implementation saved; syntax is valid." + _record_call(ctx, "write_code")

@function_tool(strict_mode=False, is_enabled=lambda ctx, _agent: ctx.context.member_cases_used < ctx.context.config.member_case_limit)
async def run_member_case(ctx: RunContextWrapper, calls: list[dict], assertions: list[dict]) -> str:
    """Try the saved candidate from its opening state. Use 1–6 calls {tool,arguments} with runtime names like inventory_get_item
    and 1–6 checks {target:"result",call:0,path:["field"],equals:value}. Forward an earlier result with
    {"$result":0,"path":[]}. Returns the first discrepancy or the last public result. Stop testing when runs_left is zero."""
    from src.gen.env_gen.validation import try_member_case

    state = ctx.context
    if state.member_cases_used >= state.config.member_case_limit:
        return "This member's self-test budget is spent. Use the previous result and finish the implementation."
    # 先扣额度再执行，失败和同一轮并发调用也计入同一个成员的预算。
    state.member_cases_used += 1
    try:
        path = state.code_path
        result = await asyncio.to_thread(try_member_case, state.env_name, path, path.read_bytes(), calls, assertions)
    except Exception as exc:
        result = {"passed": False, "error": f"Self-test failed: {type(exc).__name__}: {exc}"}
    return json.dumps({"runs_left": state.config.member_case_limit - state.member_cases_used, **result},
                      ensure_ascii=False, default=str)[:1200]


@function_tool(timeout=10.0)
async def read_code(
    ctx: RunContextWrapper,
    offset: Annotated[int, Field(description="The line number to start reading from.", ge=1)] = 1,
    limit: Annotated[int, Field(description="Maximum number of lines to read.", ge=1, le=2000)] = 2000,
) -> str:
    """Read the saved implementation, each line prefixed with a display-only `NNNN: ` number.

    Use this ONLY when unsure of the file's exact current text before an `edit_code`.
    """
    guard = _over_budget(
        ctx, "read_code",
        "0 reads left this round — do NOT call read_code again. Proceed now from the code text "
        "already visible in this conversation (the saved file matches your last accepted write/edit).",
    )
    if guard:
        return guard
    code_path = _code_path(ctx)
    return _read_numbered(code_path, offset, limit, "No implementation has been saved yet — call `write_code` first.", "implementation") + _record_call(ctx, "read_code")


@function_tool(timeout=10.0, strict_mode=False)
async def edit_code(
    ctx: RunContextWrapper,
    edits: Annotated[List[Dict[str, Any]], Field(
        description="A non-empty list of exact-text replacements, applied atomically (all-or-nothing). "
                    "Each item: `old_code` (exact text to find, copied verbatim from the file, unique "
                    "unless replace_all), `new_code` (replacement), optional `replace_all` (bool, "
                    "default false). Do not prepend `NNNN: ` line-number markers to old_code."
    )],
) -> str:
    """Edit the saved implementation by exact-text replacement, all-or-nothing.
    Efficiently batch multiple fixes into a single tool call.

    Each `old_code` must match the current file verbatim; if any edit fails, nothing is written.
    - `old_code`: the exact text to find. Do not prepend `NNNN: ` line markers.
    - `new_code`: the replacement text or empty string to delete.
    - `replace_all` (optional, default false): replace every occurrence of `old_code`.
    """
    guard = _over_budget(ctx, "edit_code", "Batch all remaining fixes into fewer edits, or finalize your output.")
    if guard:
        return guard
    code_path = _code_path(ctx)
    changed, report = _apply_edits(code_path, edits, "No implementation has been saved yet. Please call `write_code` first to create it.", syntax_check=True)
    footer = _record_call(ctx, "edit_code")
    if not changed:
        report += " (This failed attempt still counted against your edit_code budget.)"
    return report + footer
