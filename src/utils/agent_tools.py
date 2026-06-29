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
        # Run the blocking subprocess off the event loop so tools can run concurrently.
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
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
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, str(path)],
            capture_output=True,
            text=True,
        )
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
        return f"Test script saved to {path}."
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
        result = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, "-"],
            input=combined_code,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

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