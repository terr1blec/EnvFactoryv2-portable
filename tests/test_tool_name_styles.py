"""SFT tool-name style diversity: renderers, exporter integration, and validation."""
from collections import Counter
from copy import deepcopy
import json
import subprocess
from pathlib import Path

import pytest

from src.data import process_data as exporter
from src.data import tool_name_styles as tns
from src.data.validate_data import Report, validate_package, validate_sft

ROOT = Path(__file__).resolve().parents[1]


def _tool(name: str, props: dict | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": f"Run {name}.",
            "parameters": {"type": "object", "properties": props or {}},
        },
    }


SERVERS = ["HRRecords", "AccessRequests", "ExportComplianceDesk", "Payables"]
MENU = [
    _tool("hrrecords_get_employee", {"employee_id": {"type": "string"}}),
    _tool("hrrecords_list_records"),
    _tool("accessrequests_list_records"),
    _tool("accessrequests_approve_request", {"request_id": {"type": "string"}}),
    _tool("exportcompliancedesk_check_compliance", {"shipment_id": {"type": "string"}}),
    _tool("payables_final"),  # reserved control word when stripped to bare
]


def _single_style_config(style: str, seed: int = 42) -> tns.ToolNameStyleConfig:
    return tns.parse_tool_name_style_config({
        "tool_name_style_policy": "diverse_v1",
        "tool_name_style_weights": {style: 1.0},
        "tool_name_style_seed": seed,
    })


def test_default_diverse_v1_weights_match_40_15_15_15_15():
    cfg = tns.parse_tool_name_style_config({"tool_name_style_policy": "diverse_v1"})
    assert cfg.effective_weights() == {
        "snake_lower": pytest.approx(0.40),
        "kebab_server": pytest.approx(0.15),
        "bare_unique": pytest.approx(0.15),
        "camel_server": pytest.approx(0.15),
        "mixed_menu": pytest.approx(0.15),
    }
    counts = Counter(tns.choose_style(cfg, key=f'row:{i}') for i in range(10000))
    assert abs(counts['snake_lower'] / 10000 - 0.40) < 0.015
    for style in ('kebab_server', 'bare_unique', 'camel_server', 'mixed_menu'):
        assert abs(counts[style] / 10000 - 0.15) < 0.015
    # Deterministic across repeated calls.
    assert [tns.choose_style(cfg, key=f'row:{i}') for i in range(50)] == [
        tns.choose_style(cfg, key=f'row:{i}') for i in range(50)
    ]


def test_parse_weights_formats_and_errors():
    parsed = tns.parse_tool_name_style_weights("snake_lower=40, kebab_server=15, bare_unique=15, camel_server=15, mixed_menu=15")
    assert parsed["snake_lower"] == pytest.approx(0.40)
    assert parsed["mixed_menu"] == pytest.approx(0.15)
    parsed_json = tns.parse_tool_name_style_weights('{"bare_unique": 1, "kebab_server": 1}')
    assert parsed_json["bare_unique"] == pytest.approx(0.5)
    assert parsed_json["kebab_server"] == pytest.approx(0.5)
    assert parsed_json["snake_lower"] == 0.0

    for bad in (
        {"unknown_style": 1.0},
        {"snake_lower": -0.1, "kebab_server": 1.0},
        {"snake_lower": 0.0},
        "not_a_pair",
        "snake_lower=1,snake_lower=2",
        "",
    ):
        with pytest.raises(ValueError):
            tns.parse_tool_name_style_weights(bad)

    with pytest.raises(ValueError, match="diverse_v1"):
        tns.parse_tool_name_style_config({"tool_name_style_policy": "fixed", "tool_name_style_weights": {"bare_unique": 1.0}})


def test_five_styles_render_expected_names_and_fallbacks():
    # 1. snake_lower: identity
    p_snake = tns.build_style_plan(MENU, SERVERS, config=_single_style_config("snake_lower"), key="k")
    assert p_snake.renamed_tools == 0
    assert p_snake.name_map["hrrecords_get_employee"] == "hrrecords_get_employee"

    # 2. kebab_server: PascalCase & acronyms split into kebab-case
    p_kebab = tns.build_style_plan(MENU, SERVERS, config=_single_style_config("kebab_server"), key="k")
    assert p_kebab.name_map["hrrecords_get_employee"] == "hr-records-get_employee"
    assert p_kebab.name_map["exportcompliancedesk_check_compliance"] == "export-compliance-desk-check_compliance"
    assert p_kebab.name_map["payables_final"] == "payables-final"

    # 3. bare_unique: unique methods -> bare; colliding & reserved -> fallback to canonical
    p_bare = tns.build_style_plan(MENU, SERVERS, config=_single_style_config("bare_unique"), key="k")
    assert p_bare.name_map["hrrecords_get_employee"] == "get_employee"
    assert p_bare.name_map["accessrequests_approve_request"] == "approve_request"
    assert p_bare.name_map["exportcompliancedesk_check_compliance"] == "check_compliance"
    assert p_bare.name_map["hrrecords_list_records"] == "hrrecords_list_records"
    assert p_bare.name_map["accessrequests_list_records"] == "accessrequests_list_records"
    assert p_bare.name_map["payables_final"] == "payables_final"
    assert p_bare.bare_fallbacks == 3

    # 4. camel_server: preserves authentic PascalCase & acronyms
    p_camel = tns.build_style_plan(MENU, SERVERS, config=_single_style_config("camel_server"), key="k")
    assert p_camel.name_map["hrrecords_get_employee"] == "HRRecords_get_employee"
    assert p_camel.name_map["exportcompliancedesk_check_compliance"] == "ExportComplianceDesk_check_compliance"
    assert p_camel.name_map["payables_final"] == "Payables_final"

    # 5. mixed_menu: >=2 active styles across multiple keys, case-fold unique
    cfg_mixed = _single_style_config("mixed_menu")
    for i in range(20):
        p_mix = tns.build_style_plan(MENU, SERVERS, config=cfg_mixed, key=f'mix:{i}')
        active = [s for s, c in p_mix.tool_style_counts.items() if c > 0]
        assert len(active) >= 2
        rendered = list(p_mix.name_map.values())
        assert len({n.lower() for n in rendered}) == len(rendered)


def test_mixed_menu_guarantees_two_styles_even_when_all_methods_collide():
    colliding = [
        _tool("hrrecords_list_records"),
        _tool("accessrequests_list_records"),
    ]
    cfg_mixed = _single_style_config("mixed_menu")
    for i in range(30):
        plan = tns.build_style_plan(colliding, SERVERS, config=cfg_mixed, key=f'col:{i}')
        active = [s for s, c in plan.tool_style_counts.items() if c > 0]
        assert len(active) >= 2


def test_kebab_server_respects_length_guard():
    long_server = "ArkansasRiverEngineeringComplianceDesk"
    long_method = "retransmit_determination_version_audit"
    canonical = f"{long_server.lower()}_{long_method}"
    plan = tns.build_style_plan(
        [_tool(canonical)], [long_server], config=_single_style_config("kebab_server"), key="len",
    )
    rendered = plan.name_map[canonical]
    assert len(rendered) <= max(64, len(canonical))
    assert rendered == f"{long_server.lower()}-{long_method}"


def _make_attempt(emp_id: str = "E-1") -> dict:
    return {
        "judge": {"decision": True},
        "termination_reason": "assistant_final",
        "trajectory": [
            {"role": "user", "content": f"Check employee {emp_id} and shipment S-1."},
            {
                "role": "assistant",
                "reasoning_content": "First call `hrrecords_get_employee` and exportcompliancedesk_check_compliance.",
                "content": "",
                "tools": [
                    {"name": "hrrecords_get_employee", "arguments": {"employee_id": emp_id}},
                    {"name": "exportcompliancedesk_check_compliance", "arguments": {"shipment_id": "S-1"}},
                ],
            },
            {
                "role": "tool",
                "content": "",
                "tools": [
                    {"name": "hrrecords_get_employee", "result": {"ok": True, "source": "hrrecords_get_employee"}},
                    {"name": "exportcompliancedesk_check_compliance", "result": {"ok": True}},
                ],
            },
            {
                "role": "assistant",
                "reasoning_content": "Both hrrecords_get_employee and exportcompliancedesk_check_compliance succeeded.",
                "content": "Completed checks.",
            },
        ],
    }


def test_convert_to_swift_format_multiturn_history_and_granularity(monkeypatch):
    class SchemaView:
        servers = tuple(SERVERS)
        builtin_servers = ()

        def filter_tools(self, envs, *, exporter_version=2):
            return deepcopy(MENU)

    ref_turn0 = _make_attempt("E-0")
    a1 = _make_attempt("E-1")
    a2 = _make_attempt("E-2")
    t0 = {"construction": {}, "reference": ref_turn0}
    t1 = {"construction": {}, "reference": None}
    turn0 = {"phase": "phase_0", "best_task": t0, "init_state": {}, "start_time": ""}
    turn1 = {"phase": "phase_1", "best_task": t1, "init_state": {}, "start_time": ""}
    turns = [(turn0, [], [(t0, [ref_turn0])]), (turn1, [], [(t1, [a1, a2])])]
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: turns)

    # Row granularity with bare_unique: history AND current both renamed; canonical history preserved.
    rows = exporter.convert_to_swift_format(
        {"id": "lc-1", "envs": list(SERVERS)},
        SchemaView(),
        sft_options={
            "sft_schema": "reasoning-action",
            "tool_name_style_policy": "diverse_v1",
            "tool_name_style_weights": {"bare_unique": 1.0},
            "tool_name_style_granularity": "row",
            "tool_name_style_seed": 7,
        },
    )
    assert len(rows) == 3
    for row in rows:
        exporter.validate_swift_row(row, sft_schema="reasoning-action")
        style_meta = row["metadata"]["sft_tool_name_style"]
        assert style_meta["style"] == "bare_unique"
        assert style_meta["text_rewrites"] > 0
        menu_names = {t["function"]["name"] for t in json.loads(row["tools"])}
        assert "get_employee" in menu_names and "check_compliance" in menu_names
        assert "hrrecords_get_employee" not in menu_names
        assert "Run get_employee." in row["tools"]
        assert "Run hrrecords_get_employee." not in row["tools"]
        # Every tool_call (history + current) must be in the styled menu.
        call_names = [json.loads(m["content"])["name"] for m in row["messages"] if m["role"] == "tool_call"]
        assert all(n in menu_names for n in call_names)
        # Zero stale canonical names in supervised assistant messages.
        for msg in row["messages"]:
            if msg["role"] == "assistant" and msg.get("loss") is True:
                assert "hrrecords_get_employee" not in msg["content"]
                assert "exportcompliancedesk_check_compliance" not in msg["content"]
    # Phase 1 rows have history calls (4 total calls: 2 history + 2 current).
    assert sum(1 for m in rows[1]["messages"] if m["role"] == "tool_call") == 4

    # Phase granularity forces all attempts in phase_1 to share one style.
    rows_phase = exporter.convert_to_swift_format(
        {"id": "lc-1", "envs": list(SERVERS)},
        SchemaView(),
        sft_options={
            "sft_schema": "reasoning-action",
            "tool_name_style_policy": "diverse_v1",
            "tool_name_style_granularity": "phase",
            "tool_name_style_seed": 42,
        },
    )
    assert rows_phase[1]["metadata"]["sft_tool_name_style"]["style"] == rows_phase[2]["metadata"]["sft_tool_name_style"]["style"]


def test_rejects_diverse_v1_with_hierarchical_protocol():
    with pytest.raises(ValueError, match="hierarchical"):
        exporter._validate_direct_sft_options({
            "tool_protocol": "hierarchical",
            "tool_name_style_policy": "diverse_v1",
        })


def test_validate_sft_catches_bad_chars_case_collision_and_stale_mentions(tmp_path):
    def check(row, sft_format="export"):
        path = tmp_path / "sft.jsonl"
        path.write_text(json.dumps(row) + "\n", encoding="utf-8")
        report = Report(10)
        validate_sft(path, report, sft_format=sft_format)
        return report.summary()

    good_row = {
        "tools": json.dumps([_tool("get_employee"), _tool("hrrecords_list_records")]),
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Look up employee."},
            {"role": "assistant", "content": "<think>\nUse get_employee.\n</think>\n", "loss": True},
            {"role": "tool_call", "content": '{"name":"get_employee","arguments":{}}', "loss": True},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "Done.", "loss": True},
        ],
        "metadata": {
            "sft_tool_name_style": {
                "policy": "diverse_v1",
                "style": "bare_unique",
                "granularity": "row",
                "seed": 42,
                "weights": dict(tns.DEFAULT_DIVERSE_STYLE_WEIGHTS),
                "total_tools": 2,
                "renamed_tools": 1,
                "bare_fallbacks": 1,
                "tool_style_counts": {"bare_unique": 1, "snake_lower": 1},
                "text_rewrites": 1,
                "name_map": {
                    "hrrecords_get_employee": "get_employee",
                    "hrrecords_list_records": "hrrecords_list_records",
                },
            }
        },
    }
    summary = check(good_row)
    assert summary["errors"] == 0
    assert summary["stats"]["SFT tool_name_style:bare_unique"] == 1

    # 1. Invalid characters in tool name (e.g. newline corruption)
    bad_char = deepcopy(good_row)
    bad_char["tools"] = json.dumps([_tool("cr\n\nm_get_customer")])
    assert check(bad_char)["errors"] == 1

    # 2. Case-fold duplicate tool names in menu
    case_dup = deepcopy(good_row)
    case_dup["tools"] = json.dumps([_tool("HRRecords_get_employee"), _tool("hrrecords_get_employee")])
    assert check(case_dup)["errors"] == 1

    # 3. Stale canonical name leaked into supervised <think>
    stale = deepcopy(good_row)
    stale["messages"][2]["content"] = "<think>\nUse hrrecords_get_employee.\n</think>\n"
    assert check(stale)["errors"] == 1
    with pytest.raises(ValueError, match="stale canonical tool"):
        exporter.validate_swift_row(stale)

    # 4. name_map mismatch with row tools
    bad_map = deepcopy(good_row)
    bad_map["metadata"]["sft_tool_name_style"]["name_map"]["hrrecords_get_employee"] = "wrong_name"
    assert check(bad_map)["errors"] == 1


def test_validate_package_checks_manifest_tool_name_styles(tmp_path):
    (tmp_path / "sft").mkdir()
    row = {
        "tools": json.dumps([_tool("hr-records-get_employee")]),
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Look up employee."},
            {"role": "assistant", "content": "<think>\nCall hr-records-get_employee.\n</think>\n", "loss": True},
            {"role": "tool_call", "content": '{"name":"hr-records-get_employee","arguments":{}}', "loss": True},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "<think>\nAll done.\n</think>\n", "loss": True},
            {"role": "assistant", "content": "Done.", "loss": True},
        ],
        "metadata": {
            "lifecycle_id": "lc-1",
            "phase": "phase_0",
            "sft_validation": {"current_message_start": 2, "masked_tool_calls": [], "masked_text_messages": []},
            "sft_tool_name_style": {
                "policy": "diverse_v1",
                "style": "kebab_server",
                "granularity": "row",
                "seed": 42,
                "weights": dict(tns.DEFAULT_DIVERSE_STYLE_WEIGHTS),
                "total_tools": 1,
                "renamed_tools": 1,
                "bare_fallbacks": 0,
                "tool_style_counts": {"kebab_server": 1},
                "text_rewrites": 1,
                "name_map": {"hrrecords_get_employee": "hr-records-get_employee"},
            },
        },
    }
    audit_path = tmp_path / "sft/train.jsonl"
    swift_path = tmp_path / "sft/swift_train.jsonl"
    audit_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    swift_path.write_text(json.dumps({"messages": row["messages"], "tools": row["tools"]}) + "\n", encoding="utf-8")
    from src.data.validate_data import file_sha256
    manifest = {
        "counts": {"sft": 1},
        "row_counts": {"sft": 1},
        "sft_tool_name_styles": {"kebab_server": 1},
        "policy": {
            "sft_schema": "reasoning-action",
            "sft_tool_protocol": "direct",
            "sft_selection_policy": "clean-first",
            "sft_tool_name_style_policy": "diverse_v1",
            "sft_tool_name_style_weights": dict(tns.DEFAULT_DIVERSE_STYLE_WEIGHTS),
            "sft_tool_name_style_granularity": "row",
            "sft_tool_name_style_seed": 42,
        },
        "files": {
            "sft/train.jsonl": {"rows": 1, "sha256": file_sha256(audit_path)},
            "sft/swift_train.jsonl": {"rows": 1, "sha256": file_sha256(swift_path)},
        },
        "phases": [{"lifecycle_id": "lc-1", "phase": "phase_0", "split": "sft", "row_count": 1}],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    ok = validate_package(tmp_path, split="sft")
    assert ok["errors"] == 0
    assert ok["stats"]["SFT tool_name_style:kebab_server"] == 1

    # Tamper with manifest style count -> caught by validate_membership.
    manifest["sft_tool_name_styles"] = {"snake_lower": 1}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    bad = validate_package(tmp_path, split="sft")
    assert bad["errors"] >= 1

    # Restore and verify CLI validate_data.sh exits 0.
    manifest["sft_tool_name_styles"] = {"kebab_server": 1}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    proc = subprocess.run(
        ["bash", str(ROOT / "scripts/data/validate_data.sh"), str(tmp_path), "--split", "sft"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SFT tool_name_style:kebab_server: 1" in proc.stdout


def test_parse_args_accepts_and_validates_tool_name_style_flags(monkeypatch):
    monkeypatch.setattr(
        "sys.argv",
        ["process_data", "--tool-name-style-policy", "diverse_v1", "--tool-name-style-granularity", "phase"],
    )
    args = exporter.parse_args()
    assert args.tool_name_style_policy == "diverse_v1"
    assert args.tool_name_style_granularity == "phase"

    monkeypatch.setattr(
        "sys.argv",
        ["process_data", "--tool-protocol", "hierarchical", "--tool-name-style-policy", "diverse_v1"],
    )
    with pytest.raises(SystemExit):
        exporter.parse_args()
