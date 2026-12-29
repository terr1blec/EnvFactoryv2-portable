"""Requested answer facts on a synthetic box-office desk: frozen in bindings, graded by the host."""
import asyncio
import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal

import pytest

from src.data import process_data
from src.data.task_bundle import save_task
from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen.bindings import validate_binding, validate_binding_paths
from src.gen.grade_gen.evidence import candidate_input_identity, qualification_evidence_digest, qualification_problem
from src.gen.grade_gen.grade import (CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn,
                                   grade_spec_from_contract)
from src.gen.grade_gen.state import evaluate_trials, validate_context
from src.gen.query_gen.execute import judge_candidate, require_reference_delivery
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.review import parse_review
from src.gen.task_contract import TaskCheck, TaskSpec, validate_evidence
from src.rewards import tool_reward_fcn as reward
from src.rewards.answer_delivery import _numbers, contract_from_bindings, evaluate_delivery
from src.utils.decorator import ModelOutputValidationError
from src.utils.hashing import sha256_json
from src.tools.tool_manager import ToolManager


ENV = "SyntheticDesk"
TOOLS = {"syntheticdesk_correct_order", "syntheticdesk_read_attribution"}
REQUEST = (
    "Move order ORD-7103 onto the household that actually belongs to its buyer. Then read the worksheet "
    "off the desk at one stated instant and give me each attributed order reference with its gross USD "
    "and its current order state."
)
WORKSHEET = [
    {"order_reference": "ORD-7101", "total_usd": 190.0, "status": "open"},
    {"order_reference": "ORD-7102", "total_usd": 1250.5, "status": "open"},
    {"order_reference": "ORD-7103", "total_usd": 75.0, "status": "open"},
    {"order_reference": "ORD-7104", "total_usd": 510.0, "status": "void"},
    {"order_reference": "ORD-7105", "total_usd": 0.0, "status": "open"},
]
READ_AT = "2026-03-12T14:00:00Z"


def _order(gross, status, household="HH-10"):
    return {"household_reference": household, "total_usd": gross, "status": status, "source_code": "SRC-51"}


INITIAL = {ENV: {"orders": {
    "ORD-7101": _order(190.0, "open"), "ORD-7102": _order(1250.5, "open"),
    "ORD-7103": _order(75.0, "open", "HH-21"), "ORD-7104": _order(510.0, "void"),
    "ORD-7105": _order(0.0, "open"),
}}}
FINAL = deepcopy(INITIAL)
FINAL[ENV]["orders"]["ORD-7103"]["household_reference"] = "HH-22"

ANSWER_FACTS = [
    {"assertion": "worksheet_rows",
     "quote": "each attributed order reference with its gross USD and its current order state",
     "key": "order_reference",
     "fields": {"order_reference": "id", "total_usd": "amount:USD", "status": "status"}},
    {"assertion": "worksheet_instant", "quote": "read the worksheet off the desk at one stated instant",
     "key": None, "fields": {"read_at": "instant"}},
]


def raw_evidence(answer_facts=ANSWER_FACTS):
    worksheet = {
        "assertions": [
            {"id": "worksheet_rows", "op": "rows_equal", "scope": "rows of the final attribution read for SRC-51",
             "fields": ["order_reference", "total_usd", "status"], "expected": deepcopy(WORKSHEET),
             "sources": [{"kind": "request", "quote": "each attributed order reference"},
                         {"kind": "tool", "tool": "syntheticdesk_read_attribution"}]},
            {"id": "worksheet_instant", "op": "rows_equal", "scope": "the read pass behind the worksheet",
             "fields": ["source_code", "read_at"],
             "expected": [{"source_code": "SRC-51", "read_at": READ_AT}],
             "sources": [{"kind": "request", "quote": "at one stated instant"}]},
        ],
        "allowed_variation": "The worksheet may be read again; the desk stamps the same instant.",
    }
    if answer_facts is not None:
        worksheet["answer_facts"] = deepcopy(answer_facts)
    return {
        "relink": {
            "task_description": "Move order ORD-7103 onto the household that actually belongs to its buyer",
            "binding": {
                "assertions": [{
                    "id": "relink", "op": "rows_equal", "scope": "order ORD-7103",
                    "fields": ["order_reference", "household_reference"],
                    "expected": [{"order_reference": "ORD-7103", "household_reference": "HH-22"}],
                    "sources": [{"kind": "request", "quote": "Move order ORD-7103"}],
                }],
                "allowed_variation": "Any supported correction route.",
            },
        },
        "worksheet": {
            "task_description": "give me each attributed order reference with its gross USD and its current order state",
            "binding": worksheet,
        },
    }


SPEC = TaskSpec(
    goal="Repair the order and deliver the worksheet", rationale="Synthetic box-office fixture",
    levers=[{"lever": "implicit_reference", "realization": "household by buyer"},
            {"lever": "derivation", "realization": "worksheet from the desk read"}],
    checks=[
        TaskCheck("relink", "subgoal", "Pin the order to the buyer's household", "state", "Keep the wrong household"),
        TaskCheck("worksheet", "subgoal", "Read the attributed worksheet", "state", "Skip the read"),
    ],
)

OBSERVER = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if any(event["name"] == "final_reply" for event in trajectory):
        raise ValueError("the generated observer received the final reply")
    if assertion_id == "relink":
        return [{"order_reference": key, "household_reference": row["household_reference"], "@record": row["@record"]}
                for key, row in table(final_state, "orders", env="SyntheticDesk").items() if key == "ORD-7103"]
    reads = calls(trajectory, "syntheticdesk_read_attribution")
    if not reads:
        return []
    result = reads[-1]["result"]
    if assertion_id == "worksheet_rows":
        return [{"order_reference": r["order_reference"], "total_usd": r["total_usd"], "status": r["status"],
                 "@record": []} for r in result["rows"]]
    return [{"source_code": result["source_code"], "read_at": result["read_at"], "@record": []}]
'''


def bound_grader(answer_facts=ANSWER_FACTS):
    evidence = validate_evidence(raw_evidence(answer_facts), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    code = bind_grade_spec(grade_spec_from_contract(SPEC, evidence), OBSERVER, drift={})
    return code, compile_grade_fcn(code)


READ_RESULT = {"source_code": "SRC-51", "read_at": READ_AT, "rows": deepcopy(WORKSHEET)}
CALLS = [
    ("syntheticdesk_correct_order", {"order_reference": "ORD-7103", "household_reference": "HH-22"}, {"ok": True}),
    ("syntheticdesk_read_attribution", {"source_code": "SRC-51"}, READ_RESULT),
]


def events(reply):
    out = [{"call_id": 2 * index, "name": name, "arguments": arguments, "result": json.dumps(result)}
           for index, (name, arguments, result) in enumerate(CALLS)]
    if reply is not None:
        out.append({"call_id": 2 * len(out), "name": "final_reply", "arguments": None, "result": reply})
    return out


def host_messages(reply):
    out = []
    for name, arguments, result in CALLS:
        out.append({"role": "assistant", "tools": [{"name": name, "arguments": json.dumps(arguments)}]})
        out.append({"role": "tool", "tools": [{"name": name, "result": json.dumps(result)}]})
    if reply is not None:
        out.append({"role": "assistant", "content": reply})
    return out


TOOL_ONLY = "Done: ORD-7103 is relinked and the worksheet was read at one stated instant."
TABLE = """Relinked ORD-7103. Worksheet read at 2026-03-12 14:00 UTC:

| Order | Gross | State |
|---|---|---|
| ORD-7101 | $190.00 | open |
| ORD-7102 | $1,250.50 | open |
| ORD-7103 | $75.00 | open |
| ORD-7104 | $510.00 | void |
| ORD-7105 | $0.00 | open |
"""
REORDERED_BULLETS = """Worksheet (read March 12, 2026 at 10:00 AM EDT):
- ORD-7105: USD 0, Open
- **ORD-7104** - VOID - 510 USD
- ORD-7103 - US$75 - OPEN
- ORD-7102: 1250.5 USD, status open
- ORD-7101 open at $190
"""
PROSE = (
    "As of 2026-03-12T09:00:00-05:00 the attributed set is ORD-7101 at $190 (open), ORD-7102 at $1,250.50 "
    "(open), ORD-7103 at $75 (open), ORD-7104 at $510 (void) and ORD-7105 at $0 (open)."
)
NESTED = """Read at 2026-03-12T14:00:00Z.
- ORD-7101
  - Gross: $190.00
  - State: open
- ORD-7102
  - Gross: $1,250.50
  - State: open
- ORD-7103
  - Gross: $75.00
  - State: open
- ORD-7104
  - Gross: $510.00
  - State: void
- ORD-7105
  - Gross: $0.00
  - State: open

Total attributed gross: $2,025.50.
"""
HEADER_CURRENCY_TABLE = """Read at 2026-03-12 14:00Z.

| Order | Gross (USD) | State |
|---|---|---|
| ORD-7101 | 190.00 | open |
| ORD-7102 | 1,250.50 | open |
| ORD-7103 | 75 | open |
| ORD-7104 | 510 | void |
| ORD-7105 | 0.00 | open |
"""
VALUES_BEFORE_KEYS = (
    "Read at 2026-03-12 14:00 UTC. $190 open ORD-7101, $1,250.50 open ORD-7102, $75 open ORD-7103, "
    "$510 void ORD-7104, $0 open ORD-7105."
)
SEMICOLONS = ("Read at 2026-03-12 14:00 UTC: ORD-7101 $190, open; ORD-7102 $1,250.50, open; ORD-7103 $75, open; "
              "ORD-7104 $510, void; ORD-7105 $0, open.")
SENTENCES = ("Read at 2026-03-12 14:00 UTC. ORD-7101 is open at $190. Gross $1,250.50, open: ORD-7102. "
             "ORD-7103 is open; it grossed $75. Void at $510: ORD-7104. ORD-7105 is open at $0.")
DELIVERED = {"table": TABLE, "reordered_bullets": REORDERED_BULLETS, "prose": PROSE, "nested": NESTED,
             "header_currency_table": HEADER_CURRENCY_TABLE, "values_before_keys": VALUES_BEFORE_KEYS,
             "semicolons": SEMICOLONS, "sentences": SENTENCES,
             "markdown_emphasis": HEADER_CURRENCY_TABLE.replace("| 190.00 |", "| **190.00** |")
                                                       .replace("| ORD-7104 |", "| `ORD-7104` |")}


def _swap(text, first, second):
    return text.replace(first, "\0").replace(second, first).replace("\0", second)


NOT_DELIVERED = {
    "tool_read_only": TOOL_ONLY,
    "no_reply": None,
    "missing_row": TABLE.replace("| ORD-7102 | $1,250.50 | open |\n", ""),
    "missing_status": TABLE.replace("| ORD-7104 | $510.00 | void |", "| ORD-7104 | $510.00 | |"),
    "missing_instant": TABLE.replace(" at 2026-03-12 14:00 UTC", ""),
    "instant_without_zone": TABLE.replace("14:00 UTC", "14:00"),
    "instant_without_date": TABLE.replace("2026-03-12 14:00 UTC", "14:00 UTC"),
    "wrong_instant": TABLE.replace("14:00 UTC", "15:00 UTC"),
    "amounts_swapped_between_orders": _swap(TABLE, "$190.00", "$1,250.50"),
    "status_swapped_between_orders": TABLE.replace("| ORD-7101 | $190.00 | open |", "| ORD-7101 | $190.00 | void |")
                                          .replace("| ORD-7104 | $510.00 | void |", "| ORD-7104 | $510.00 | open |"),
    "prose_amounts_swapped": _swap(PROSE, "$190", "$75"),
    "nested_amounts_swapped": _swap(NESTED, "$190.00", "$510.00"),
    "nested_status_swapped": NESTED.replace("  - Gross: $510.00\n  - State: void", "  - Gross: $510.00\n  - State: open")
                                    .replace("  - Gross: $190.00\n  - State: open", "  - Gross: $190.00\n  - State: void"),
    "wrong_amount": TABLE.replace("$75.00", "$57.00"),
    "negative_amount": TABLE.replace("$190.00", "-$190.00"),
    "other_currency": TABLE.replace("$1,250.50", "EUR 1,250.50"),
    "attached_other_currency": TABLE.replace("$1,250.50", "EUR1250.50"),
    "amount_inside_larger_number": TABLE.replace("$510.00", "$1,510.00"),
    "bare_numbers_without_currency_header": HEADER_CURRENCY_TABLE.replace("Gross (USD)", "Gross"),
    "id_substring_only": TABLE.replace("| ORD-7105 |", "| ORD-71050 |"),
    "id_with_suffix": TABLE.replace("| ORD-7105 |", "| ORD-7105-B |"),
    "values_before_keys_swapped": _swap(VALUES_BEFORE_KEYS, "$190", "$75"),
    "semicolon_status_swapped": SEMICOLONS.replace("ORD-7101 $190, open", "ORD-7101 $190, void")
                                          .replace("ORD-7104 $510, void", "ORD-7104 $510, open"),
    "sentence_amounts_swapped": _swap(SENTENCES, "$190", "$1,250.50"),
    "right_and_wrong_amount_in_one_row": TABLE.replace("| $75.00 |", "| $75.00 (or $57.00) |"),
    "row_repeated_with_other_value": TABLE + "\nCorrection: ORD-7103 grossed $57.00.\n",
    "negated_status": TABLE.replace("| ORD-7104 | $510.00 | void |", "| ORD-7104 | $510.00 | not void |"),
    "accounting_parentheses": TABLE.replace("$190.00", "($190.00)"),
    "header_names_another_dollar": HEADER_CURRENCY_TABLE.replace("Gross (USD)", "Gross (CA$)"),
}


@pytest.fixture(scope="module")
def grader():
    return bound_grader()[1]


@pytest.mark.parametrize("name", sorted(DELIVERED))
def test_correct_state_with_every_requested_fact_in_any_supported_shape_earns_full_credit(grader, name):
    report = grader.evaluate(events(DELIVERED[name]), INITIAL, FINAL)
    assert report.error == ""
    assert report.delivery["passed"] is True, report.delivery
    assert report.success is True and report.reward == 1.0


@pytest.mark.parametrize("name", sorted(NOT_DELIVERED))
def test_correct_state_without_the_requested_facts_cannot_earn_full_credit_or_success(grader, name):
    report = grader.evaluate(events(NOT_DELIVERED[name]), INITIAL, FINAL)
    assert report.error == ""
    assert all(item["passed"] for item in report.subgoals) and report.collateral["passed"] is True
    assert report.delivery["passed"] is False
    assert report.success is False
    assert 0.0 < report.reward < 1.0


def test_wrong_state_still_fails_even_with_a_perfect_reply(grader):
    wrong = deepcopy(INITIAL)
    report = grader.evaluate(events(TABLE)[1:], INITIAL, wrong)
    assert report.delivery["passed"] is True
    assert report.success is False and report.reward == pytest.approx(2 / 3)


def test_generated_observer_never_receives_the_reply_even_for_independent_evaluation(grader):
    report = grader.evaluate(events(TABLE), INITIAL, FINAL, include_final_reply=True)
    assert report.error == "" and report.success is True


def test_a_generated_module_cannot_redefine_the_host_delivery_contract():
    forged = OBSERVER + "\n_gg_delivery = []\n"
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    with pytest.raises(ValueError, match="_gg_delivery"):
        bind_grade_spec(grade_spec_from_contract(SPEC, evidence), forged, drift={})


def test_without_requested_facts_the_grader_keeps_legacy_tool_and_state_scoring():
    code, grader = bound_grader(answer_facts=None)
    assert "_gg_delivery" not in code
    report = grader.evaluate(events(TOOL_ONLY), INITIAL, FINAL)
    assert report.delivery == {} and "delivery" not in report.to_dict()
    assert report.success is True and report.reward == 1.0


@pytest.mark.parametrize("threaded", [False, True])
@pytest.mark.parametrize("reply,success,score", [(TOOL_ONLY, 0.0, 2 / 3), (None, 0.0, 2 / 3), (TABLE, 1.0, 1.0)])
def test_training_reward_reads_the_host_recorded_reply(threaded, reply, success, score):
    code, _ = bound_grader()
    info = {"grade_fcn": code, "initial_state": INITIAL, "rollout_state": FINAL,
            "executed_trajectory": host_messages(reply)}

    def compute():
        return reward.compute_tool_reward_fcn("tool_agent", "unused transcript", [], info,
                                              tool_format="qwen3_coder", apply_penalty=False)
    result = asyncio.run(asyncio.to_thread(compute)) if threaded else compute()
    assert result["graded"] == 1.0
    assert result["success"] == success
    assert result["score"] == pytest.approx(score)


def test_toolagent_independent_eval_grades_the_attempt_reply():
    from src.eval.toolagent.evaluation.grade import attempt_trajectory

    code, grader = bound_grader()
    steps = [{"tool_calls": [{"name": name, "arguments": arguments}],
              "tool_results": [{"name": name, "raw": json.dumps(result)}]} for name, arguments, result in CALLS]
    for reply, success in ((TOOL_ONLY, False), (TABLE, True)):
        trajectory = attempt_trajectory({"steps": steps, "final_reply": reply})
        report = grader.evaluate(trajectory, INITIAL, FINAL, include_final_reply=True)
        assert report.error == "" and report.success is success


def _single_amount(amount, currency="USD"):
    return [{"check": "c", "assertion": "a", "quote": "q", "key": "ref",
             "fields": {"ref": "id", "gross": f"amount:{currency}"}, "expected": [{"ref": "R-1", "gross": amount}]}]


@pytest.mark.parametrize("reply,expected,currency,passed", [
    ("R-1: $120", 120, "USD", True),
    ("R-1: 120.00 USD", 120, "USD", True),
    ("R-1: usd 120", 120, "USD", True),
    ("R-1 - $120 - ok", 120, "USD", True),
    ("R-1: -$120", 120, "USD", False),
    ("R-1: $-120", 120, "USD", False),
    ("R-1: -120 USD", 120, "USD", False),
    ("R-1: -$120", -120, "USD", True),
    ("R-1: $120", -120, "USD", False),
    ("R-1: USD120", 120, "EUR", False),
    ("R-1: EUR120", 120, "EUR", True),
    ("R-1: €120", 120, "EUR", True),
    ("R-1: CA$120", 120, "USD", False),
    ("R-1: $120 EUR", 120, "USD", False),
    ("R-1: $1,120", 120, "USD", False),
    ("R-1: $1120", 120, "USD", False),
    ("R-1: $120.5", 120, "USD", False),
    ("R-1: $12,000.50", 12000.5, "USD", True),
    ("R-1: $1,20", 120, "USD", False),
    ("R-1: 120", 120, "USD", False),
    ("R-1 (code 120): $5", 120, "USD", False),
    ("R-120: $5", 120, "USD", False),
])
def test_amounts_compare_signed_decimal_values_in_the_stated_currency(reply, expected, currency, passed):
    assert evaluate_delivery(_single_amount(expected, currency), reply)["passed"] is passed


def test_amount_digits_inside_identifiers_and_timestamps_are_not_amounts():
    contract = _single_amount(0)
    assert evaluate_delivery(contract, "R-1 recorded 2026-03-12T00:00:00Z (ORD-2026-0000)")["passed"] is False
    assert evaluate_delivery(contract, "R-1 recorded 2026-03-12T00:00:00Z: $0")["passed"] is True


def test_per_row_instants_stay_with_their_rows():
    contract = [{"check": "c", "assertion": "a", "quote": "q", "key": "ref",
                 "fields": {"ref": "id", "paid_at": "instant"},
                 "expected": [{"ref": "R-1", "paid_at": "2026-03-12T14:00:00Z"},
                              {"ref": "R-2", "paid_at": "2026-03-13T09:30:00+00:00"}]}]
    right = "- R-2 paid 2026-03-13 04:30 EST\n- R-1 paid 12 March 2026, 2:00 pm UTC"
    swapped = "- R-1 paid 2026-03-13 09:30 UTC\n- R-2 paid 2026-03-12 14:00 UTC"
    assert evaluate_delivery(contract, right)["passed"] is True
    assert evaluate_delivery(contract, swapped)["passed"] is False


def test_a_wrong_value_on_a_row_line_is_not_rescued_by_a_later_note():
    contract = _single_amount(190)
    assert evaluate_delivery(contract, "- R-1: $170\n  - earlier draft said $190")["passed"] is False
    assert evaluate_delivery(contract, "- R-1\n  - gross $190")["passed"] is True
    assert evaluate_delivery(contract, "- R-1\n- R-9\n  - gross $190")["passed"] is False


def _rows(fields, rows, key="ref"):
    return [{"check": "c", "assertion": "a", "quote": "q", "key": key, "fields": fields, "expected": rows}]


@pytest.mark.parametrize("reply,passed", [
    ("R-1\nR-9: $190", False),
    ("- R-1\nR-9: $190", False),
    ("- R-1 (draft)\n  - $190", False),
    ("- R-1:\n  R-9 says $190", False),
    ("- R-1:\n  - gross $190", True),
])
def test_only_indented_lines_under_a_key_only_list_item_continue_its_row(reply, passed):
    assert evaluate_delivery(_single_amount(190), reply)["passed"] is passed


@pytest.mark.parametrize("reply,passed", [
    ("R-1: $190 or $170", False),
    ("R-1: $190, refunded $75", False),
    ("R-1: $190 (about €175)", True),
    ("R-1: $170\nR-1: $190", False),
    ("R-1: ($190)", False),
    ("- R-1\n  - gross $190\n\nTotal: $265.", True),
])
def test_a_row_stating_two_values_for_one_amount_fails(reply, passed):
    assert evaluate_delivery(_single_amount(190), reply)["passed"] is passed


def test_accounting_parentheses_are_never_read_as_either_sign():
    assert evaluate_delivery(_single_amount(-190), "R-1: ($190)")["passed"] is False
    assert evaluate_delivery(_single_amount(-190), "R-1: -$190")["passed"] is True


def test_a_row_stating_two_instants_fails():
    contract = _rows({"ref": "id", "at": "instant"}, [{"ref": "R-1", "at": "2026-03-12T14:00:00Z"}])
    assert evaluate_delivery(contract, "R-1 at 2026-03-12 14:00 UTC")["passed"] is True
    assert evaluate_delivery(contract, "R-1 at 2026-03-12 14:00 UTC, retried 2026-03-12 15:00 UTC")["passed"] is False


def test_statuses_compare_without_case_or_separator_differences():
    contract = _rows({"ref": "id", "status": "status"},
                     [{"ref": "R-1", "status": "open"}, {"ref": "R-2", "status": "OPEN"},
                      {"ref": "R-3", "status": "on_hold"}])
    assert evaluate_delivery(contract, "R-1: Open\nR-2: open\nR-3: On hold")["passed"] is True
    assert evaluate_delivery(contract, "R-1: open\nR-2: on hold\nR-3: open")["passed"] is False


@pytest.mark.parametrize("reply,passed", [
    ("R-1: not open, it is closed", False),
    ("R-1 is no longer open", False),
    ("R-1: open (not void)", True),
])
def test_a_negated_status_is_not_delivered(reply, passed):
    contract = _rows({"ref": "id", "status": "status"},
                     [{"ref": "R-1", "status": "open"}, {"ref": "R-2", "status": "void"}])
    assert evaluate_delivery(contract, reply + "\nR-2: void")["passed"] is passed


@pytest.mark.parametrize("key", [190, "190"])
def test_numeric_identifiers_do_not_hide_an_equal_amount(key):
    contract = _rows({"ref": "id", "gross": "amount:USD"}, [{"ref": key, "gross": 190}])
    assert evaluate_delivery(contract, "190: $190")["passed"] is True
    assert evaluate_delivery(contract, "190: $191")["passed"] is False
    assert evaluate_delivery(contract, "$190")["passed"] is False


@pytest.mark.parametrize("header,passed", [
    ("Gross (USD)", True), ("Gross ($)", True), ("Gross (US$)", True), ("Gross (C$)", False),
    ("Gross (CA$)", False), ("Gross (A$)", False), ("Gross ($, €)", False), ("Gross (USD/EUR)", False),
])
def test_a_table_header_must_name_only_the_frozen_currency(header, passed):
    reply = f"| Ref | {header} |\n|---|---|\n| R-1 | **190.00** |"
    assert evaluate_delivery(_single_amount(190), reply)["passed"] is passed


def _binding(fields, rows, key="ref", request="tell me each ref with its facts"):
    return validate_binding({
        "assertions": [{"id": "a", "op": "rows_equal", "scope": "rows", "fields": sorted(rows[0]),
                        "expected": rows, "sources": [{"kind": "request", "quote": request}]}],
        "allowed_variation": "None.",
        "answer_facts": [{"assertion": "a", "quote": request, "key": key, "fields": fields}],
    }, request)


@pytest.mark.parametrize("fields,rows", [
    ({"ref": "id", "gross": "amount:USD", "refund": "amount:USD"}, [{"ref": "R-1", "gross": 190, "refund": 75}]),
    ({"ref": "id", "pay": "status", "ship": "status"}, [{"ref": "R-1", "pay": "open", "ship": "held"}]),
    ({"ref": "id", "paid": "instant", "sent": "instant"},
     [{"ref": "R-1", "paid": "2026-03-12T14:00:00Z", "sent": "2026-03-13T14:00:00Z"}]),
    ({"ref": "id", "parent": "id"}, [{"ref": "R-1", "parent": "R-2"}, {"ref": "R-2", "parent": "R-1"}]),
])
def test_two_requested_facts_a_reply_cannot_tell_apart_are_rejected_at_authoring(fields, rows):
    with pytest.raises(ModelOutputValidationError, match="cannot show which"):
        _binding(fields, rows)
    assert _binding(dict(list(fields.items())[:-1]), rows)


def test_requested_facts_of_the_same_rows_in_two_checks_must_be_distinguishable():
    gross = _binding({"ref": "id", "gross": "amount:USD"}, [{"ref": "R-1", "gross": 190}])
    refund = _binding({"ref": "id", "refund": "amount:USD"}, [{"ref": "R-1", "refund": 75}])
    other = _binding({"ref": "id", "refund": "amount:USD"}, [{"ref": "R-2", "refund": 75}])
    validate_binding_paths({"gross": {"binding": gross}, "refund": {"binding": other}}, {})
    with pytest.raises(ModelOutputValidationError, match="gross/a.gross and refund/a.refund both type amount:USD"):
        validate_binding_paths({"gross": {"binding": gross}, "refund": {"binding": refund}}, {})


def _facts(**change):
    fact = deepcopy(ANSWER_FACTS[0])
    fact.update(change)
    return [fact, deepcopy(ANSWER_FACTS[1])]


@pytest.mark.parametrize("facts,message", [
    ([], "nonempty list"),
    (_facts(quote="tell me the totals"), "quote the request"),
    (_facts(assertion="missing"), "rows_equal or rows_include"),
    (_facts(fields={"order_reference": "id", "total_usd": "amount"}), "amount:<code>"),
    (_facts(fields={"order_reference": "id", "total_usd": "amount:XYZ"}), "amount:<code>"),
    (_facts(fields={"order_reference": "id", "seats": "status"}), "fields must map"),
    (_facts(fields={"order_reference": "id", "status": "instant"}), "explicit zone"),
    (_facts(key="status"), "typed id"),
    (_facts(key=None), "one-row summary without id fields"),
    ([deepcopy(ANSWER_FACTS[0]), {**ANSWER_FACTS[1], "fields": {"source_code": "id", "read_at": "instant"}}],
     "one-row summary without id fields"),
    ([*_facts(), deepcopy(ANSWER_FACTS[0])], "appears twice"),
    ([{**ANSWER_FACTS[0], "note": "x"}], "exactly assertion, quote, key and fields"),
])
def test_invalid_answer_facts_are_rejected_at_authoring(facts, message):
    with pytest.raises(ModelOutputValidationError, match=message):
        validate_evidence(raw_evidence(facts), SPEC, REQUEST, require_bindings=True, tools=TOOLS)


def test_answer_facts_need_literal_rows_and_a_zoned_instant():
    evidence = raw_evidence()
    evidence["worksheet"]["binding"]["assertions"][1]["expected"][0]["read_at"] = "2026-03-12T14:00:00"
    with pytest.raises(ModelOutputValidationError, match="explicit zone"):
        validate_evidence(evidence, SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    evidence = raw_evidence()
    evidence["worksheet"]["binding"]["assertions"][0]["expected"] = []
    evidence["worksheet"]["binding"]["assertions"][0]["op"] = "rows_equal"
    with pytest.raises(ModelOutputValidationError, match="dynamic expected"):
        validate_evidence(evidence, SPEC, REQUEST, require_bindings=True, tools=TOOLS)


def test_bound_contract_freezes_exactly_the_requested_projection():
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    contract = contract_from_bindings({key: entry["binding"] for key, entry in evidence.items()})
    assert [(item["check"], item["assertion"], item["key"]) for item in contract] == [
        ("worksheet", "worksheet_rows", "order_reference"), ("worksheet", "worksheet_instant", None)]
    assert contract[1]["expected"] == [{"read_at": READ_AT}]


def _trial(key, reply, *, provenance, judge, read=True):
    trajectory = events(reply) if read else [event for event in events(reply) if event["name"] != CALLS[1][0]]
    return {
        "id": key, "provenance": provenance, "trajectory": trajectory, "final_state": deepcopy(FINAL),
        "state_diff": key, "judge_decision": judge, "request_satisfied": True if judge else None,
        "check_results": {"relink": True, "worksheet": judge},
        "target_check_ids": ["relink", "worksheet"] if judge else ["worksheet"],
    }


def _qualification_context(reference_reply=TABLE):
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    return GradeGenContext(
        id="answer-delivery", query=REQUEST, spec=deepcopy(SPEC), evidence=evidence,
        initial_state=deepcopy(INITIAL),
        trials=[_trial("reference", reference_reply, provenance="reference", judge=True),
                _trial("alternative", TOOL_ONLY, provenance="alternative", judge=True),
                _trial("near_miss_worksheet", TOOL_ONLY, provenance="near_miss", judge=False, read=False)],
        noop_check_results={"relink": False, "worksheet": False},
        input_identity={"algorithm": "sha256", "digest": "1" * 64}, review={"accepted": True},
    )


def test_qualification_rejects_a_reference_whose_reply_omits_requested_facts():
    validate_context(_qualification_context(TABLE))
    with pytest.raises(ValueError, match="omits requested answer facts"):
        validate_context(_qualification_context(TOOL_ONLY))


def test_qualification_calibrates_state_labels_while_reports_carry_the_delivery_outcome():
    context = _qualification_context()
    validate_context(context)
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_grade_spec(context.grade_spec, OBSERVER, drift={})
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert context.validation_findings == []
    reports = context.grade_reports
    assert reports["reference"].success is True and reports["reference"].delivery["passed"] is True
    alternative = reports["alternative"]
    assert alternative.state_success is True and alternative.success is False
    assert alternative.delivery["passed"] is False
    assert reports["near_miss_worksheet"].state_success is False


def _review(answer_fields=None):
    return {
        "checks": [{"check_id": "relink", "verdict": "ok", "problem": ""},
                   {"check_id": "worksheet", "verdict": "ok", "problem": ""}],
        "request_gaps": [],
    }


REQUESTED = {"worksheet": {"worksheet_rows": ["order_reference", "total_usd", "status"],
                           "worksheet_instant": ["read_at"]}}


def test_review_accepts_requested_facts_frozen_for_the_reply():
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    assert parse_review(_review(REQUESTED), SPEC, REQUEST, evidence)["accepted"] is True


def test_review_routes_missing_reply_facts_without_a_per_sentence_ledger():
    evidence = validate_evidence(raw_evidence(None), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    payload = _review()
    payload["checks"][1].update(verdict="propose", problem="No answer_facts deliver the explicitly requested worksheet rows.")
    result = parse_review(payload, SPEC, REQUEST, evidence)
    assert not result["accepted"]
    assert result["feedback"][0]["check_id"] == "worksheet"


def test_reference_reply_without_requested_facts_goes_back_to_propose_before_paid_review():
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    require_reference_delivery(evidence, [{"role": "user", "content": REQUEST}, *host_messages(TABLE)])
    task = Task(query=REQUEST, spec=SPEC, construction={"evidence": evidence},
                reference=Attempt(trajectory=[{"role": "user", "content": REQUEST}, *host_messages(TOOL_ONLY)]))
    context = type("Context", (), {"current_turn": type("Turn", (), {"init_state": INITIAL})()})()
    result = asyncio.run(judge_candidate(None, context, task))
    assert result["accepted"] is False and result["route"] == "propose"
    assert "reference_reply does not state the requested answer facts" in result["feedback"][0]["evidence"]


WILLOW_OBSERVER = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if any(event["name"] == "final_reply" for event in trajectory):
        raise ValueError("the generated observer received the final reply")
    return [{"receipt_id": row["receipt_id"], "status": row["status"], "recorded_at": row["recorded_at"],
             "@record": row["@record"]}
            for name in ("chick_receipts", "feed_receipts")
            for row in table(final_state, name, env="WillowBendFarm").values()]
'''
WILLOW_ASK = "tell me each receipt reference with its status and when it was recorded"
WILLOW_REPLY = ("Recorded both receipts:\n- CPR-0001: ACTIVE, recorded 2026-09-07 13:00 UTC\n"
                "- FR-0001: active, recorded Sep 7, 2026 at 9:00 AM EDT")


@pytest.fixture
def willow_manager(tmp_path):
    # This delivery fixture owns its receipt schema; exporter-version fixtures deliberately
    # use a smaller numeric-only farm and are not valid receipt-grading artifacts.
    source = tmp_path / "WillowBendFarm.py"
    source.write_text('''from pydantic import BaseModel, Field
from src.utils.decorator import tool

class FarmState(BaseModel):
    current_time: str = "2026-09-07T13:00:00+00:00"
    chick_receipts: dict[str, dict] = Field(default_factory=dict)
    feed_receipts: dict[str, dict] = Field(default_factory=dict)

DATABASE_SCHEMA = [FarmState]

class WillowBendFarm:
    def __init__(self, config):
        self.config = FarmState(**config)

    @tool
    def record_chick_placement(self) -> dict:
        """Record custody of the arrived chicks."""
        row = {"receipt_id": "CPR-0001", "status": "ACTIVE", "recorded_at": self.config.current_time}
        self.config.chick_receipts[row["receipt_id"]] = row
        return row

    @tool
    def record_feed_receipt(self) -> dict:
        """Record custody of the arrived feed."""
        row = {"receipt_id": "FR-0001", "status": "ACTIVE", "recorded_at": self.config.current_time}
        self.config.feed_receipts[row["receipt_id"]] = row
        return row

TOOL_CLASS = WillowBendFarm
''', encoding="utf-8")
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    assert manager.register_server("WillowBendFarm", str(source))
    try:
        yield manager
    finally:
        manager.shutdown()


def _willow_with_answer_facts(willow_manager):
    query = "Record custody of the chicks and feed. Then " + WILLOW_ASK + "."
    clock = "2026-09-07T13:00:00+00:00"
    opening = {"WillowBendFarm": willow_manager.default_world("WillowBendFarm")}
    final = deepcopy(opening)
    receipts = [{"receipt_id": "CPR-0001", "status": "ACTIVE", "recorded_at": clock},
                {"receipt_id": "FR-0001", "status": "ACTIVE", "recorded_at": clock}]
    calls = [{"name": "willowbendfarm_record_chick_placement", "arguments": {}},
             {"name": "willowbendfarm_record_feed_receipt", "arguments": {}}]
    for collection, row in zip(("chick_receipts", "feed_receipts"), receipts):
        final["WillowBendFarm"][collection] = {row["receipt_id"]: row}
    task = {"candidate_index": 0, "query": query, "covered": ["phase_0"], "validity_status": "valid", "grade_trustworthy": True,
            "spec": asdict(TaskSpec(goal="Record custody", rationale="Record the two arrived shipments", levers=[
                {"lever": "implicit_reference", "realization": "Resolve arrived shipments"},
                {"lever": "affected_set", "realization": "Both chicks and feed require receipts"}], checks=[
                    TaskCheck("custody", "subgoal", query, "state", "Omit a receipt")])),
            "reference": {"termination_reason": "assistant_final", "grade_score": 1.0,
                "judge": {"decision": True, "request_satisfied": True, "check_results": {"custody": True}},
                "final_state": final, "trajectory": [{"role": "user", "content": query},
                    {"role": "assistant", "content": "", "tools": calls},
                    {"role": "tool", "content": "", "tools": [
                        {"name": call["name"], "result": json.dumps(row)} for call, row in zip(calls, receipts)]},
                    {"role": "assistant", "content": WILLOW_REPLY}]},
            "construction": {"tool_calls": [{"id": f"receipt_{i}", "tool": c["name"], "arguments": {}}
                                              for i, c in enumerate(calls)]}}
    turn = {"phase": "phase_0", "start_time": clock, "end_time": clock, "init_state": opening,
            "final_state": final, "next_state": final, "tasks": [task], "best_task": task}
    sample = {"id": "delivery-willow", "status": "finalized", "outcome": "succeeded", "error": "",
              "envs": ["WillowBendFarm"], "persona": "Farm clerk", "scenarios": [{
                  "narrative": "Farm intake", "start_time": clock, "end_time": clock, "state": opening,
                  "final_state": final, "phases": [{"id": "phase_0", "envs": ["WillowBendFarm"],
                      "status": "done", "skip_reason": "", "event": {"description": "Shipments arrived",
                          "scheduled_at": clock, "situation": "Record custody"}}], "turns": [turn]}]}
    binding = validate_binding({
        "assertions": [{
            "id": "receipts", "op": "rows_equal", "scope": "custody receipts recorded for this placement and ticket",
            "fields": ["receipt_id", "status", "recorded_at"],
            "expected": [{"receipt_id": "CPR-0001", "status": "ACTIVE", "recorded_at": "2026-09-07T13:00:00+00:00"},
                         {"receipt_id": "FR-0001", "status": "ACTIVE", "recorded_at": "2026-09-07T13:00:00+00:00"}],
            "sources": [{"kind": "request", "quote": "Record custody of the chicks and feed"}],
        }],
        "allowed_variation": "Either receipt may be recorded first.",
        "answer_facts": [{"assertion": "receipts", "quote": WILLOW_ASK, "key": "receipt_id",
                          "fields": {"receipt_id": "id", "status": "status", "recorded_at": "instant"}}],
    }, task["query"])
    task["construction"]["evidence"] = {"custody": {"task_description": WILLOW_ASK, "binding": binding}}
    spec = GradeSpec(subgoals=[CheckSpec("custody", WILLOW_ASK, binding)])
    task["grade_fcn"] = bind_grade_spec(spec, WILLOW_OBSERVER)
    task["grade_spec"] = asdict(spec)
    task["reference"]["trajectory"][-1]["content"] = WILLOW_REPLY
    task["construction"]["input_identity"] = candidate_input_identity(
        willow_manager, opening=opening, query=query, spec=task["spec"], evidence=task["construction"]["evidence"],
        tool_calls=task["construction"]["tool_calls"], history="No previous conversation.",
        opening_time=clock, active_envs=["WillowBendFarm"], exporter_version=1)
    task["construction"]["qualification"] = dict(
        status="qualified", contract_sha256=sha256_json(task["spec"]),
        input_sha256=task["construction"]["input_identity"]["digest"],
        grade_spec_sha256=sha256_json(task["grade_spec"]),
        grade_fcn_sha256=hashlib.sha256(task["grade_fcn"].encode()).hexdigest(),
        evidence_sha256=qualification_evidence_digest(task),
    )
    assert qualification_problem(task) is None
    return sample, task


@pytest.mark.parametrize("threaded", [False, True])
def test_frozen_legacy_answer_fact_artifact_is_enforced_after_save_export_and_reward(tmp_path, monkeypatch, willow_manager,
                                                                         threaded):
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    sample, task = _willow_with_answer_facts(willow_manager)
    folder = tmp_path / "answer-facts-willow"
    save_task(sample, folder, willow_manager)
    rows = process_data.convert_to_slime_format(process_data.load_query_sample(folder))
    assert len(rows) == 1 and rows[0]["metadata"]["grade_fcn"] == task["grade_fcn"]
    metadata = rows[0]["metadata"]

    def score(reply):
        executed = deepcopy(task["reference"]["trajectory"][1:])
        executed[-1]["content"] = reply
        info = {"grade_fcn": metadata["grade_fcn"], "initial_state": metadata["initial_state"],
                "rollout_state": metadata["final_state"], "executed_trajectory": executed}

        def compute():
            return reward.compute_tool_reward_fcn("tool_agent", "", [], info, tool_format="qwen3_coder",
                                                  apply_penalty=False)
        return asyncio.run(asyncio.to_thread(compute)) if threaded else compute()

    delivered, tool_only = score(WILLOW_REPLY), score("Recorded chick placement and feed receipt.")
    assert delivered["graded"] == tool_only["graded"] == 1.0
    assert delivered["success"] == 1.0 and delivered["score"] == 1.0
    assert tool_only["success"] == 0.0 and tool_only["score"] == pytest.approx(0.5)


def test_frozen_legacy_grader_scores_identically_with_or_without_a_reply():
    source = '''
CONSTRAINTS = []
SUBGOALS = [{"id": "relink", "description": "Correct the household association"}]
def evaluate(trajectory, initial_state, final_state):
    owner = final_state["SyntheticDesk"]["orders"]["ORD-7103"]["household_reference"]
    return {"constraints": [], "subgoals": [{"id": "relink", "passed": owner == "HH-22", "evidence": {"owner": owner}}]}
'''
    grader = compile_grade_fcn(source)
    digest = hashlib.sha256(source.encode()).hexdigest()
    assert compile_grade_fcn(source).delivery is None
    assert grader.delivery is None
    trajectory = events(TABLE)
    silent = events(None)
    reports = [grader.evaluate(trajectory, INITIAL, FINAL).to_dict(), grader.evaluate(silent, INITIAL, FINAL).to_dict(),
               grader.evaluate(trajectory, INITIAL, FINAL, include_final_reply=True).to_dict()]
    assert reports[0] == reports[1] == reports[2]
    assert hashlib.sha256(source.encode()).hexdigest() == digest
    assert "delivery" not in reports[0] and reports[0]["success"] is True


def test_keyless_scalar_amount_and_number_use_explicit_field_labels_without_false_positives():
    reserve_contract = _rows({"reserve_usd": "amount:USD"}, [{"reserve_usd": 11300.0}], key=None)
    assert evaluate_delivery(reserve_contract, "Fees: $200\nReserve: $11,300")["passed"] is True
    assert evaluate_delivery(
        reserve_contract,
        "Operating balance: $479,352.00.\n- **Reserve = $11,300.00**, which exceeds your $10,000.00 per-entry limit by $1,300.00.",
    )["passed"] is True
    # Must-fail anti-gaming cases
    assert evaluate_delivery(reserve_contract, "Fees: $11,300\nReserve: $200")["passed"] is False
    assert evaluate_delivery(reserve_contract, "Reserve: $11,300\nReserve: $200")["passed"] is False
    assert evaluate_delivery(reserve_contract, "Reserve: $11,300\nCorrection: $200")["passed"] is False
    assert evaluate_delivery(reserve_contract, "Fees: $11,300")["passed"] is False

    bytes_contract = _rows({"retained_bytes": "number:bytes"}, [{"retained_bytes": 55560000000}], key=None)
    assert evaluate_delivery(bytes_contract, "Deleted bytes: 42 bytes\nRetained bytes: 55,560,000,000 bytes")["passed"] is True
    assert evaluate_delivery(bytes_contract, "Deleted bytes: 55,560,000,000 bytes\nRetained bytes: 42 bytes")["passed"] is False
    assert evaluate_delivery(bytes_contract, "Retained bytes: 55,560,000,000 records")["passed"] is False

    reimb_contract = _rows({"reimbursement_total": "amount:USD"}, [{"reimbursement_total": 974.5}], key=None)
    assert evaluate_delivery(reimb_contract, "Tax: $25\nReimbursement total: $974.50")["passed"] is True
    assert evaluate_delivery(
        reimb_contract,
        "Removed receipt ($32.00).\n\n**Reimbursement going to Jordan**\n- Batch: RB-1\n- Amount: **$974.50**",
    )["passed"] is True
    assert evaluate_delivery(reimb_contract, "Reimbursement total: $974.50 (or $947.50)")["passed"] is False
    assert evaluate_delivery(reimb_contract, "Reimbursement total: EUR 974.50")["passed"] is False


def test_markdown_atx_heading_with_single_row_key_binds_its_list_body_safely():
    contract = _rows({"block_id": "id", "hives_required": "number:hives"},
                     [{"block_id": "BLOCK-SC-264", "hives_required": 154}], key="block_id")
    good = "## 2. Revised requirement — BLOCK-SC-264\n- **New requirement: 154 hives**"
    assert evaluate_delivery(contract, good)["passed"] is True
    # Each mutation must fail independently
    assert evaluate_delivery(contract, "## 2. Revised requirement — BLOCK-SC-264\n## Other block\n- **New requirement: 154 hives**")["passed"] is False
    assert evaluate_delivery(contract, "## 2. Revised requirement — BLOCK-SC-264 / BLOCK-SC-999\n- **New requirement: 154 hives**")["passed"] is False
    assert evaluate_delivery(contract, good + "\n- Correction: 145 hives")["passed"] is False


def test_keyed_row_sentence_scoping_and_foreign_metric_masking_preserve_anti_gaming():
    inv_contract = _rows({"invoice_id": "id", "open_balance": "amount:USD"},
                         [{"invoice_id": "INV-2026-0132", "open_balance": 1750.0}], key="invoice_id")
    assert evaluate_delivery(inv_contract, "**INV-2026-0132 remains open $1,750.00** (cash applied $0.00)")["passed"] is True
    assert evaluate_delivery(inv_contract, "INV-2026-0132 remains open $1,750.00. Aging total: $5,000.")["passed"] is True
    assert evaluate_delivery(inv_contract, "INV-2026-0132 remains open $1,750.00\nINV-2026-0132 has a $5,000 limit.")["passed"] is True
    # Must-fail anti-gaming cases
    assert evaluate_delivery(inv_contract, "INV-2026-0132 remains open $0.00 (cash applied $1,750.00)")["passed"] is False
    assert evaluate_delivery(inv_contract, "INV-2026-0132 has a $1,750 limit.")["passed"] is False
    assert evaluate_delivery(inv_contract, "INV-2026-0132 remains open $1,750.00 (or $0.00)")["passed"] is False
    assert evaluate_delivery(inv_contract, "INV-2026-0132 remains open $1,750.00. Correction: $0.00.")["passed"] is False
    # Standalone alternative hedging must still fail
    assert evaluate_delivery(_single_amount(190), "R-1: $190.00 (or $170.00)")["passed"] is False


def test_codex_review_edge_cases_for_delivery_scoping_and_corrections():
    from src.rewards.answer_delivery import diagnose_delivery_missing

    reserve_contract = _rows({"reserve_usd": "amount:USD"}, [{"reserve_usd": 11300.0}], key=None)
    # P1 #1: Same-line correction must fail
    assert evaluate_delivery(reserve_contract, "Reserve: $11,300. Correction: $200")["passed"] is False
    # Semicolon-separated assignments on one line
    assert evaluate_delivery(reserve_contract, "Fees: $200; Reserve: $11,300")["passed"] is True
    # P1 #4: Corrections bind only to the metric they revise
    assert evaluate_delivery(reserve_contract, "Fees: $200\nCorrection: $11,300")["passed"] is False
    assert evaluate_delivery(reserve_contract, "Reserve: $11,300\n- Correction: $200")["passed"] is False
    assert evaluate_delivery(reserve_contract, "Reserve: $11,300\nCorrection: fees are $200")["passed"] is True
    # P2 #5: Neutral answer prefix keeps single-value fallback
    assert evaluate_delivery(reserve_contract, "Answer: $11,300")["passed"] is True
    # P2 #8: Keyless missing diagnostic never claims row_key_not_found
    diags = diagnose_delivery_missing(reserve_contract, "Fees: $11,300")
    assert len(diags) == 1 and diags[0]["reason"] == "missing_or_untyped_value_in_scope"

    # P1 #2: Same-row facts & contradictions across sentence boundaries stay intact
    assert evaluate_delivery(_single_amount(190), "R-1 is open. Its balance is $190.")["passed"] is True
    assert evaluate_delivery(_single_amount(190), "R-1: $190. The actual balance is $170.")["passed"] is False

    # P1 #3: Shared row key across two contract entries keeps indented continuation working
    shared_contract = [
        {"check": "c1", "assertion": "a1", "quote": "q", "key": "ref",
         "fields": {"ref": "id", "status": "status"}, "expected": [{"ref": "R-1", "status": "open"}]},
        {"check": "c2", "assertion": "a2", "quote": "q", "key": "ref",
         "fields": {"ref": "id", "gross": "amount:USD"}, "expected": [{"ref": "R-1", "gross": 190.0}]},
    ]
    assert evaluate_delivery(shared_contract, "- R-1\n  - open, $190")["passed"] is True

    # P2 #6: Comparisons ("$190 below the limit") are NOT masked as limit assignments
    assert evaluate_delivery(_single_amount(190), "R-1 balance: $190 below the limit")["passed"] is True

    # P2 #7: Multi-word field names require distinguishing modifiers ("Opening balance" != "remaining_balance")
    rem_contract = _rows({"remaining_balance": "amount:USD"}, [{"remaining_balance": 190.0}], key=None)
    assert evaluate_delivery(rem_contract, "Opening balance: $190\nFees: $25")["passed"] is False
    assert evaluate_delivery(rem_contract, "Remaining balance: $190\nFees: $25")["passed"] is True


@pytest.mark.parametrize("context", ["on 2026-07-17", "at 09:30", "at 09:30:10 PM"])
def test_legacy_bare_numbers_ignore_only_unambiguous_dates_and_times(context):
    assert _numbers(f"{context}; value = 31.8425", None) == [Decimal("31.8425")]
    assert _numbers(context, None) == []


def test_legacy_bare_numeric_delivery_keeps_competing_quantities_ambiguous():
    contract = [{"check": "settle", "assertion": "facts", "quote": "Tell me the NAV", "key": "ref",
                 "fields": {"ref": "id", "nav": "number"},
                 "expected": [{"ref": "STL-2026-000032", "nav": 31.8425}]}]
    reply = "Settled STL-2026-000032 (240 units on 2026-07-17) at 31.8425 NAV ($7,642.20)."
    # The frozen bare-number contract cannot establish that 240 units is a
    # foreign metric, so do not discard it merely to make the NAV answer pass.
    assert not evaluate_delivery(contract, reply)["passed"]
    clean = reply.replace("240 units on ", "on ")
    assert evaluate_delivery(contract, clean)["passed"]
    assert not evaluate_delivery(contract, clean.replace("31.8425", "31.8426"))["passed"]
    assert not evaluate_delivery(contract, reply.replace("31.8425 NAV", ""))["passed"]


@pytest.mark.parametrize("reply", ["Total: 3 items.", "3 records", "Total: 3 people"])
def test_frozen_legacy_count_accepts_its_sole_value_with_units(reply):
    contract = [{"check": "count", "assertion": "facts", "quote": "Tell me the count", "key": None,
                 "fields": {"total": "number"}, "expected": [{"total": 3}]}]
    assert evaluate_delivery(contract, reply)["passed"]
    assert not evaluate_delivery(contract, reply.replace("3", "4"))["passed"]
    assert not evaluate_delivery(contract, reply + " Another quantity: 4 units.")["passed"]
    assert not evaluate_delivery(contract, reply + " Correction: 4 units.")["passed"]


def test_foreign_currency_note_does_not_disable_usd_table_fallback():
    contract = [{"check": "audit", "assertion": "facts", "quote": "Give the amount", "key": "ref",
                 "fields": {"ref": "id", "total": "amount:USD"},
                 "expected": [{"ref": "ORD-3", "total": 125}]}]
    reply = "| Ref | Total USD | Note |\n| --- | --- | --- |\n| ORD-3 | 125 | EUR 9 comparison |"
    assert evaluate_delivery(contract, reply)["passed"]
    assert not evaluate_delivery(contract, reply.replace("| 125 |", "| 124 |"))["passed"]
    assert not evaluate_delivery(contract, reply.replace("EUR 9", "USD 9"))["passed"]
