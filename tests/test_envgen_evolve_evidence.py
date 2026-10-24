import json
from pathlib import Path

import pytest

from src.gen.env_gen.evidence import build_evidence


def write_json(folder, name, value):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def test_runtime_survives_large_plans_states_and_prompts(tmp_path):
    write_json(tmp_path, "run.json", {"target_env": "Counter", "configs": {"prompt": "X" * 200000}})
    write_json(tmp_path, "plan.json", {"scenario": "X" * 200000})
    write_json(tmp_path, "phase_0/state.json", {"init_state": {"Counter": {"records": "X" * 200000}}})
    messages = [{"user": '<tool_result>{"success": true, "data": "' + "X" * 5000 + '"}</tool_result>'} for _ in range(80)]
    messages += [
        {"assistant": '<invoke name="counter_add">{"amount": 2}</invoke>'},
        {"user": '<tool_result>{"error": "Late counter overflow", "actual": 3}</tool_result>'},
    ]
    write_json(tmp_path, "logs/QueryGen/trace.json", {
        "ProposeAgent:0:0": [{"system": "X" * 200000, "input": "X" * 200000,
                              "messages": messages, "output": "No candidate accepted."}],
    })
    packet = build_evidence(tmp_path, 4000)
    runtime = packet["logs/QueryGen/trace.json"]
    assert "Late counter overflow" in runtime
    assert "counter_add" in runtime
    assert "messages[81]" in runtime
    assert "system" not in runtime
    assert len(json.dumps(packet, ensure_ascii=False)) <= 4000


def test_runtime_budget_is_shared_across_stage_logs(tmp_path):
    for stage in ("QueryGen", "GradeGen"):
        write_json(tmp_path, f"logs/{stage}/trace.json", {f"{stage}Agent": [{
            "output": f"{stage} failed: " + "X" * 100000,
        }]})
    write_json(tmp_path, "logs/EnvEvo/trace.json", {"error": "Own critique must be excluded"})
    packet = build_evidence(tmp_path, 1800)
    assert "QueryGen failed" in packet["logs/QueryGen/trace.json"]
    assert "GradeGen failed" in packet["logs/GradeGen/trace.json"]
    assert all("EnvEvo" not in path for path in packet)
    assert len(json.dumps(packet, ensure_ascii=False)) <= 1800


def test_construction_retains_probe_and_rejection_diagnostics(tmp_path):
    write_json(tmp_path, "phase_0/construction.json", {
        "construction": {"exploration": {"input": "X" * 100000},
                         "execution": {"error": "Reference raised ValueError"},
                         "solver_probe": {"solved": False, "failed_checks": ["increment"]},
                         "rejection": {"reason": "unverified", "evidence": "increment unavailable"},
                         "failed_case": {"id": "near_miss"}, "grade_error": "Bad grader contract"},
        "candidates": [{"construction": {"review": {"accepted": False, "reason": "Missing tool"}}}],
    })
    packet = build_evidence(tmp_path, 3000)
    value = packet["phase_0/construction.json"]
    assert "Reference raised ValueError" in value
    assert "increment" in value
    assert "Missing tool" in value
    assert "increment unavailable" in value
    assert "near_miss" in value
    assert "Bad grader contract" in value
    assert "exploration" not in value


def test_seed_failure_metadata_retains_error_without_runtime_logs(tmp_path):
    write_json(tmp_path, "status.json", {
        "outcome": "failed", "stage": "seed", "reason_code": "seed_failed",
        "error_type": "ValueError", "error_message": "Seed violates Counter invariant",
        "phases": [{"phase": "phase_1", "status": "pending", "grade_error": ""}],
    })
    packet = build_evidence(tmp_path, 3000)
    status = packet["status.json"]
    assert "Seed violates Counter invariant" in status
    assert "ValueError" in status
    assert "seed_failed" in status
    assert "phase_1" in status


def test_task_validity_status_and_grade_error_are_retained(tmp_path):
    write_json(tmp_path, "phase_0/task.json", {
        "phase": "phase_0", "best_task": {
            "validity_status": "unverified", "grade_error": "Reference failed during grading",
        },
    })
    packet = build_evidence(tmp_path, 3000)
    assert "unverified" in packet["phase_0/task.json"]
    assert "Reference failed during grading" in packet["phase_0/task.json"]


@pytest.mark.parametrize("budget", [2, 80, 250, 600, 1000])
def test_counts_serialized_escape_and_path_overhead(tmp_path, budget):
    write_json(tmp_path, "logs/QueryGen/long_label.json", {"error": 'failed: "\\\n' * 1000})
    packet = build_evidence(tmp_path, budget)
    assert len(json.dumps(packet, ensure_ascii=False)) <= budget


def test_incomplete_trace_preserves_tail(tmp_path):
    path = tmp_path / "logs/QueryGen/in_progress/trace.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"system":"' + "X" * 10000 + '", "error": "late crash"')
    packet = build_evidence(tmp_path, 3000)
    assert "late crash" in packet[str(path.relative_to(tmp_path))]


def test_oversized_json_is_bounded(tmp_path, monkeypatch):
    path = write_json(tmp_path, "logs/QueryGen/trace.json", {"error": "failed"})
    monkeypatch.setattr("src.gen.env_gen.evidence._MAX_FILE_BYTES", 2)
    packet = build_evidence(tmp_path, 3000)
    assert "read limit" in packet[str(path.relative_to(tmp_path))]


def test_invalid_budget_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="empty JSON"):
        build_evidence(tmp_path, 1)


def test_ladder_block_reasons_reach_the_packet(tmp_path):
    reason = "ladder_blocked:advance_failed: time data '2026-08-06T13:00:00Z.000' does not match format"
    write_json(tmp_path, "lifecycle.json", {"status": "finalized", "scenarios": [
        {"phases": [{"id": "phase_1", "skip_reason": ""}, {"id": "phase_2", "skip_reason": reason}]}]})
    assert "Z.000' does not match format" in build_evidence(tmp_path, 3000)["lifecycle.json"]


def test_environment_context_shows_referenced_constants():
    from src.gen.env_gen.evidence import environment_context
    source = (
        "AIRPORTS = {\n" + "".join(f"    'A{i}': 1,\n" for i in range(30)) + "}\n"
        "UNUSED = {'z': 1}\n"
        "class Desk:\n"
        "    @tool\n"
        "    def book(self, code):\n"
        "        return code in AIRPORTS\n"
    )
    context = environment_context("Desk", source, {}, "desk_book failed", 20000)
    assert "AIRPORTS = {" in context["constants"] and "return code in AIRPORTS" in context["code"]
    assert "more lines elided" in context["constants"]
    assert "UNUSED" not in context["constants"]


def test_environment_context_keeps_cited_implementation_when_helpers_are_large():
    from src.gen.env_gen.evidence import environment_context
    source = (
        "class Desk:\n    def __init__(self):\n"
        + "".join(f"        self.value_{index} = {'constructor filler ' * 8!r}\n" for index in range(100))
        + "    @tool\n    def inspect_target(self):\n"
        '        """Inspect the decisive state."""\n'
        "        self.helper()\n"
        '        return {"decisive_evidence": "present"}\n'
        "    def helper(self):\n"
        + "".join(f"        local_{index} = {'helper filler ' * 8!r}\n" for index in range(100))
    )
    context = environment_context("Desk", source, {}, "desk_inspect_target failed", 12000)
    assert context["cited_tools"] == ["desk_inspect_target"]
    assert "Inspect the decisive state" in context["tools"]["desk_inspect_target"]
    assert '@tool\n    def inspect_target' in context["code"]
    assert 'return {"decisive_evidence": "present"}' in context["code"]
    assert len(context["code"]) < 6000
    # With enough room, constructor and reachable helper bodies still accompany the tool.
    complete = environment_context("Desk", source, {}, "desk_inspect_target failed", 100000)
    assert "def __init__" in complete["code"] and "local_99" in complete["code"]


@pytest.fixture
def receivables_source():
    path = Path(__file__).resolve().parents[1] / "envs/tools/ReceivablesCollectionDesk.py"
    source = path.read_text(encoding="utf-8")
    compile(source, str(path), "exec")
    return source


_INVOICE_IMPLEMENTATIONS = {
    "list_invoices": 'data.append(self._invoice_out(invoice))',
    "get_invoice": 'return self._invoice_out(invoice, expand)',
    "finalize_invoice": 'self._idem_store(idempotency_key, "finalize_invoice", self._fp(params), result)',
}


@pytest.mark.parametrize("oversized_neighbor", [None, "list_invoices", "get_invoice", "finalize_invoice"])
def test_environment_context_balances_real_invoice_citations(receivables_source, oversized_neighbor):
    from src.gen.env_gen.evidence import environment_context, tool_methods
    source = receivables_source
    if oversized_neighbor:
        _, _, methods = tool_methods("ReceivablesCollectionDesk", source)
        node = methods[oversized_neighbor]
        # Insert valid, verbose implementation after the docstring, not inside it.
        lines = source.splitlines(keepends=True)
        insertion = node.body[1].lineno - 1
        lines[insertion:insertion] = [
            f"        diagnostic_{index} = {'invoice reconciliation context ' * 8!r}\n"
            for index in range(120)
        ]
        source = "".join(lines)
        compile(source, "<oversized-receivables>", "exec")
    names = [f"receivablescollectiondesk_{name}" for name in _INVOICE_IMPLEMENTATIONS]
    context = environment_context("ReceivablesCollectionDesk", source, {}, " ".join(names) + " failed", 12000)
    assert context["cited_tools"] == names
    for name, implementation in _INVOICE_IMPLEMENTATIONS.items():
        assert f"def {name}(" in context["code"]
        assert implementation in context["code"], name
    assert context["code"].index("def list_invoices(") < context["code"].index("def get_invoice(")
    assert context["code"].index("def get_invoice(") < context["code"].index("def finalize_invoice(")
    room = 12000 - len(json.dumps({key: context[key] for key in ("description", "tools")}, ensure_ascii=False))
    assert len(context["code"]) <= room // 2
    assert len(context["constants"]) <= room // 10
    assert len(context["state_schema"]) <= room // 5
    assert len(context["sketch"]) <= room // 5
    assert "_KNOWN_INVOICE_STATUSES" in context["constants"]
    assert "class Address(BaseModel)" in context["state_schema"]


@pytest.mark.parametrize("name", list(_INVOICE_IMPLEMENTATIONS))
def test_environment_context_real_single_invoice_citation(receivables_source, name):
    from src.gen.env_gen.evidence import environment_context
    public_name = f"receivablescollectiondesk_{name}"
    sketch = {"description": "Invoice-to-cash desk", "tools": [
        {"name": method, "behavior": f"behavior of {method}"} for method in _INVOICE_IMPLEMENTATIONS
    ], "entities": [{"name": "Invoice", "meaning": "Receivable state"}]}
    context = environment_context("ReceivablesCollectionDesk", receivables_source, sketch, public_name + " failed", 12000)
    assert context["cited_tools"] == [public_name]
    assert f"def {name}(" in context["code"]
    assert _INVOICE_IMPLEMENTATIONS[name] in context["code"]
    assert context["description"] == sketch["description"]
    entries = json.loads(context["sketch"])
    assert entries["tools"] == [item for item in sketch["tools"] if item["name"] == name]
    assert entries["entities"] == sketch["entities"]
    for other in _INVOICE_IMPLEMENTATIONS:
        if other != name:
            assert f"def {other}(" not in context["code"]


@pytest.mark.parametrize("budget", [0, 1, 80, 600, 7200, 7240, 8000, 12000])
def test_environment_context_code_remains_within_its_existing_share(receivables_source, budget):
    from src.gen.env_gen.evidence import environment_context
    names = [f"receivablescollectiondesk_{name}" for name in _INVOICE_IMPLEMENTATIONS]
    context = environment_context("ReceivablesCollectionDesk", receivables_source, {}, " ".join(names), budget)
    room = max(0, budget - len(json.dumps(
        {key: context[key] for key in ("description", "tools")}, ensure_ascii=False)))
    assert context["cited_tools"] == names
    assert len(context["code"]) <= room // 2


def test_environment_context_redistributes_short_citation_space_before_helpers():
    from src.gen.env_gen.evidence import environment_context
    short = '    @tool\n    def compact(self):\n        return {"compact_result": True}\n'
    source = (
        "class Desk:\n    @tool\n    def oversized(self):\n"
        "        self.helper()\n"
        + "".join(f"        value_{index} = {'implementation detail ' * 8!r}\n" for index in range(120))
        + '        return {"oversized_result": True}\n'
        + short
        + "    def helper(self):\n"
        + "".join(f"        detail_{index} = {'helper detail ' * 8!r}\n" for index in range(120))
    )
    compile(source, "<balanced-citations>", "exec")
    context = environment_context("Desk", source, {}, "desk_oversized desk_compact failed", 2400)
    code = context["code"]
    assert short in code
    assert "self.helper()" in code and 'return {"oversized_result": True}' in code
    assert "def helper(" not in code
    room = 2400 - len(json.dumps({key: context[key] for key in ("description", "tools")}, ensure_ascii=False))
    oversized_excerpt = code[:code.index("    @tool\n    def compact")]
    assert len(oversized_excerpt) > room // 3
    assert len(code) <= room // 2


def test_environment_context_keeps_full_reached_code_with_ample_budget(receivables_source):
    from src.gen.env_gen.evidence import environment_context, reach, tool_methods
    tree, tools, methods = tool_methods("ReceivablesCollectionDesk", receivables_source)
    names = [f"receivablescollectiondesk_{name}" for name in _INVOICE_IMPLEMENTATIONS]
    context = environment_context("ReceivablesCollectionDesk", receivables_source, {}, " ".join(names), 500000)
    reached = reach(tree, methods, ["__init__", *(tools[name] for name in names)])
    lines = receivables_source.splitlines(keepends=True)
    for node in reached.values():
        start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
        assert "".join(lines[start - 1:node.end_lineno]) in context["code"]
    assert context["code"].index("def finalize_invoice(") < context["code"].index("def __init__(")
    assert "(truncated)" not in context["code"]


def test_reference_evidence_lists_the_reference_calls(tmp_path):
    from src.gen.env_gen.evidence import reference_evidence
    phase = tmp_path / "phase_0"
    phase.mkdir()
    trajectory = [{"role": "user", "content": "Close the claim"},
                  {"role": "assistant", "tools": [{"name": "env_get_claim", "arguments": {"id": "c1"}}]},
                  {"role": "tool", "tools": [{"name": "env_get_claim", "result": "{\"status\": \"open\"}"}]}]
    (phase / "task.json").write_text(json.dumps({"best_task": {"reference": {"trajectory": trajectory}}}))
    packet = reference_evidence(tmp_path, 4000)
    row = json.loads(packet["phase_0/task.json"])
    assert row["calls"] == ['env_get_claim({"id": "c1"}) -> {"status": "open"}']


def test_reference_calls_pair_results_by_position():
    from src.gen.env_gen.evidence import _call_rows
    trajectory = [{"role": "user", "content": "Check both"},
                  {"role": "assistant", "tools": [{"name": "env_get", "arguments": {"id": "a"}},
                                                  {"name": "env_get", "arguments": {"id": "b"}}]},
                  {"role": "tool", "tools": [{"name": "env_get", "result": "A"}, {"name": "env_get", "result": "B"}]}]
    assert _call_rows(trajectory) == ['env_get({"id": "a"}) -> A', 'env_get({"id": "b"}) -> B']
