"""Bounded, path-addressable batch evidence for environment evolution."""

import ast
import json
import re
from pathlib import Path

from src.utils.parser import truncate
from src.utils.tool_result import is_tool_crash, is_tool_error


_MAX_FILE_BYTES = 32 * 1024 * 1024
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
        return None, "File exceeds the 32 MiB evidence read limit."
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
            previous_call = None
            for index, message in enumerate(messages if isinstance(messages, list) else []):
                if not isinstance(message, dict):
                    continue
                assistant = message.get("assistant")
                if assistant and ("invoke" in _text(assistant) or "tool_call" in _text(assistant)):
                    previous_call = assistant
                if isinstance(message.get("tool_call"), dict):
                    previous_call = message["tool_call"] # SDK function-tool agents log calls and responses as keys
                content = message.get("tool_response", message.get("user"))
                if content is not None and ("tool_response" in message or "<tool_result>" in _text(content)):
                    row = {"location": f"{location}.messages[{index}]", "result": _excerpt(content)}
                    if previous_call is not None:
                        row["call"] = _excerpt(previous_call, 800)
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
        if not path.is_file() or "EnvEvo" in path.relative_to(folder).parts:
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


def _is_tool(node) -> bool:
    return any(getattr(getattr(item, "func", item), "id", getattr(getattr(item, "func", item), "attr", None)) == "tool"
               for item in node.decorator_list)


def _segment(lines: list[str], node) -> str:
    start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    return "".join(lines[start - 1:node.end_lineno])


def cited_tools(env: str, source: str, evidence: str) -> list[str]:
    """Public tool names of ``env`` that occur in the evidence text."""
    # Escaped line breaks would otherwise glue "n" onto the next tool name.
    names = set(re.findall(r"[a-z][a-z0-9_]*", re.sub(r"\\+[nrt]", " ", evidence).lower()))
    try:
        return [name for name in _interface(env, source)[1] if name.lower() in names]
    except SyntaxError:
        return []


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


def reach(tree, methods: dict, start: list[str]) -> dict:
    """Methods of the tool class and module functions reachable from ``start``, by name."""
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    queue, reached = list(start), {}
    while queue:
        name = queue.pop(0)
        node = methods.get(name) or functions.get(name)
        if node is None or name in reached:
            continue
        reached[name] = node
        for child in ast.walk(node):
            if (isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                    and child.value.id == "self" and child.attr in methods):
                queue.append(child.attr)
            elif isinstance(child, ast.Name) and child.id in functions:
                queue.append(child.id)
    return reached


def tool_methods(env: str, source: str) -> tuple:
    """(tree, public tool name -> method name, all tool-class methods) of an environment source."""
    tree, tools, methods, _ = _interface(env, source)
    return tree, {name: node.name for name, node in tools.items()}, methods


def _constants(tree, lines: list[str], nodes) -> str:
    """Module-level constant tables the reached code references, each capped at a few lines."""
    used = {child.id for node in nodes for child in ast.walk(node) if isinstance(child, ast.Name)}
    out = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = {target.id for target in node.targets if isinstance(target, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = {node.target.id}
        else:
            continue
        if names & used:
            segment = lines[node.lineno - 1:node.end_lineno]
            if len(segment) > _CONSTANT_LINES:
                segment = segment[:_CONSTANT_LINES] + [f"    # ... {len(segment) - _CONSTANT_LINES} more lines elided\n"]
            out.append("".join(segment).rstrip("\n") + "\n")
    return truncate("".join(out), _CONSTANTS_CHARS)


def environment_context(env: str, source: str, sketch: dict, evidence: str, budget: int) -> dict:
    """Every tool's signature, plus code, schema and sketch entries for tools the evidence names."""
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
    cited = cited_tools(env, source, evidence)
    if not cited:
        return context
    # Cited tools plus the constructor and every method or module function they reach.
    reached = reach(tree, methods, ["__init__", *(tools[name].name for name in cited)])
    cited_methods = {tools[name].name for name in cited}
    constants = _constants(tree, lines, reached.values())
    schema = "".join(_segment(lines, node) for node in tree.body
                     if isinstance(node, ast.ClassDef) and node is not tool_class)
    entries = {"tools": [item for item in sketch.get("tools", [])
                         if isinstance(item, dict) and item.get("name") in cited_methods],
               "entities": sketch.get("entities", [])}
    room = max(0, budget - len(json.dumps(context, ensure_ascii=False)))
    remaining = room // 2
    segments = {name: _segment(lines, tools[name]).rstrip("\n") + "\n" for name in cited}
    excerpts = {}
    # Fit short operations first, then share the remainder across long ones independently.
    for index, (name, segment) in enumerate(sorted(segments.items(), key=lambda item: len(item[1]))):
        excerpt = truncate(segment, remaining // (len(segments) - index))
        if excerpt:
            excerpt = excerpt.rstrip("\n") + "\n"
        excerpts[name] = excerpt
        remaining -= len(excerpt)
    code = "".join(excerpts[name] for name in cited)
    support = "".join(_segment(lines, node) for node in sorted(reached.values(), key=lambda node: node.lineno)
                      if node.name not in cited_methods)
    code += truncate(support, remaining)
    # Constants get their own share so a large table never crowds out the cited code
    return {**context, "cited_tools": cited, "code": code,
            **({"constants": truncate(constants, room // 10)} if constants else {}),
            "state_schema": truncate(schema, room // 5),
            "sketch": truncate(json.dumps(entries, ensure_ascii=False), room // 5)}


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
    if isinstance(body.get("error"), str):
        return "error", body["error"]
    errors = body.get("errors")
    # The error object: {"error": {...}}, the first of {"errors": [...]}, or the body ({"success": false, ...})
    detail = (body["error"] if isinstance(body.get("error"), dict) else errors[0]
              if isinstance(errors, list) and errors and isinstance(errors[0], dict) else body)
    detail = {str(key).lower(): value for key, value in detail.items()}
    code = next((str(detail[key]) for key in ("code", "errorcode", "error_code", "errortype", "error_type", "type", "status")
                 if detail.get(key) not in (None, "")), "error")
    return code, next((str(detail[key]) for key in ("message", "error_message", "detail", "title") if detail.get(key)), "")


def tool_refusals(folder: Path, limit: int = 12) -> dict[str, str]:
    """Per QueryGen log, the refusals and crashes env tools returned to Propose, most frequent first."""
    packet = {}
    for path in sorted(Path(folder).glob("logs/QueryGen/*.json")):
        trace, diagnostic = _read(path)
        counts, messages = {}, {}
        for agent, turns in trace.items() if isinstance(trace, dict) and not diagnostic else ():
            for turn in turns if agent.startswith("ProposeAgent") and isinstance(turns, list) else ():
                calls = []
                for message in (turn.get("messages") or []) if isinstance(turn, dict) else ():
                    if not isinstance(message, dict):
                        continue
                    if "assistant" in message:
                        calls = _INVOKE.findall(_text(message["assistant"]))
                        continue
                    # Results follow their calls in order
                    for name, result in zip(calls, _RESULT.findall(_text(message.get("user", "")))):
                        if refusal := _refusal(result.strip()):
                            key = (name, refusal[0])
                            counts[key] = counts.get(key, 0) + 1
                            messages.setdefault(key, _excerpt(refusal[1], 200))
                    calls = []
        if counts:
            packet[str(path.relative_to(folder))] = "\n".join(
                f"{name} -> {code} x{counts[(name, code)]}: {messages[(name, code)]}"
                for name, code in sorted(counts, key=lambda key: -counts[key])[:limit])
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
