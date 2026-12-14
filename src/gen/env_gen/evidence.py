"""Bounded, path-addressable batch evidence for environment evolution."""

import ast
import json
import logging
import re
from pathlib import Path

from src.gen.artifacts import evolution_artifact
from src.utils.parser import truncate
from src.utils.tool_result import is_tool_crash, is_tool_error

logger = logging.getLogger(__name__)

# Propose logs reach ~100 MB and parse in under a second; a lower cap silently hid their refusals
_MAX_FILE_BYTES = 256 * 1024 * 1024
_CONSTANT_LINES, _CONSTANTS_CHARS = 15, 6000
_FAILURE = re.compile(r"\b(error|exception|traceback|failed|failure|rejected)\b|\"(?:success|solved|accepted)\"\s*:\s*false", re.I)
_DIAGNOSTICS = (
    "execution", "solver_probe", "review", "grade_feedback", "grade_validation_findings",
    "audit_rejections", "qualification", "judges", "grade_reports", "contrast_repairs",
    "rejection", "failed_case", "grade_error",
)


def _text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _excerpt(value, limit: int = 1400) -> str:
    text = _text(value)
    if len(text) <= limit:
        return text
    # Final errors are often after large record listings or model outputs.
    half = max(0, (limit - 17) // 2)
    return text[:half] + "\n...[omitted]...\n" + text[-half:] if half else text[:limit]


def _read(path: Path):
    if path.stat().st_size > _MAX_FILE_BYTES:
        return None, f"File exceeds the {_MAX_FILE_BYTES >> 20} MiB evidence read limit."
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream), None
    except (ValueError, UnicodeError):
        # An interrupted trace may be incomplete; retain its ending diagnostics.
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 4000))
            return None, stream.read(4000).decode("utf-8", errors="replace")


def _trace_rows(trace) -> list[tuple[int, dict]]:
    rows = []
    if not isinstance(trace, dict):
        return [(2, {"trace": _excerpt(trace)})]
    for agent, turns in trace.items():
        if not isinstance(turns, list):
            if _FAILURE.search(_text(turns)):
                rows.append((0, {"location": agent, "diagnostic": _excerpt(turns)}))
            continue
        for turn_index, turn in enumerate(turns):
            if not isinstance(turn, dict):
                continue
            location = f"{agent}[{turn_index}]"
            messages = turn.get("messages", [])
            previous_call, native = None, {}
            for index, message in enumerate(messages if isinstance(messages, list) else []):
                if not isinstance(message, dict):
                    continue
                assistant = message.get("assistant")
                if assistant and ("invoke" in _text(assistant) or "tool_call" in _text(assistant)):
                    previous_call = assistant
                if isinstance(message.get("tool_call"), dict):
                    previous_call = message["tool_call"] # SDK function-tool agents log calls and responses as keys
                    native[previous_call.get("call_id")] = previous_call
                content = message.get("tool_response", message.get("user"))
                if content is not None and ("tool_response" in message or "<tool_result>" in _text(content)):
                    row = {"location": f"{location}.messages[{index}]", "result": _excerpt(content)}
                    # Parallel native calls log every call before any response; the call_id names the right one
                    call = native.get(message.get("call_id"), previous_call) if "tool_response" in message else previous_call
                    if call is not None:
                        row["call"] = _excerpt(call, 800)
                    rows.append((0 if _FAILURE.search(_text(content)) else 1, row))
            for key in ("error", "output"):
                value = turn.get(key)
                if value and (key == "error" or "DesignAgent" not in agent):
                    rows.append((0 if key == "error" or _FAILURE.search(_text(value)) else 2,
                                 {"location": f"{location}.{key}", "diagnostic": _excerpt(value)}))
    # Failures precede ordinary results; within each group, retain the latest turns first.
    return sorted(reversed(rows), key=lambda item: item[0])[:60]


def _construction_rows(value) -> list[tuple[int, dict]]:
    rows = []
    if not isinstance(value, dict):
        return rows
    candidates = [("construction", value.get("construction", {}))]
    for index, candidate in enumerate(value.get("candidates", [])):
        # An evolution round's failures say the child was not harder, not that the environment is wrong
        if isinstance(candidate, dict) and "evolution" not in (candidate.get("construction") or {}):
            candidates.append((f"candidates[{index}].construction", candidate.get("construction", {})))
            for key in ("error", "rejection_reason", "validity_status", "grade_trustworthy", "grade_error"):
                if key in candidate:
                    rows.append((0, {"location": f"candidates[{index}].{key}", "diagnostic": _excerpt(candidate[key])}))
    for location, construction in candidates:
        if not isinstance(construction, dict):
            continue
        for key in _DIAGNOSTICS:
            if construction.get(key):
                diagnostic = _text(construction[key])
                rows.append((0 if key in {"rejection", "failed_case", "grade_error"} or _FAILURE.search(diagnostic) else 2,
                             {"location": f"{location}.{key}", "diagnostic": _excerpt(diagnostic)}))
    return sorted(rows, key=lambda item: item[0])[:60]


def _metadata(value) -> dict:
    if not isinstance(value, dict):
        return {"summary": _excerpt(value)}
    keys = ("stage", "outcome", "generation_outcome", "error_type", "error_message", "reason_code",
            "error", "status", "phases", "id", "run_id", "target_env", "envs", "completed",
            "valid_tasks", "metrics", "chains", "summary")
    summary = {key: _excerpt(value[key], 1000) for key in keys if key in value}
    # lifecycle.json keeps each ladder block's error text inside its scenario phases
    blocks = [f"{phase.get('id')}: {phase['skip_reason']}" for scenario in value.get("scenarios") or []
              if isinstance(scenario, dict) for phase in scenario.get("phases") or []
              if isinstance(phase, dict) and phase.get("skip_reason")]
    if blocks:
        summary["phase_blocks"] = _excerpt(blocks, 2000)
    return summary


def _context(path: Path, value) -> dict:
    if path.name == "state.json" and isinstance(value, dict):
        # Summarize collections rather than spend the runtime budget on full worlds.
        return {state: {env: list(fields) if isinstance(fields, dict) else type(fields).__name__
                        for env, fields in world.items()}
                for state, world in value.items() if isinstance(world, dict)}
    if path.name == "task.json" and isinstance(value, dict):
        task = value.get("best_task", {})
        return {"phase": value.get("phase"), "task": {
            key: _excerpt(task[key], 1200) for key in ("validity_status", "grade_trustworthy", "grade_error", "query", "request", "spec")
            if isinstance(task, dict) and key in task}}
    return {"summary": _excerpt(value, 2400)}


def _fit(packet: dict[str, str], path: str, value: str, budget: int) -> bool:
    """Account for escaped content and path labels in the actual prompt JSON."""
    low, high = 0, len(value)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = {**packet, path: value[:middle]}
        if len(json.dumps(candidate, ensure_ascii=False)) <= budget:
            low = middle
        else:
            high = middle - 1
    if not low:
        return False
    packet[path] = value[:low]
    return True


def _add_group(packet: dict[str, str], group: list[tuple[str, str]], budget: int) -> None:
    # Each source gets a share so one verbose trace cannot exclude later stage logs.
    for index, (path, value) in enumerate(group):
        used = len(json.dumps(packet, ensure_ascii=False))
        share = max(0, (budget - used) // (len(group) - index))
        _fit(packet, path, value, min(budget, used + share))


def _collect(folder: Path):
    """Group batch files into metadata, runtime and context excerpts."""
    metadata, runtime, context = [], [], []
    paths = [folder / name for name in ("run.json", "status.json", "lifecycle.json", "plan.json")]
    paths += sorted(folder.glob("phase_*/*.json"))
    paths += sorted(folder.glob("phase_*/task.md"))
    paths += sorted(folder.glob("logs/*/*.json"))
    paths += sorted(folder.glob("logs/*/in_progress/*.json"))
    for path in paths:
        relative = str(path.relative_to(folder))
        if not path.is_file() or evolution_artifact(path.relative_to(folder)):
            continue
        if path.suffix == ".md":
            with path.open(encoding="utf-8") as stream:
                context.append((relative, stream.read(2400)))
            continue
        value, diagnostic = _read(path)
        if diagnostic:
            runtime.append((relative, _text({"read_diagnostic": _excerpt(diagnostic)})))
        elif "logs" in path.relative_to(folder).parts or path.name == "construction.json":
            rows = _trace_rows(value) if "logs" in path.relative_to(folder).parts else _construction_rows(value)
            if rows:
                runtime.append((relative, _text([row for _, row in rows])))
        elif path.name in {"run.json", "status.json", "lifecycle.json"}:
            metadata.append((relative, _text(_metadata(value))))
        elif path.name in {"plan.json", "task.json", "state.json"}:
            context.append((relative, _text(_context(path, value))))
    return metadata, runtime, context


def build_evidence(folder: Path, max_chars: int) -> dict[str, str]:
    """Summarize original batch evidence, reserving most of the budget for runtime.

    Values are excerpts labelled by actual batch-relative files. Their internal
    locations point into source JSON; model prompts and reasoning are excluded.
    The serialized packet fits ``max_chars`` (an empty object requires two chars).
    """
    if max_chars < 2:
        raise ValueError("Evidence budget must fit an empty JSON object")
    metadata, runtime, context = _collect(Path(folder))
    packet = {}
    _add_group(packet, metadata, max_chars // 5)
    _add_group(packet, runtime, max_chars * 9 // 10)
    _add_group(packet, context, max_chars)
    # When no context exists, unused budget can retain more of runtime summaries.
    for path, value in runtime:
        if len(packet.get(path, "")) < len(value):
            _fit(packet, path, value, max_chars)
    return packet


_BLOCKING_REASONS = ("unsupported_transition", "no_eligible_option", "inaccessible_evidence")


def batch_blocks(folder: Path) -> dict[str, dict]:
    """Each distinct failure that ended work in a batch, keyed B1, B2, ..., read from untruncated records.

    These are Propose's world blocks, repeated tool exceptions, failed chains (such as Seed) and failed
    advances. A block repeated in several records is listed once with every source path.
    """
    def rows(value, key) -> list[dict]: # Non-records become {} so indices still match the file
        items = value.get(key) if isinstance(value, dict) else None
        return [item if isinstance(item, dict) else {} for item in items] if isinstance(items, list) else []

    def record(path: Path):
        return _read(path)[0] if path.is_file() else None

    folder, found = Path(folder), []
    for path in sorted(folder.glob("phase_*/construction.json")):
        value = record(path)
        for key in ("tasks", "candidates"):
            for index, task in enumerate(rows(value, key)):
                construction = task.get("construction") if isinstance(task.get("construction"), dict) else {}
                rejection = construction.get("rejection") if isinstance(construction.get("rejection"), dict) else {}
                # An evolution round's failures say the child was not harder, not that the world blocked it
                if rejection.get("reason") in _BLOCKING_REASONS and "evolution" not in construction:
                    found.append((f"{path.relative_to(folder)}:{key}[{index}]", rejection["reason"],
                                  _text(rejection.get("evidence", ""))))
        construction = value.get("construction", {}) if isinstance(value, dict) else {}
        rejection = construction.get("rejection", {}) if isinstance(construction, dict) else {}
        if (isinstance(rejection, dict) and rejection.get("reason") == "repeated_world_block"
                and "two plans dying on the same tool exception" in _text(rejection.get("evidence", ""))):
            # Candidate records classify these crashes as unverified, so Propose's categories miss them.
            # Historical same-category Propose summaries are already covered by their candidate records.
            found.append((f"{path.relative_to(folder)}:construction.rejection", rejection["reason"],
                          _text(rejection["evidence"])))
    for index, chain in enumerate(rows(record(folder / "run.json"), "chains")):
        if chain.get("outcome") == "failed":
            found.append((f"run.json:chains[{index}]", f"{chain.get('stage') or 'chain'} failed", _text(chain.get("error", ""))))
    for scenario in rows(record(folder / "lifecycle.json"), "scenarios"):
        for phase in rows(scenario, "phases"):
            reason = phase.get("skip_reason") if isinstance(phase.get("skip_reason"), str) else ""
            if reason.startswith(("ladder_blocked:advance_failed", "ladder_blocked:advance_blocked")):
                found.append((f"lifecycle.json:{phase.get('id')}", reason.split(":")[1], reason))
    blocks = {}
    for source, reason, detail in found:
        same = next((block for block in blocks.values() if (block["reason"], block["detail"]) == (reason, detail)), None)
        if same:
            same["sources"].append(source)
        else:
            blocks[f"B{len(blocks) + 1}"] = {"sources": [source], "reason": reason, "detail": detail}
    return blocks


def _is_tool(node) -> bool:
    return any(getattr(getattr(item, "func", item), "id", getattr(getattr(item, "func", item), "attr", None)) == "tool"
               for item in node.decorator_list)


def _segment(lines: list[str], node) -> str:
    start = min([node.lineno, *(item.lineno for item in getattr(node, "decorator_list", []))])
    return "".join(lines[start - 1:node.end_lineno])


def cited_tools(env: str, source: str, evidence: str) -> list[str]:
    """Public tool names of ``env`` that occur in the evidence text.

    A full prefixed name is a concrete call. A bare method name (prose often drops the prefix) counts only
    once a call or a failure site already ties the evidence to this environment, since many share names.
    """
    # Escaped line breaks would otherwise glue "n" onto the next tool name.
    names = set(re.findall(r"[a-z][a-z0-9_]*", re.sub(r"\\+[nrt]", " ", evidence).lower()))
    try:
        tools = _interface(env, source)[1]
    except SyntaxError:
        return []
    called = {name for name in tools if name.lower() in names}
    if not called and not failure_sites(env, source, evidence):
        return []
    return [name for name, node in tools.items()
            if name in called or ("_" in node.name and node.name.lower() in names)]


def failure_sites(env: str, source: str, evidence: str) -> list[str]:
    """Functions of ``env`` a recorded failure points to: traceback frames first, then quoted raise messages."""
    try:
        tree, _, methods, _ = _interface(env, source)
    except SyntaxError:
        return []
    functions = {**{node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))},
                 **methods}
    text = re.sub(r"\\+[nrt]", " ", evidence).replace('\\"', '"')
    sites = [name for name in re.findall(rf'File "[^"]*\b{re.escape(env)}\.py", line \d+, in (\w+)', text)
             if name in functions]
    for name, node in functions.items():
        for child in ast.walk(node):
            if isinstance(child, ast.Raise) and any(
                    isinstance(part, ast.Constant) and isinstance(part.value, str) and len(part.value.strip()) >= 20
                    and part.value.strip() in text for part in ast.walk(child)):
                sites.append(name)
    return list(dict.fromkeys(sites))


def _interface(env: str, source: str):
    tree = ast.parse(source)
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    tool_class = next((node for node in classes if any(
        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_tool(item) for item in node.body)), None)
    methods = {} if tool_class is None else {
        item.name: item for item in tool_class.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    prefix = f"{env.lower()}_"
    tools = {(name if name.lower().startswith(prefix) else prefix + name): node
             for name, node in methods.items() if _is_tool(node)}
    return tree, tools, methods, tool_class


def peer_tool_excerpts(sources: dict[str, bytes], names: list[str], limit: int = 16000) -> dict:
    """按计划顺序摘取冻结的对端公开方法，共用一个字符预算。"""
    excerpts = {}
    for env, source in sources.items():
        requested = [name for name in names if name.startswith(env.lower() + "_")]
        if not requested:
            continue
        code = source.decode()
        _, methods, _, _ = _interface(env, code)
        lines = code.splitlines(keepends=True)
        excerpts.update({name: _segment(lines, methods[name]) for name in requested if name in methods})
    result = {}
    for name in names:
        if name in excerpts and limit > 0:
            result[name] = truncate(excerpts[name], limit)
            limit -= len(result[name])
    return result


def reach(tree, methods: dict, start: list[str], owner: str = "") -> dict:
    """Methods of the tool class and module functions reachable from ``start``, by name.

    Methods are followed through ``self`` and, given the tool class name ``owner``, through a local
    instance of it, such as the ``world = Desk(after)`` an authoring hook builds.
    """
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    queue, reached = list(start), {}
    while queue:
        name = queue.pop(0)
        node = methods.get(name) or functions.get(name)
        if node is None or name in reached:
            continue
        reached[name] = node
        instances = {"self"} | {target.id for child in ast.walk(node) if owner and isinstance(child, ast.Assign)
                                and isinstance(child.value, ast.Call) and getattr(child.value.func, "id", None) == owner
                                for target in child.targets if isinstance(target, ast.Name)}
        for child in ast.walk(node):
            if (isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                    and child.value.id in instances and child.attr in methods):
                queue.append(child.attr)
            elif isinstance(child, ast.Name) and child.id in functions:
                queue.append(child.id)
    return reached


def tool_methods(env: str, source: str) -> tuple:
    """(tree, public tool name -> method name, all tool-class methods) of an environment source."""
    tree, tools, methods, _ = _interface(env, source)
    return tree, {name: node.name for name, node in tools.items()}, methods


def _constants(tree, lines: list[str], nodes, defaults=(), limit: int = _CONSTANTS_CHARS) -> str:
    """Module-level constants the reached code uses, each capped at a few lines; state defaults' fill what is left.

    Constants built from other constants bring their sources, so a derived table shows its reference data.
    """
    tables = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        tables.update((target.id, node) for target in targets if isinstance(target, ast.Name))

    def closure(roots) -> set:
        names, queue = set(), [child.id for root in roots for child in ast.walk(root) if isinstance(child, ast.Name)]
        while queue:
            name = queue.pop()
            if name in tables and name not in names:
                names.add(name)
                queue += [child.id for child in ast.walk(tables[name]) if isinstance(child, ast.Name)]
        return names

    def text(names) -> str:
        out = []
        for node in dict.fromkeys(tables[name] for name in sorted(names, key=lambda name: tables[name].lineno)):
            segment = lines[node.lineno - 1:node.end_lineno]
            if len(segment) > _CONSTANT_LINES:
                segment = segment[:_CONSTANT_LINES] + [f"    # ... {len(segment) - _CONSTANT_LINES} more lines elided\n"]
            out.append("".join(segment).rstrip("\n") + "\n")
        return "".join(out)

    used, limit = closure(nodes), min(limit, _CONSTANTS_CHARS)
    code = truncate(text(used), limit)
    return code + truncate(text(closure(defaults) - used), limit - len(code))


def _focused(segment: str, node, evidence: str, limit: int) -> str:
    """``segment`` cut to ``limit``: its head and the lines around the first message the evidence quotes.

    A failing check deep in a long tool would otherwise fall in the middle a plain truncation drops.
    """
    if len(segment) <= limit:
        return segment
    # By line, since implicitly concatenated literals never appear verbatim in the source
    hits = [part.lineno for part in ast.walk(node) if isinstance(part, ast.Constant)
            and isinstance(part.value, str) and len(part.value.strip()) >= 20 and part.value.strip() in evidence]
    first, lines = min([node.lineno, *(item.lineno for item in node.decorator_list)]), segment.splitlines(keepends=True)
    head, marker = segment[:limit // 3], "\n    # ... (truncated) ...\n"
    window = limit - len(head) - len(marker)
    # The first quoted message the head does not already show
    at = min((offset for line in hits if (offset := len("".join(lines[:line - first]))) >= len(head)), default=-1)
    if at < 0 or window < 200:
        return truncate(segment, limit)
    start = max(len(head), min(at - window // 2, len(segment) - window))
    return head + marker + segment[start:start + window]


def research_excerpt(report: str, names, limit: int) -> str:
    """The research items naming these tools or definitions, then its rule and lifecycle statements, within limit.

    An item is a line plus its indented continuation lines, as the research reports list tools and rules.
    """
    items = []
    for line in report.splitlines():
        if items and line[:1].isspace() and line.strip():
            items[-1] += "\n" + line
        elif line.strip():
            items.append(line)
    named = re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b") if names else None
    rules = re.compile(r"\b(?:invariants?|rules?|lifecycles?)\b", re.I)
    order = [index for index, item in enumerate(items) if named and named.search(item)]
    order += [index for index, item in enumerate(items) if index not in order and rules.search(item[:120])]
    kept, used = [], 0
    for index in order: # A long item is skipped rather than cut, so a shorter rule still fits
        if used + len(items[index]) + 1 <= limit:
            kept.append(index)
            used += len(items[index]) + 1
    return "\n".join(items[index] for index in sorted(kept))


def environment_context(env: str, source: str, sketch: dict, evidence: str, budget: int,
                        research: str = "", *, bindings=()) -> dict:
    """Every tool's signature, plus code, schema, sketch entries and research for tools the evidence names."""
    try:
        tree, tools, methods, tool_class = _interface(env, source)
    except SyntaxError:
        return {"source": truncate(source, budget)}
    lines = source.splitlines(keepends=True)
    index = {}
    for name, node in tools.items():
        arguments = ast.unparse(node.args).removeprefix("self").removeprefix(", ")
        summary = (ast.get_docstring(node) or "").strip().splitlines()
        index[name] = f"({arguments}) {summary[0] if summary else ''}".strip()
    context = {"description": sketch.get("description", ""), "tools": index}
    cited, sites = cited_tools(env, source, evidence), failure_sites(env, source, evidence)
    if bindings:
        # Exact defect bindings must not disappear behind a source-prefix or excerpt budget.
        wanted = set(bindings)
        snippets = {}
        for owner, nodes in [("", tree.body), *[(node.name + ".", node.body)
                                               for node in tree.body if isinstance(node, ast.ClassDef)]]:
            for node in nodes:
                names = {getattr(node, "name", "")}
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
                names |= {target.id for target in targets if isinstance(target, ast.Name)}
                for name in names:
                    if owner + name in wanted:
                        snippets[owner + name] = _segment(lines, node)
        context["bindings"] = snippets
        cited = list(dict.fromkeys([*cited, *(name for name, node in tools.items()
                                             if f"{tool_class.name}.{node.name}" in wanted)]))
        sites = list(dict.fromkeys([*sites, *(node.name for node in tree.body
                                            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                                            and node.name in wanted)]))
    if not cited and not sites:
        return context
    # Cited tools and failure sites, plus the constructor and every method or module function they reach.
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    cited_methods = {tools[name].name for name in cited}
    primary = {**{name: tools[name] for name in cited},
               **{name: methods.get(name) or functions[name] for name in sites if name not in cited_methods}}
    reached = reach(tree, methods, ["__init__", *(node.name for node in primary.values())],
                    tool_class.name if tool_class else "")
    cited_methods = {node.name for node in primary.values()}
    schema_classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node is not tool_class]
    room = max(0, budget - len(json.dumps(context, ensure_ascii=False)))
    constants = _constants(tree, lines, reached.values(), schema_classes, room // 6)
    schema = "".join(_segment(lines, node) for node in schema_classes)
    entries = {"tools": [item for item in sketch.get("tools", [])
                         if isinstance(item, dict) and item.get("name") in cited_methods],
               "entities": sketch.get("entities", [])}
    remaining = room // 2
    segments = {name: _segment(lines, node).rstrip("\n") + "\n" for name, node in primary.items()
                if _segment(lines, node) not in context.get("bindings", {}).values()}
    excerpts = {}
    # Fit short operations first, then share the remainder across long ones independently.
    for index, (name, segment) in enumerate(sorted(segments.items(), key=lambda item: len(item[1]))):
        excerpt = _focused(segment, primary[name], evidence, remaining // (len(segments) - index))
        if excerpt:
            excerpt = excerpt.rstrip("\n") + "\n"
        excerpts[name] = excerpt
        remaining -= len(excerpt)
    code = "".join(excerpts[name] for name in primary if name in excerpts)
    support = "".join(_segment(lines, node) for node in sorted(reached.values(), key=lambda node: node.lineno)
                      if node.name not in cited_methods)
    code += truncate(support, remaining)
    # Constants, schema and sketch split the other half, so a large table never crowds out the cited code
    # Research grounds real-API claims; it shares the sketch's room, since the sketch is derived from it
    excerpt = research_excerpt(research, sorted(cited_methods), room // 12) if research else ""
    return {**context, "cited_tools": cited, **({"failure_sites": sites} if sites else {}), "code": code,
            **({"constants": constants} if constants else {}),
            "state_schema": truncate(schema, room // 6),
            "sketch": truncate(json.dumps(entries, ensure_ascii=False), room // (12 if research else 6)),
            **({"research": excerpt} if excerpt else {})}


def _call_rows(trajectory) -> list[str]:
    """One line per reference call: tool(arguments) -> result excerpt; a step's results follow its calls in order."""
    steps = [step for step in trajectory if isinstance(step, dict)] if isinstance(trajectory, list) else []
    rows = []
    for step, following in zip(steps, [*steps[1:], {}]):
        if step.get("role") != "assistant":
            continue
        results = (following.get("tools") or []) if following.get("role") == "tool" else []
        for position, call in enumerate(step.get("tools") or []):
            result = results[position].get("result") if position < len(results) else None
            rows.append(f"{call.get('name')}({_excerpt(call.get('arguments'), 300)}) -> {_excerpt(result, 700)}")
    return rows


_INVOKE = re.compile(r'invoke name="([\w.-]+)"')
_RESULT = re.compile(r"<tool_result>(.*?)</tool_result>", re.S)


def _refusal(result: str) -> tuple[str, str] | None:
    """(code, message) of an env tool's refusal or crash; None for a success, a malformed call or a host notice."""
    if not is_tool_error(result) or result.startswith("["):
        return None
    if result.startswith("Error calling "):
        # A malformed call is Propose's mistake; an exception raised inside the env code is not
        return ("exception", result.partition(": ")[2]) if is_tool_crash(result) else None
    try:
        body = {str(key).lower(): value for key, value in json.loads(result).items()}
    except (ValueError, AttributeError):
        return None
    errors = body.get("errors")
    fault = next((value for key, value in body["fault"].items() if str(key).lower() == "error"), None) \
        if isinstance(body.get("fault"), dict) else None
    # The error object: {"error": {...}}, the first of {"errors": [...]} or of a QuickBooks {"Fault": {"Error": [...]}},
    # or the body itself ({"success": false, ...}, {"error": "<code>", "message": ...})
    detail = (body["error"] if isinstance(body.get("error"), dict) else errors[0]
              if isinstance(errors, list) and errors and isinstance(errors[0], dict) else fault[0]
              if isinstance(fault, list) and fault and isinstance(fault[0], dict) else body)
    own = detail is body
    detail = {str(key).lower(): value for key, value in detail.items()}
    message = " ".join(dict.fromkeys(str(detail[key]) for key in ("message", "error_message", "detail", "errorsummary",
                                                                  "description", "title") if detail.get(key)))
    if own and isinstance(body.get("error"), str):
        if not message: # {"error": "<message>"}
            return "error", body["error"]
        code = body["error"]
    else:
        code = next((str(detail[key]) for key in ("code", "errorcode", "error_code", "errortype", "error_type", "type", "status")
                     if detail.get(key) not in (None, "")), "error")
    # Valid values often sit beside the message; they decide whether the refusal names them
    extra = next((detail[key] for key in ("details", "errors", "errorcauses", "valid_values", "allowed", "allowed_values")
                  if detail.get(key)), None)
    return code, (message + (f" {_excerpt(extra, 250)}" if extra else "")).strip()


def _tool_refusal_groups(folder: Path):
    """Per log, the parsed group counters/messages or an unavailable diagnostic, before presentation."""
    for path in sorted(Path(folder).glob("logs/QueryGen/*.json")):
        try:
            trace, diagnostic = _read(path)
        except OSError as exc:
            trace, diagnostic = None, str(exc)
        if trace is None: # Never silently: an unread log looks like one without refusals
            diagnostic = _excerpt(diagnostic or "Trace could not be read.", 200)
            logger.warning("Refusals not read from %s: %s", path, diagnostic)
            yield str(path.relative_to(folder)), {}, {}, diagnostic
            continue
        counts, messages = {}, {}
        for agent, turns in trace.items() if isinstance(trace, dict) else ():
            for turn in turns if agent.startswith("ProposeAgent") and isinstance(turns, list) else ():
                calls, native = [], {}
                for message in (turn.get("messages") or []) if isinstance(turn, dict) else ():
                    if not isinstance(message, dict):
                        continue
                    if "tool_call" in message: # Native calling logs each call, then responses naming its call_id
                        if isinstance(call := message["tool_call"], dict):
                            native[call.get("call_id")] = call.get("name")
                        continue
                    if "assistant" in message:
                        calls = _INVOKE.findall(_text(message["assistant"]))
                        continue
                    if "tool_response" in message:
                        results = [(native.pop(message.get("call_id"), None), _text(message["tool_response"]))]
                    else: # XML calling: the results follow their calls in order
                        results, calls = list(zip(calls, _RESULT.findall(_text(message.get("user", ""))))), []
                    for name, result in results:
                        if name and (refusal := _refusal(result.strip())):
                            key = (name, refusal[0])
                            counts[key] = counts.get(key, 0) + 1
                            messages.setdefault(key, _excerpt(refusal[1], 200))
        if counts:
            yield str(path.relative_to(folder)), counts, messages, None


def tool_refusals(folder: Path, limit: int | None = None) -> dict[str, str]:
    """Per log, grouped refusals/crashes (most frequent first) or an explicit unavailable diagnostic.

    All groups are retained unless the caller explicitly caps them; prompt/report consumers own their budgets.
    """
    return {path: "Refusal evidence unavailable: " + diagnostic if diagnostic is not None else "\n".join(
                f"{name} -> {code} x{counts[(name, code)]}: {messages[(name, code)]}"
                for name, code in sorted(counts, key=lambda key: -counts[key])[:limit])
            for path, counts, messages, diagnostic in _tool_refusal_groups(folder)}


def tool_refusal_report(folder: Path) -> dict[str, list[str] | None]:
    """Redacted rows made from parsed counters, with None marking each unavailable log.

    Names obey the metadata syntax rule, not a tool-registration check. Codes/messages are never
    reparsed as rows: only exact code equality selects the historical exception label.
    """
    packet = {}
    for path, counts, _messages, diagnostic in _tool_refusal_groups(folder):
        if diagnostic is not None:
            packet[path] = None
            continue
        rows = [f"{name} -> {'exception' if code == 'exception' else 'refusal'} x{count}"
                for (name, code), count in sorted(counts.items(), key=lambda item: -item[1])
                if isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,119}", name)
                and type(count) is int and 0 < count < 10**12]
        if rows:
            packet[path] = rows
    return packet


def reference_evidence(folder: Path, max_chars: int) -> dict[str, str]:
    """For a fully qualified batch: each phase's request and the reference calls that solved it."""
    packet = {}
    phases = sorted(Path(folder).glob("phase_*/task.json"))
    for index, path in enumerate(phases):
        value, diagnostic = _read(path)
        task = (value or {}).get("best_task") or {}
        reference = task.get("reference") or {}
        if diagnostic or not reference.get("trajectory"):
            continue
        request = next((m.get("content") for m in reference["trajectory"]
                        if isinstance(m, dict) and m.get("role") == "user"), "")
        text = _text({"request": _excerpt(request, 1200), "calls": _call_rows(reference["trajectory"])})
        used = len(json.dumps(packet, ensure_ascii=False))
        _fit(packet, str(path.relative_to(folder)), text, used + (max_chars - used) // (len(phases) - index))
    return packet
