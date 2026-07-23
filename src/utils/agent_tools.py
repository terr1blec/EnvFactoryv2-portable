"""Agents tools based on the OpenAI Agent SDK. Refer to https://openai.github.io/openai-agents-python/tools/"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional

import requests
from agents import function_tool, RunContextWrapper
from ddgs import DDGS
from dotenv import load_dotenv
from pydantic import Field

from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.code import check_syntax

load_dotenv()

ANYSEARCH_API_BASE = "https://api.anysearch.com"
ANYSEARCH_API_KEY = os.environ.get("ANYSEARCH_API_KEY")
SKETCHES_DIR = Path("envs/sketches")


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
    for item in content:
        if item.get("type") == "text":
            return item.get("text", "")
    return json.dumps(result, indent=2, ensure_ascii=False)

def _format_search_results(results: list, query: str) -> str:
    if not results:
        return f"No results found for: '{query}'"
    formatted = []
    for i, result in enumerate(results, 1):
        title = result.get("title", "No title")
        snippet = result.get("snippet") or result.get("description") or "No description"
        url = result.get("url") or result.get("link") or result.get("href") or ""
        formatted.append(f"{i}. {title}\n   {snippet}\n   URL: {url}")
    return f"Found {len(results)} results for '{query}':\n\n" + "\n\n".join(formatted)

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
        data = json.loads(raw)
        if err := _check_error(data):
            return err
        results = data.get("data", {}).get("results", [])
        if not results:
            return raw  # Don't hide payload on response-shape drift.
        return _format_search_results(results, query)
    except json.JSONDecodeError:
        return raw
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
        data = json.loads(raw)
        if err := _check_error(data):
            return err
        results = data.get("data", {}).get("results", [])
        if not results:
            return raw  # Don't hide payload on response-shape drift.
        return _format_search_results(results, "batch search")
    except json.JSONDecodeError:
        return raw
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
    question. Fetches the URL and returns its full content as clean Markdown.

    Constraints: url must start with http:// or https://; only HTML pages are supported (PDF/binary files return an
    error); content is truncated at 50,000 characters.
    """
    try:
        raw = await _call_api("extract", {"url": url}, timeout=15.0)
        try:
            data = json.loads(raw)
            if err := _check_error(data):
                return err
            content = data.get("data", {}).get("content", "")
            if content:
                return content
        except json.JSONDecodeError:
            pass
        return raw
    except requests.exceptions.HTTPError as e:
        return f"Extract failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Extract failed for '{url}': {e}"

@function_tool(timeout=10.0, strict_mode=False)
async def get_sub_domains(
    domain: Annotated[str, Field(
        description="Filter by a single domain. Mutually exclusive with domains array. "
                    f"Available: {', '.join(AVAILABLE_DOMAINS)}"
    )],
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

get_sub_domains.params_json_schema.setdefault("required", [])

# ═══════════════════════════════════════════════════════════════════════════
# Environment Sketch Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=10.0)
async def read_sketch(
    sketch_names: Annotated[list[str], Field(description="List of environment names.")],
) -> str:
    """Read the full sketch of one or more existing environments.

    Args:
        sketch_names: Environment names.
    """
    results = []
    for name in sketch_names:
        path = SKETCHES_DIR / f"{name}.json"
        if not path.exists():
            results.append(f'<sketch name="{name}">\nError: Sketch not found\n</sketch>')
            continue
        try:
            content = path.read_text(encoding="utf-8")
            results.append(f'<sketch name="{name}">\n{content}\n</sketch>')
        except Exception as e:
            results.append(f'<sketch name="{name}">\nError: {e}\n</sketch>')

    return "\n\n".join(results)

# ═══════════════════════════════════════════════════════════════════════════
# File I/O Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=10.0)
async def read_file(
    file_path: Annotated[str, Field(description="Path to the file to read.")],
) -> str:
    """Read the content of a file.

    Args:
        file_path: Absolute or relative path of the file to read.
    """
    path = Path(file_path)
    if not path.exists():
        return f"Error: File not found: {file_path}"
    if not path.is_file():
        return f"Error: Path is not a file: {file_path}"
    try:
        content = path.read_text(encoding="utf-8")
        return content
    except Exception as e:
        return f"Error reading {file_path}: {e}"

@function_tool(timeout=10.0)
async def write_file(
    file_path: Annotated[str, Field(description="Path to write to.")],
    content: Annotated[str, Field(description="Content to write to.")],
) -> str:
    """Write content to a file. Creates the file if it doesn't exist, overwrites if it does.

    Args:
        file_path: Absolute or relative path of the file to write.
        content: The content to write.
    """
    try:
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Successfully wrote to {file_path}"
    except Exception as e:
        return f"Error writing to {file_path}: {e}"

# ═══════════════════════════════════════════════════════════════════════════
# Web Search Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=10.0)
async def ddgs_search(
    query: Annotated[str, Field(description="The search query")],
    max_results: Annotated[int, Field(description="Maximum number of results to return", ge=1, le=10)] = 3,
) -> str:
    """Search the web using DuckDuckGo.

    Args:
        query: The search query.
        max_results: Maximum number of search results to return (default 3).
    """
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))

            if not results:
                return f"No results found for: '{query}'"

            formatted = []
            for i, result in enumerate(results, 1):
                title = result.get("title", "No title")
                body = result.get("body", "No description")
                href = result.get("href", "")
                formatted.append(f"{i}. {title}\n   {body}\n   URL: {href}")

            return f"Found {len(results)} results for '{query}':\n\n" + "\n\n".join(formatted)

    except Exception as e:
        return f"Search failed for '{query}': {e}"

# ═══════════════════════════════════════════════════════════════════════════
# Code Execution Tools
# ═══════════════════════════════════════════════════════════════════════════

# Force child Python processes to emit UTF-8 on stdio
_SUBPROCESS_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}

async def _run_python(cmd: List[str], stdin: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run a Python child process off the event loop and capture its output.

    Child stdio is pinned to UTF-8 and decoded with `errors="replace"`, so output
    is consistent and a stray non-UTF-8 byte can never crash a reader thread —
    identical behavior on Windows, macOS, and Linux.
    """
    return await asyncio.to_thread(
        subprocess.run,
        cmd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_SUBPROCESS_ENV,
    )

@function_tool(timeout=60.0)
async def execute_python(
    code: Annotated[str, Field(description="The Python source code to execute.")],
) -> str:
    """Execute Python code in an isolated subprocess and return its output.
    The code runs in a fresh Python interpreter, so it cannot read or mutate the agent's own process state.
    Standard output, standard error, and the process exit code are captured and returned.
    Use this to run scripts, check computations, or validate code.
    """
    try:
        result = await _run_python([sys.executable, "-c", code])
    except Exception as e:
        return f'<execution>\nError: {e}\n</execution>'

    stdout = result.stdout.strip() or "(no standard output)"
    stderr = result.stderr.strip() or "(no standard error)"
    return (
        f'<execution exit_code="{result.returncode}">\n'
        f'<stdout>\n{stdout}\n</stdout>\n'
        f'<stderr>\n{stderr}\n</stderr>\n'
        f'</execution>'
    )

@function_tool(timeout=60.0)
async def execute_python_file(
    file_path: Annotated[str, Field(description="Path to the Python file to execute.")],
) -> str:
    """Execute a Python file in an isolated subprocess and return its output.

    Args:
        file_path: Absolute or relative path of the Python file to execute.
    """
    path = Path(file_path)
    if not path.exists():
        return f'<execution>\nError: File not found: {file_path}\n</execution>'
    if not path.is_file():
        return f'<execution>\nError: Path is not a file: {file_path}\n</execution>'

    try:
        result = await _run_python([sys.executable, str(path)])
    except Exception as e:
        return f'<execution>\nError: {e}\n</execution>'

    stdout = result.stdout.strip() or "(no standard output)"
    stderr = result.stderr.strip() or "(no standard error)"
    return (
        f'<execution exit_code="{result.returncode}">\n'
        f'<stdout>\n{stdout}\n</stdout>\n'
        f'<stderr>\n{stderr}\n</stderr>\n'
        f'</execution>'
    )

# ═══════════════════════════════════════════════════════════════════════════
# Agent Helper Tools
# ═══════════════════════════════════════════════════════════════════════════

_TOOL_BUDGET = {
    "write_code": 1,
    "edit_code": 5,
    "read_code": 3,
    "read_test": 3,
    "write_test": 1,
    "edit_test": 4,
}

def _env_paths(ctx: RunContextWrapper) -> tuple[Path, Path]:
    """Resolve the (code, test) file paths for the env under construction."""
    context = ctx.context
    return (
        context.config.temp_folder / f"{context.env_name}_code.py",
        context.config.temp_folder / f"{context.env_name}_test.py",
    )

def _over_budget(ctx: RunContextWrapper, tool: str, guidance: str) -> Optional[str]:
    """Return a refusal message if `tool`'s per-round budget is spent, else None (never records the call itself)."""
    limit = _TOOL_BUDGET.get(tool)
    if limit is None:
        return None
    used = ctx.context.tool_calls.get(tool, 0)
    if used >= limit:
        return f"The budget for {tool} has been reached. {guidance}"
    return None

# Tool budgets shown together in the footer, keyed by agent family.
_BUDGET_GROUPS = {
    "code": ["read_code", "write_code", "edit_code"],
    "test": ["read_test", "write_test", "edit_test"],
}

def _record_call(ctx: RunContextWrapper, tool: str) -> str:
    """Count one use of `tool` and return the caller family's `[Budget]: name: left/limit, ...` footer."""
    counts = ctx.context.tool_calls
    counts[tool] = counts.get(tool, 0) + 1
    if tool not in _TOOL_BUDGET:
        return ""
    group = _BUDGET_GROUPS["test"] if tool.endswith("_test") else _BUDGET_GROUPS["code"]
    remaining = ", ".join(
        f"{name}: {max(0, _TOOL_BUDGET[name] - counts.get(name, 0))}/{_TOOL_BUDGET[name]}"
        for name in group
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

async def _run_combined_test(code_path: Path, test_path: Path) -> str:
    """Concatenate implementation + test, run in a subprocess, and format the output."""
    if not code_path.exists():
        return '<execution>\nError: No implementation is available to test.\n</execution>'
    if not test_path.exists():
        return '<execution>\nError: No test script has been saved yet.\n</execution>'

    code = code_path.read_text(encoding="utf-8")
    test_code = test_path.read_text(encoding="utf-8")
    combined_code = f"{code}\n\n{test_code}\n"
    try:
        result = await _run_python([sys.executable, "-"], stdin=combined_code)
    except Exception as e:
        return f'<execution>\nError: {e}\n</execution>'

    stdout = result.stdout.strip() or "(no standard output)"
    stderr = result.stderr.strip() or "(no standard error)"
    return (
        f'<execution exit_code="{result.returncode}">\n'
        f'<stdout>\n{stdout}\n</stdout>\n'
        f'<stderr>\n{stderr}\n</stderr>\n'
        f'</execution>'
    )

# ═══════════════════════════════════════════════════════════════════════════
# Code Agent Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=10.0)
async def write_code(
    ctx: RunContextWrapper,
    code: Annotated[str, Field(description="The complete Python implementation — the database schema and the tool class — as one self-contained module.")],
) -> str:
    """Write and save the complete Python implementation, replacing any previous version."""
    guard = _over_budget(ctx, "write_code", "The implementation is already saved this round; make further changes with a targeted edit, or finalize your output.")
    if guard:
        return guard
    code = _normalize_newlines(code)
    try:
        check_syntax(code)
    except SyntaxError as e:
        return f"Not saved — the implementation has a syntax error: {e}. Fix it and call `write_code` again (a blocked save does not spend the budget)."
    code_path, _ = _env_paths(ctx)
    try:
        code_path.write_text(code, encoding="utf-8")
    except Exception as e:
        return f"Error saving implementation: {e}"
    return "Implementation saved; syntax is valid." + _record_call(ctx, "write_code")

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
    code_path, _ = _env_paths(ctx)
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
    code_path, _ = _env_paths(ctx)
    changed, report = _apply_edits(code_path, edits, "No implementation has been saved yet. Please call `write_code` first to create it.", syntax_check=True)
    footer = _record_call(ctx, "edit_code")
    if not changed:
        report += " (This failed attempt still counted against your edit_code budget.)"
    return report + footer

# ═══════════════════════════════════════════════════════════════════════════
# Test Agent Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=10.0)
async def read_test(
    ctx: RunContextWrapper,
    offset: Annotated[int, Field(description="1-based line number to start reading from.", ge=1)] = 1,
    limit: Annotated[int, Field(description="Maximum number of lines to read.", ge=1, le=2000)] = 2000,
) -> str:
    """Read the saved test script, each line prefixed with a display-only `NNNN: ` number.

    Use this when unsure of the script's exact current text before an `edit_test`; never include
    the prefixes in `old_code`. Reads are budgeted per round, so prefer text already visible in
    the conversation.
    """
    guard = _over_budget(ctx, "read_test", "Work from what you have already seen, or finalize your output.")
    if guard:
        return guard
    _, test_path = _env_paths(ctx)
    return _read_numbered(test_path, offset, limit, "No test script has been saved yet.", "test script") + _record_call(ctx, "read_test")

@function_tool(timeout=60.0)
async def write_test(
    ctx: RunContextWrapper,
    code: Annotated[str, Field(description="The complete test script, as one self-contained block.")],
) -> str:
    """Save the complete test script, replacing any previous version, then run it.

    The script executes combined with the implementation under test — reference `TOOL_CLASS`,
    `DATABASE_SCHEMA`, and the model classes directly, no imports needed — and the run output is
    returned. Usable once per round — write the full script here, then refine with `edit_test`.
    """
    guard = _over_budget(ctx, "write_test", "The test script is already saved this round; refine it with a targeted edit, or finalize your output.")
    if guard:
        return guard
    code_path, test_path = _env_paths(ctx)
    try:
        test_path.write_text(_normalize_newlines(code), encoding="utf-8")
    except Exception as e:
        return f"Error saving test script: {e}"

    footer = _record_call(ctx, "write_test")
    execution = await _run_combined_test(code_path, test_path)
    return f"Test script saved and executed against the implementation:\n{execution}{footer}"

@function_tool(timeout=60.0, strict_mode=False)
async def edit_test(
    ctx: RunContextWrapper,
    edits: Annotated[List[Dict[str, Any]], Field(
        description="A non-empty list of exact-text replacements, applied atomically (all-or-nothing). "
                    "Each item: `old_code` (exact text to find, copied verbatim from the script, unique "
                    "unless replace_all), `new_code` (replacement), optional `replace_all` (bool, "
                    "default false). Do not prepend `NNNN: ` line-number markers to old_code."
    )],
) -> str:
    """Edit the test script by exact-text replacement, all-or-nothing, then re-run it.

    Each `old_code` must match the current script verbatim; if any edit fails, nothing is written
    and the script is not re-run. Only successful calls spend budget, but a failed match wastes a
    turn — copy `old_code` exactly from the current script.
    """
    guard = _over_budget(ctx, "edit_test", "Finalize your validation output.")
    if guard:
        return guard
    code_path, test_path = _env_paths(ctx)
    changed, report = _apply_edits(test_path, edits, "No test script has been saved yet — call `write_test` first to create it.", read_tool="read_test")
    if not changed:
        return report

    footer = _record_call(ctx, "edit_test")
    execution = await _run_combined_test(code_path, test_path)
    return f"{report}\nRe-executed against the implementation:\n{execution}{footer}"
