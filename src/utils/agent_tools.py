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



@function_tool(timeout=10.0)
async def write_code(
    ctx: RunContextWrapper,
    code: Annotated[str, Field(description="The complete clean Python implementation of database schema and tool class.")],
) -> str:
    """Write the environment implementation. Overwrite if the file already exist.
    The file path is automatically managed; provide only the implementation code.

    Args:
        code: The complete implementation code.
    """
    context = ctx.context
    temp_folder = context.config.temp_folder
    env_name = context.extra_info["env_name"]
    path = temp_folder / f"{env_name}_code.py"
    try:
        path.write_text(code, encoding="utf-8")
        return f"Implementation saved to {path}."
    except Exception as e:
        return f"Error saving implementation: {e}"


@function_tool(timeout=10.0)
async def inspect_code(
    ctx: RunContextWrapper,
    query: Annotated[str, Field(description="Exact keyword, class name, function name, or code fragment to search for.")],
    before: Annotated[int, Field(description="Number of context lines before each match.", ge=0, le=80)] = 20,
    after: Annotated[int, Field(description="Number of context lines after each match.", ge=0, le=80)] = 20,
    max_matches: Annotated[int, Field(description="Maximum number of matches to return.", ge=1, le=20)] = 5,
) -> str:
    """Inspect local implementation code around exact query matches.

    Args:
        query: Exact text to search for.
        before: Number of context lines before each match.
        after: Number of context lines after each match.
        max_matches: Maximum number of matches to return.

    Returns:
        Matching code snippets with line numbers, or an error message.
    """
    context = ctx.context
    temp_folder = context.config.temp_folder
    env_name = context.extra_info["env_name"]
    path = temp_folder / f"{env_name}_code.py"

    if not path.exists():
        return f"Error: implementation file not found at {path}. Call `write_code` first."

    query = query.strip()
    if not query:
        return "Error: query must not be empty."

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception as e:
        return f"Error reading implementation: {e}"

    match_lines = [idx for idx, line in enumerate(lines) if query in line]
    if not match_lines:
        return f"No matches found for query: {query!r}"

    total_matches = len(match_lines)
    selected = match_lines[:max_matches]
    windows: list[tuple[int, int]] = []
    for idx in selected:
        start = max(0, idx - before)
        end = min(len(lines), idx + after + 1)
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))

    header = f"Found {total_matches} match(es) for {query!r} in {path}."
    if total_matches > max_matches:
        header += f" Showing first {max_matches}; narrow the query for a more precise edit."

    chunks = [header]
    for start, end in windows:
        snippet = "\n".join(
            f"{lineno:04d}: {lines[lineno - 1]}"
            for lineno in range(start + 1, end + 1)
        )
        chunks.append(f"<snippet lines=\"{start + 1}-{end}\">\n{snippet}\n</snippet>")

    return "\n\n".join(chunks)


@function_tool(timeout=10.0, strict_mode=False)
async def edit_code(
    ctx: RunContextWrapper,
    edits: Annotated[List[Dict[str, str]], Field(
        description="List of exact replacements. Each item must contain `old_code` and `new_code` strings."
    )],
) -> str:
    """Apply exact local replacements to the implementation code.

    Args:
        edits: Exact replacement operations, each with old_code and new_code.

    Returns:
        A compact replacement report, or an error message if no file was changed.
    """
    context = ctx.context
    temp_folder = context.config.temp_folder
    env_name = context.extra_info["env_name"]
    path = temp_folder / f"{env_name}_code.py"

    if not path.exists():
        return f"Error: implementation file not found at {path}. Call `write_code` first."

    if not isinstance(edits, list) or not edits:
        return "Error: edits must be a non-empty list."

    try:
        code = path.read_text(encoding="utf-8")
    except Exception as e:
        return f"Error reading implementation: {e}"

    planned: list[dict[str, Any]] = []
    for idx, edit in enumerate(edits, 1):
        if not isinstance(edit, dict):
            return f"Error: edit {idx} must be an object with old_code and new_code."

        old_code = edit.get("old_code")
        new_code = edit.get("new_code")
        if not isinstance(old_code, str) or not old_code:
            return f"Error: edit {idx} has empty or invalid old_code."
        if not isinstance(new_code, str):
            return f"Error: edit {idx} has invalid new_code."
        if any(
            len(line) >= 6 and line[:4].isdigit() and line[4:6] == ": "
            for line in old_code.splitlines()
        ):
            return (
                f"Error: edit {idx} old_code appears to include inspect_code line-number "
                "prefixes. Remove prefixes like `0001: ` and retry. No changes were written."
            )

        count = code.count(old_code)
        if count == 0:
            return f"Error: edit {idx} old_code was not found. No changes were written."
        if count > 1:
            return f"Error: edit {idx} old_code matched {count} locations. No changes were written."

        start = code.find(old_code)
        end = start + len(old_code)
        planned.append({
            "index": idx,
            "old_code": old_code,
            "new_code": new_code,
            "start": start,
            "end": end,
        })

    planned.sort(key=lambda item: item["start"])
    for prev, current in zip(planned, planned[1:]):
        if current["start"] < prev["end"]:
            return (
                f"Error: edits {prev['index']} and {current['index']} overlap. "
                "No changes were written."
            )

    new_parts: list[str] = []
    cursor = 0
    report_lines = []
    for item in planned:
        new_parts.append(code[cursor:item["start"]])
        new_parts.append(item["new_code"])
        cursor = item["end"]

        start_line = code.count("\n", 0, item["start"]) + 1
        end_line = code.count("\n", 0, item["end"]) + 1
        old_line_count = item["old_code"].count("\n") + 1
        new_line_count = item["new_code"].count("\n") + 1 if item["new_code"] else 0
        report_lines.append(
            f"edit {item['index']}: replaced lines {start_line}-{end_line} "
            f"({old_line_count} old line(s) -> {new_line_count} new line(s))"
        )

    new_parts.append(code[cursor:])
    new_code = "".join(new_parts)

    try:
        path.write_text(new_code, encoding="utf-8")
    except Exception as e:
        return f"Error writing implementation: {e}"

    return f"Applied {len(planned)} exact edit(s) to {path}.\n" + "\n".join(report_lines)


@function_tool(timeout=10.0)
async def write_test(
    ctx: RunContextWrapper,
    code: Annotated[str, Field(description="The test Python script for testing the implemented code.")],
) -> str:
    """Write the test script to test the environment implementation. Overwrite if the file already exist.
    The file path is automatically managed; provide only the test code.

    Args:
        code: The complete test code.
    """
    context = ctx.context
    temp_folder = context.config.temp_folder
    env_name = context.extra_info["env_name"]
    path = temp_folder / f"{env_name}_test.py"
    try:
        path.write_text(code, encoding="utf-8")
        return f"Test script saved to {path}. You may now call `execute_test` to run it."
    except Exception as e:
        return f"Error saving test script: {e}"


@function_tool(timeout=60.0)
async def execute_test(ctx: RunContextWrapper) -> str:
    """Run the implementation together with its test script and capture the output.
    Automatically concat codes generated by `write_code` and `write_test` and then execute.
    """
    context = ctx.context
    temp_folder = context.config.temp_folder
    env_name = context.extra_info["env_name"]
    code_path = temp_folder / f"{env_name}_code.py"
    test_path = temp_folder / f"{env_name}_test.py"
    if not code_path.exists():
        return f'<execution>\nError: No implementation found. Call `write_code` first.\n</execution>'
    if not test_path.exists():
        return f'<execution>\nError: No test script found. Call `write_test` first.\n</execution>'

    code = code_path.read_text(encoding="utf-8")
    test_code = test_path.read_text(encoding="utf-8")
    combined_code = f"{code}\n\n{test_code}\n"

    # Run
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
