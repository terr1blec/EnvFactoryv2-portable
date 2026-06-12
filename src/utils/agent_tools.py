"""OpenAI Agent SDK tools for file operations, skills, and web search."""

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

SKILLS_DIR = Path("skills/")

# ═══════════════════════════════════════════════════════════════════════════
# AnySearch API Helpers
# ═══════════════════════════════════════════════════════════════════════════

ANYSEARCH_API_BASE = "https://api.anysearch.com"
ANYSEARCH_API_KEY = os.environ.get("ANYSEARCH_API_KEY")


def _build_headers() -> dict:
    headers = {"Content-Type": "application/json"}
    if ANYSEARCH_API_KEY:
        headers["Authorization"] = f"Bearer {ANYSEARCH_API_KEY}"
    return headers


def _call_api(tool_name: str, arguments: dict) -> str:
    url = f"{ANYSEARCH_API_BASE}/mcp"
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    resp = requests.post(url, json=payload, headers=_build_headers(), timeout=30)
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
        snippet = result.get("snippet", "No description")
        url = result.get("url", "")
        formatted.append(f"{i}. {title}\n   {snippet}\n   URL: {url}")
    return f"Found {len(results)} results for '{query}':\n\n" + "\n\n".join(formatted)


def _check_error(data: dict) -> str | None:
    code = data.get("code", 0)
    if code != 0:
        return f"API Error ({code}): {data.get('message', 'Unknown error')}"
    return None


# ═══════════════════════════════════════════════════════════════════════════
# Skill Helpers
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


# ═══════════════════════════════════════════════════════════════════════════
# File Tools
# ═══════════════════════════════════════════════════════════════════════════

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
# Skill Tools
# ═══════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════
# AnySearch Tools
# ═══════════════════════════════════════════════════════════════════════════

@function_tool(timeout=20.0, strict_mode=False)
async def search(
    query: Annotated[str, Field(description="Search query")],
    max_results: Annotated[int, Field(description="Max number of results to return (1-100)", ge=1, le=100)] = 10,
    domain: Annotated[Optional[str], Field(
        description=f"Vertical domain filter. Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    sub_domain: Annotated[Optional[str], Field(
        description="Sub-domain routing key (e.g. 'finance.quote'). Run get_sub_domains first."
    )] = None,
    sub_domain_params: Annotated[Optional[Dict[str, Any]], Field(
        description="Sub-domain parameters (e.g. {'ticker': 'AAPL'}). Schema depends on sub_domain, see get_sub_domains output."
    )] = None,
) -> str:
    """Search the web using AnySearch. Supports general and vertical domain search.

    For vertical search, call get_sub_domains first to discover the correct
    sub_domain and required parameters.
    """
    arguments: dict = {"query": query, "max_results": max_results}
    if domain:
        arguments["domain"] = domain
    if sub_domain:
        arguments["sub_domain"] = sub_domain
    if sub_domain_params:
        arguments["sub_domain_params"] = sub_domain_params

    try:
        raw = _call_api("search", arguments)
        data = json.loads(raw)
        if err := _check_error(data):
            return err
        results = data.get("data", {}).get("results", [])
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
        description="1-5 query objects, each with 'query' key and optional domain/sub_domain/sub_domain_params/max_results"
    )],
    domain: Annotated[Optional[str], Field(
        description=f"Shared domain injected into all queries. Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    sub_domain: Annotated[Optional[str], Field(
        description="Shared sub_domain injected into all queries"
    )] = None,
    sub_domain_params: Annotated[Optional[Dict[str, Any]], Field(
        description="Shared sub_domain_params injected into all queries"
    )] = None,
) -> str:
    """Execute 1-5 search queries in parallel using AnySearch batch search.

    Each query object supports: query (required), domain, sub_domain,
    sub_domain_params, max_results. Per-query fields override shared params.
    """
    if len(queries) < 1 or len(queries) > 5:
        return "Error: batch_search requires 1-5 queries"

    for item in queries:
        if domain and not item.get("domain"):
            item["domain"] = domain
        if sub_domain and not item.get("sub_domain"):
            item["sub_domain"] = sub_domain
        if sub_domain_params and not item.get("sub_domain_params"):
            item["sub_domain_params"] = sub_domain_params

    try:
        raw = _call_api("batch_search", {"queries": queries})
        data = json.loads(raw)
        if err := _check_error(data):
            return err
        results = data.get("data", {}).get("results", [])
        return _format_search_results(results, "batch search")
    except json.JSONDecodeError:
        return raw
    except requests.exceptions.HTTPError as e:
        return f"Batch search failed: HTTP {e.response.status_code}"
    except Exception as e:
        return f"Batch search failed: {e}"


@function_tool(timeout=20.0)
async def extract(
    url: Annotated[str, Field(description="URL to extract content from (http/https)")],
) -> str:
    """Extract full page content from a URL using AnySearch. Returns markdown.

    Use when search snippets are insufficient or you need full page content.
    Only HTML pages are supported (not PDFs, images, etc.).
    """
    try:
        raw = _call_api("extract", {"url": url})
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
        description=f"Single domain to query. Available: {', '.join(AVAILABLE_DOMAINS)}"
    )] = None,
    domains: Annotated[List[str], Field(
        description="Batch query multiple domains (max 5). Pass empty list if using single domain."
    )] = [],
) -> str:
    """List available sub-domains, query formats, and parameter schemas for vertical domains.

    MUST be called before vertical search to obtain the correct sub_domain value,
    query format, and required parameters.
    """
    if not domain and not domains:
        return "Error: provide either 'domain' or 'domains'"

    arguments: dict = {}
    if domains:
        arguments["domains"] = domains[:5]
    elif domain:
        arguments["domain"] = domain

    try:
        raw = _call_api("get_sub_domains", arguments)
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
