"""Search excerpts stay bounded without discarding independently discovered sources."""

import asyncio
import json

from agents.tool_context import ToolContext
import pytest

from src.utils import agent_tools


@pytest.mark.parametrize("tool,arguments,prefix", [
    (agent_tools.search, {"query": "tutorial"}, ""),
    (agent_tools.batch_search, {"queries": [{"query": "tutorial"}]}, "## Query 1: tutorial\n\n"),
])
def test_numbered_page_sections_do_not_become_separate_search_results(monkeypatch, tool, arguments, prefix):
    page = "".join(
        f"### {section}. Tutorial step {section}\n" + "instruction " * 300 + "\n"
        for section in range(1, 21)
    )
    raw = (
        prefix + "## Search Results (2 results, 1ms)\n\n"
        "### 1. Tutorial\n- **URL**: https://example.com/tutorial\n" + page
        + "\n### 2. Follow-up\n\n- **URL**: https://example.com/follow-up\nA short independent source.\n"
    )

    result = _invoke_web_tool(monkeypatch, tool, raw, arguments)

    assert "https://example.com/tutorial" in result
    assert "https://example.com/follow-up" in result
    assert "A short independent source." in result
    assert result.count("[Truncated: search excerpt") == 1
    assert len(result) < 2000
    if prefix:
        assert result.startswith(prefix)


def _invoke_web_tool(monkeypatch, tool, response, arguments):
    async def call_api(*_args, **_kwargs):
        return response

    monkeypatch.setattr(agent_tools, "_call_api", call_api)
    encoded = json.dumps(arguments)
    context = ToolContext(context=None, tool_name=tool.name, tool_call_id="web-test", tool_arguments=encoded)
    return asyncio.run(tool.on_invoke_tool(context, encoded))


def test_markdown_batch_preserves_later_queries_and_all_source_urls(monkeypatch):
    parts = []
    for query in range(1, 4):
        parts.append(f"## Query {query}: query {query}\n\n## Search Results (2 results, 123ms)\n\n")
        for result in range(1, 3):
            parts.append(
                f"### {result}. 标题 {query}.{result}\n"
                f"- **URL**: https://example.com/{query}/{result}\n- " + "page text " * 5000 + "\n\n"
            )
    raw = "".join(parts) + "## Query 4: failed query\n\nError: provider timed out\n\n```yaml\nrequest_id: request-123\n```\n"
    result = _invoke_web_tool(monkeypatch, agent_tools.batch_search, raw, {"queries": [{"query": "q"}]})
    assert len(result) < 10000
    assert result.count("[Truncated: search excerpt") == 6
    assert "extract(URL)" in result and "request_id: request-123" in result
    assert "## Query 4: failed query\n\nError: provider timed out" in result
    for query in range(1, 4):
        assert f"## Query {query}: query {query}" in result
        for hit in range(1, 3):
            assert f"标题 {query}.{hit}" in result
            assert f"https://example.com/{query}/{hit}" in result


def test_structured_search_compacts_snippets_but_keeps_every_source(monkeypatch):
    payload = {"code": 0, "data": {"results": [
        {"title": "First", "snippet": "detail " * 10000, "url": "https://example.com/first"},
        {"title": "Second", "description": "short", "link": "https://example.com/second"},
    ]}}
    result = _invoke_web_tool(monkeypatch, agent_tools.search, json.dumps(payload), {"query": "records"})
    assert len(result) < 2000
    assert "First" in result and "Second" in result
    assert "https://example.com/first" in result and "https://example.com/second" in result
    assert "Truncated: search excerpt" in result


@pytest.mark.parametrize("tool,arguments", [
    (agent_tools.search, {"query": "q"}),
    (agent_tools.batch_search, {"queries": [{"query": "q"}]}),
])
def test_unknown_search_shape_is_an_explicit_preview(monkeypatch, tool, arguments):
    raw = json.dumps({"changed_schema": "diagnostic " * 2000})
    result = _invoke_web_tool(monkeypatch, tool, raw, arguments)
    assert "changed_schema" in result
    assert len(result) < 12200


def test_top_level_results_and_changed_row_shape_remain_readable(monkeypatch):
    raw = json.dumps({"results": [{"title": "Reference", "url": "https://example.com", "content": "Excerpt"}]})
    result = _invoke_web_tool(monkeypatch, agent_tools.search, raw, {"query": "q"})
    assert "Reference" in result and "Excerpt" in result and "https://example.com" in result
    changed = '{"data":{"results":["unexpected result shape"]}}'
    assert _invoke_web_tool(monkeypatch, agent_tools.search, changed, {"query": "q"}) == changed


@pytest.mark.parametrize("nested", [False, True])
def test_extract_recognizes_top_level_and_nested_content(monkeypatch, nested):
    content = "API example\n" * 6000
    payload = {"url": "https://example.com/doc", "title": "Reference", "content": content}
    if nested:
        payload = {"code": 0, "data": payload}
    result = _invoke_web_tool(monkeypatch, agent_tools.extract, json.dumps(payload), {"url": "https://example.com/doc"})
    assert "https://example.com/doc" in result and "API example" in result
    assert '"content"' not in result
    assert result.count("[Truncated:") == 1
    assert len(result) < 50200


def test_plaintext_extract_is_bounded_without_claiming_to_be_complete(monkeypatch):
    result = _invoke_web_tool(monkeypatch, agent_tools.extract, "full page " * 10000, {"url": "https://example.com/page"})
    assert "https://example.com/page" in result and "full page" in result
    assert "[Truncated:" in result
    assert len(result) < 50200


@pytest.mark.parametrize("arguments,domains", [
    ({"domain": "finance"}, ["finance"]),
    ({"domains": ["finance", "legal"]}, ["finance", "legal"]),
])
def test_domain_discovery_accepts_single_or_batch_routes(monkeypatch, arguments, domains):
    async def call_api(_tool, selected, **_kwargs):
        names = selected.get("domains") or [selected["domain"]]
        return json.dumps({"code": 0, "data": {
            name: {"sub_domains": [f"{name}_records"], "params": {"limit": 5}}
            for name in names
        }})

    monkeypatch.setattr(agent_tools, "_call_api", call_api)
    encoded = json.dumps(arguments)
    tool = agent_tools.get_sub_domains
    context = ToolContext(context=None, tool_name=tool.name, tool_call_id="domains", tool_arguments=encoded)
    result = json.loads(asyncio.run(tool.on_invoke_tool(context, encoded)))
    assert set(result) == set(domains)
    assert all(result[name]["sub_domains"] == [f"{name}_records"] for name in domains)


def test_rpc_search_keeps_sources_from_every_text_content_block(monkeypatch):
    chunks = [
        f"## Query {query}: query {query}\n\n## Search Results (1 result)\n\n"
        f"### 1. Source {query}\n- **URL**: https://example.com/{query}\n" + "page " * 1000
        for query in (1, 2)
    ]

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"result": {"content": [{"type": "text", "text": part} for part in chunks]}}

    monkeypatch.setattr(agent_tools.requests, "post", lambda *_args, **_kwargs: Response())
    encoded = json.dumps({"queries": [{"query": "query 1"}, {"query": "query 2"}]})
    tool = agent_tools.batch_search
    context = ToolContext(context=None, tool_name=tool.name, tool_call_id="rpc-search", tool_arguments=encoded)
    result = asyncio.run(tool.on_invoke_tool(context, encoded))
    assert "https://example.com/1" in result and "https://example.com/2" in result
    assert result.count("[Truncated: search excerpt") == 2
    assert len(result) < 3000
