"""Agents tools based on the OpenAI Agent SDK. Refer to https://openai.github.io/openai-agents-python/tools/"""

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional

import requests
from agents import function_tool
from ddgs import DDGS
from dotenv import load_dotenv
from pydantic import Field

from src.utils.mapping import AVAILABLE_DOMAINS

load_dotenv()

ANYSEARCH_API_BASE = "https://api.anysearch.com"
ANYSEARCH_API_KEY = os.environ.get("ANYSEARCH_API_KEY")
SKILLS_DIR = Path("skills/")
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
    domain: Annotated[Optional[str], Field(
        description="Filter by a single domain. Mutually exclusive with domains array. "
                    f"Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    domains: Annotated[Optional[List[str]], Field(
        description="Batch query for multiple domains in a single call (max 5). Takes priority over domain. "
                    "Each item must be a valid domain value."
    )] = None,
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
# File Tools
# ═══════════════════════════════════════════════════════════════════════════

def _parse_skill_md(filepath: Path) -> dict[str, str]:
    """Parse a SKILL.md file, extracting frontmatter (name, description) and body."""
    content = filepath.read_text(encoding="utf-8")
    name, description, body = "", "", content

    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            frontmatter = parts[1].strip()
            body = parts[2].strip()
            for line in frontmatter.splitlines():
                if line.startswith("name:"):
                    name = line.split(":", 1)[1].strip()
                elif line.startswith("description:"):
                    description = line.split(":", 1)[1].strip()

    return {"name": name, "description": description, "body": body}


def load_skills(skills: list[str] | None = None) -> str:
    """List available skills with their names, descriptions, and locations.

    Returns available_skills in XML format matching the system prompt structure.
    """
    results = []
    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        if not skill_dir.is_dir():
            continue
        if skills is not None and skill_dir.name not in skills:
            continue
        skill_md = skill_dir / "SKILL.md"
        if skill_md.exists():
            info = _parse_skill_md(skill_md)
            results.append(
                f'  <skill>\n'
                f'    <name>{skill_dir.name}</name>\n'
                f'    <description>{info["description"]}</description>\n'
                f'    <location>file:///{skill_md}</location>\n'
                f'  </skill>'
            )

    if not results:
        return "No skills found."

    return '<available_skills>\n' + "\n".join(results) + '\n</available_skills>'


@function_tool(timeout=10.0)
async def read_skills(
    skills: Annotated[list[str], Field(description="List of skill names to read.")],
) -> str:
    """Read the full content of one or more skills.

    Args:
        skills: List of skill names to read.
    """
    results = []
    for skill_name in skills:
        skill_dir = SKILLS_DIR / skill_name
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            results.append(f'<skill_content name="{skill_name}">\nSkill not found.\n</skill_content>')
            continue

        info = _parse_skill_md(skill_md)
        name = info["name"] or skill_name
        description = info["description"]

        parts = [f'<skill_content name="{name}">']
        if description:
            parts.append(description)
        parts.append(info["body"])
        parts.append("</skill_content>")

        results.append("\n".join(parts))

    return "\n\n".join(results)


@function_tool(timeout=10.0)
async def read_files(
    file_paths: Annotated[list[str], Field(description="List of file paths to read")],
) -> str:
    """Read the content of one or more files.

    Args:
        file_paths: List of absolute or relative paths of files to read.
    """
    results = []
    for file_path in file_paths:
        path = Path(file_path)
        if not path.exists():
            results.append(f'<file path="{file_path}">\nError: File not found\n</file>')
        elif not path.is_file():
            results.append(f'<file path="{file_path}">\nError: Path is not a file\n</file>')
        else:
            try:
                content = path.read_text(encoding="utf-8")
                results.append(f'<file path="{file_path}">\n{content}\n</file>')
            except Exception as e:
                results.append(f'<file path="{file_path}">\nError: {e}\n</file>')

    return "\n\n".join(results)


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


@function_tool(timeout=30.0)
async def read_url(
    url: Annotated[str, Field(description="URL to fetch and read.")],
) -> str:
    """Fetch and read the content of a URL as clean markdown using Defuddle.

    Args:
        url: URL to fetch and read.
    """
    try:
        result = subprocess.run(
            ["defuddle", "parse", url, "--md"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            content = result.stdout.strip()
            return f'<url href="{url}">\n{content}\n</url>'
        else:
            error = result.stderr.strip() or "Unknown error"
            return f'<url href="{url}">\nError: {error}\n</url>'
    except Exception as e:
        return f'<url href="{url}">\nError: {e}\n</url>'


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
