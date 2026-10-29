import json
import subprocess
from pathlib import Path

import pytest

from src.gen.env_gen.evidence import build_evidence, research_excerpt, tool_refusals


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
    # The committed source: evolution rewrites the live file during runs
    root = Path(__file__).resolve().parents[1]
    shown = subprocess.run(["git", "show", "7d53d0a:envs/tools/ReceivablesCollectionDesk.py"], cwd=root,
                           capture_output=True, text=True)
    if shown.returncode:
        pytest.skip("The pinned ReceivablesCollectionDesk source needs the repository history")
    compile(shown.stdout, "ReceivablesCollectionDesk.py", "exec")
    return shown.stdout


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
    assert len(context["constants"]) <= room // 6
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


HOOK_SOURCE = '''
PAIRS = ["GBP-EUR"]
_REF = {"currency_pair": PAIRS}
_VALID = frozenset(_REF)
WEEKDAYS = ("Monday", "Saturday")
OPEN = {day: "08:00-12:00" for day in WEEKDAYS}
UNRELATED = {"z": 1}


class Center(BaseModel):
    hours: dict = Field(default_factory=lambda: dict(OPEN))


class Desk:
    def __init__(self, config):
        self.config = config

    def _fits(self, seat):
        return self._open_saturday(seat)

    def _open_saturday(self, seat):
        return seat.day in ("first Saturday", "third Saturday")

    def _audit(self):
        return "unrelated audit"

    @tool
    def list_seats(self):
        return []

    @tool
    def book_seat(self, table):
        return table in _VALID


def validate_authoring(before, after, mode):
    world = Desk(after)
    ledger = Ledger(after)
    ledger._audit()
    for seat in world.config.seats:
        if not world._fits(seat):
            raise ValueError("Seat must fit its published center schedule")
'''
TRACEBACK = ('Traceback (most recent call last):\n  File "src/tools/tool_manager.py", line 550, in validate_state\n'
             '  File "envs/tools/Desk.py", line 44, in validate_authoring\n'
             'ValueError: Seat must fit its published center schedule')


@pytest.mark.parametrize("evidence", [TRACEBACK, "Complete Seed state is invalid: Desk invariant check failed: "
                                                 "ValueError: Seat must fit its published center schedule."],
                         ids=["traceback", "message"])
def test_a_seed_failure_shows_its_hook_and_the_rule_the_hook_calls(evidence):
    from src.gen.env_gen.evidence import environment_context
    context = environment_context("Desk", HOOK_SOURCE, {}, evidence, 20000)
    assert context["cited_tools"] == [] and context["failure_sites"] == ["validate_authoring"]
    # The hidden rule lives in a method reached through the hook's own instance, not through self
    assert 'raise ValueError("Seat must fit' in context["code"]
    assert '("first Saturday", "third Saturday")' in context["code"]
    # Another class's same-named method call is no reason to show an unrelated method
    assert "unrelated audit" not in context["code"]
    # The state defaults bring the reference data they are built from
    assert "WEEKDAYS = (" in context["constants"] and "OPEN = {" in context["constants"]
    assert "UNRELATED" not in context["constants"]


def test_a_derived_constant_brings_its_sources():
    from src.gen.env_gen.evidence import environment_context
    context = environment_context("Desk", HOOK_SOURCE, {}, "desk_book_seat failed", 20000)
    constants = context["constants"]
    assert constants.index("PAIRS = [") < constants.index("_REF = {") < constants.index("_VALID = frozenset")


def test_a_tool_cited_by_name_and_failure_site_appears_only_once():
    from src.gen.env_gen.evidence import environment_context
    source = '''class Desk:
    @tool
    def book_seat(self):
        raise ValueError("Seat must fit its published center schedule")
'''
    evidence = ('desk_book_seat failed.\n  File "envs/tools/Desk.py", line 4, in book_seat\n'
                'ValueError: Seat must fit its published center schedule')
    context = environment_context("Desk", source, {}, evidence, 20000)
    assert context["cited_tools"] == ["desk_book_seat"]
    assert context["failure_sites"] == ["book_seat"]
    assert context["code"].count("def book_seat(") == 1


@pytest.mark.parametrize("evidence, cited", [
    ("book_seat refused the table", []),
    ('plan.json: {"envs": ["Desk"]}; book_seat refused the table', []),
    ("desk_list_seats returned []; book_seat refused the table", ["desk_list_seats", "desk_book_seat"]),
    (TRACEBACK + "\nbook_seat refused the table", ["desk_book_seat"]),
], ids=["bare_only", "environment_listed", "after_a_call", "after_a_failure"])
def test_a_bare_tool_name_counts_only_once_the_environment_is_cited(evidence, cited):
    from src.gen.env_gen.evidence import cited_tools
    assert cited_tools("Desk", HOOK_SOURCE, evidence) == cited


def test_blocks_come_untruncated_from_the_records_and_merge_repeats(tmp_path):
    from src.gen.env_gen.evidence import batch_blocks
    block = {"reason": "unsupported_transition", "evidence": "No public route moves the bill. " + "x" * 5000}
    write_json(tmp_path, "phase_0/construction.json", {
        "construction": {"rejection": {"reason": "repeated_world_block",
                                         "evidence": "Stopped after two Designs rejected for unsupported_transition"}},
        "tasks": [{"construction": {"rejection": block}},
                  {"construction": {"rejection": {"reason": "scope_contradiction", "evidence": "not a world block"}}}],
        "candidates": [{"construction": {"rejection": block}},
                       {"construction": {"rejection": block, "evolution": {"parent": 0}}}],
    })
    write_json(tmp_path, "run.json", {"chains": [{"stage": "seeding", "outcome": "failed", "error": TRACEBACK},
                                                 {"stage": "query", "outcome": "completed"}]})
    write_json(tmp_path, "lifecycle.json", {"scenarios": [{"phases": [
        {"id": "phase_2", "skip_reason": "ladder_blocked:advance_failed: Desk invariant check failed"},
        {"id": "phase_3", "skip_reason": "ladder_blocked:repeated_world_block: two plans died"}]}]})
    assert batch_blocks(tmp_path) == {
        "B1": {"sources": ["phase_0/construction.json:tasks[0]", "phase_0/construction.json:candidates[0]"],
               "reason": "unsupported_transition", "detail": block["evidence"]},
        "B2": {"sources": ["run.json:chains[0]"], "reason": "seeding failed", "detail": TRACEBACK},
        "B3": {"sources": ["lifecycle.json:phase_2"], "reason": "advance_failed",
               "detail": "ladder_blocked:advance_failed: Desk invariant check failed"},
    }


@pytest.mark.parametrize("earlier_propose_block", [False, True])
def test_a_repeated_tool_exception_gets_a_block_verdict(tmp_path, earlier_propose_block):
    from src.gen.env_gen.evidence import batch_blocks
    evidence = "Stopped after two plans dying on the same tool exception (Error calling desk_submit: boom)"
    candidates = [{"construction": {"rejection": {"reason": "unverified",
                                                    "evidence": "Plan execution: Error calling desk_submit: boom"}}}]
    if earlier_propose_block:
        candidates.insert(0, {"construction": {"rejection": {"reason": "unsupported_transition",
                                                             "evidence": "An earlier Design needed a missing route"}}})
    write_json(tmp_path, "phase_0/construction.json", {
        "construction": {"rejection": {"reason": "repeated_world_block", "evidence": evidence}},
        "candidates": candidates,
    })
    write_json(tmp_path, "run.json", {"chains": [{"stage": "QueryGen", "outcome": "blocked", "error": None}]})
    write_json(tmp_path, "lifecycle.json", {"scenarios": [{"phases": [
        {"id": "phase_1", "skip_reason": "ladder_blocked:repeated_world_block: " + evidence}]}]})
    blocks = batch_blocks(tmp_path)
    assert len(blocks) == 1 + earlier_propose_block
    assert list(blocks.values())[-1] == {
        "sources": ["phase_0/construction.json:construction.rejection"],
        "reason": "repeated_world_block", "detail": evidence,
    }


@pytest.mark.parametrize("quoted", [True, False])
def test_a_long_tool_keeps_the_check_whose_message_the_evidence_quotes(quoted):
    from src.gen.env_gen.evidence import environment_context
    source = (
        "class Desk:\n    @tool\n    def submit(self, quarter):\n"
        '        """Submit the quarterly report."""\n'
        + "".join(f"        step_{index} = {'early filler ' * 8!r}\n" for index in range(80))
        + "        if self.missing:\n"
        '            return {"error": (f"{self.missing} hour(s) of the quarter are "\n'
        '                              "missing; every hour of the quarter is required")}\n'
        + "".join(f"        late_{index} = {'late filler ' * 8!r}\n" for index in range(80))
        + "        return {'ok': True}\n"
    )
    evidence = "desk_submit refused: 2182 hour(s) of the quarter are missing; every hour of the quarter is required"
    context = environment_context("Desk", source, {}, evidence if quoted else "desk_submit refused", 12000)
    assert ("if self.missing:" in context["code"]) is quoted
    assert '"""Submit the quarterly report."""' in context["code"] and len(context["code"]) < 6500


@pytest.mark.parametrize("native", [True, False])
def test_tool_refusals_pair_each_result_with_its_call(tmp_path, native):
    calls = [("desk_get", '{"id": 1}'),
             ("desk_pay", '{"error": {"code": "BAD_AMOUNT", "message": "Amount must be positive"}}')]
    if native: # Responses name their call, here in reverse order
        messages = [{"assistant": "Checking the bill."},
                    *({"tool_call": {"name": name, "arguments": "{}", "call_id": f"c{i}"}} for i, (name, _) in enumerate(calls)),
                    *({"tool_response": result, "call_id": f"c{i}"} for i, (_, result) in reversed(list(enumerate(calls))))]
    else:
        messages = [{"assistant": "".join(f'<invoke name="{name}">' for name, _ in calls)},
                    {"user": "".join(f"<tool_result>{result}</tool_result>" for _, result in calls)}]
    log = tmp_path / "logs" / "QueryGen" / "run.json"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"ProposeAgent:0:0": [{"messages": messages}]}))
    assert tool_refusals(tmp_path) == {"logs/QueryGen/run.json": "desk_pay -> BAD_AMOUNT x1: Amount must be positive"}


@pytest.mark.parametrize("result,expected", [
    ('{"error": "UNKNOWN_TABLE", "message": "No table x."}', ("UNKNOWN_TABLE", "No table x.")),
    ('{"error": {"message": "Invalid Input Provided", "code": 2001, "errors": ["assessment_already_open: pending"]}}',
     ("2001", 'Invalid Input Provided ["assessment_already_open: pending"]')),
    ('{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Bank account required", "code": "6140"}]}}',
     ("6140", "ValidationError Bank account required")),
    ('{"errorCode": "E0000016", "errorSummary": "Unknown lookup table.", "errorCauses": [{"errorSummary": "use a, b"}]}',
     ("E0000016", 'Unknown lookup table. [{"errorSummary": "use a, b"}]')),
    ('{"error": "Amount must be positive"}', ("error", "Amount must be positive")),
], ids=["code_and_message", "nested_errors", "quickbooks_fault", "error_causes", "bare_message"])
def test_a_refusal_keeps_its_message_and_the_valid_values_beside_it(result, expected):
    from src.gen.env_gen.evidence import _refusal
    assert _refusal(result) == expected


def test_native_results_are_shown_with_their_own_call(tmp_path):
    log = tmp_path / "logs" / "QueryGen" / "run.json"
    log.parent.mkdir(parents=True)
    # Parallel native calls log both calls before either response
    log.write_text(json.dumps({"ProposeAgent:0:0": [{"messages": [
        {"tool_call": {"name": "desk_get", "arguments": "{}", "call_id": "c0"}},
        {"tool_call": {"name": "desk_pay", "arguments": "{}", "call_id": "c1"}},
        {"tool_response": '{"error": "Bill not found"}', "call_id": "c0"},
        {"tool_response": '{"ok": true}', "call_id": "c1"}]}]}))
    packet = build_evidence(tmp_path, 20000)
    rows = {row["result"]: row["call"] for row in json.loads(packet["logs/QueryGen/run.json"])}
    assert '"desk_get"' in rows['{"error": "Bill not found"}'] and '"desk_pay"' in rows['{"ok": true}'], rows


def test_an_unreadable_refusal_log_is_logged_not_reported_clean(tmp_path, monkeypatch, caplog):
    import src.gen.env_gen.evidence as evidence
    log = tmp_path / "logs" / "QueryGen" / "run.json"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"ProposeAgent:0:0": [{"messages": [
        {"tool_call": {"name": "desk_pay", "arguments": "{}", "call_id": "c0"}},
        {"tool_response": '{"error": "Amount must be positive"}', "call_id": "c0"}]}]}))
    assert tool_refusals(tmp_path) == {"logs/QueryGen/run.json": "desk_pay -> error x1: Amount must be positive"}
    monkeypatch.setattr(evidence, "_MAX_FILE_BYTES", 10)
    assert tool_refusals(tmp_path) == {}
    assert "Refusals not read from" in caplog.text


def test_research_excerpt_keeps_the_named_tools_then_the_rules_that_fit():
    report = ("# Tools\n1. **`pay`** — pay a bill.\n   Params: amount must be positive.\n2. **`refund`** — refund.\n"
              "**Cross-entity rules.** A refund needs a paid bill.\nUnrelated history.\n")
    assert research_excerpt(report, ["pay"], 1000) == (
        "1. **`pay`** — pay a bill.\n   Params: amount must be positive.\n"
        "**Cross-entity rules.** A refund needs a paid bill.")
    # An item too long for the limit is skipped, not cut, so a shorter rule still fits
    assert research_excerpt(report, ["pay"], 60) == "**Cross-entity rules.** A refund needs a paid bill."
