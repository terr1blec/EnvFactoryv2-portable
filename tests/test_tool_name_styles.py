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


def test_style_plan_rejects_empty_tool_menu():
    with pytest.raises(ValueError, match="must not be empty"):
        tns.build_style_plan([], SERVERS, config=_single_style_config("snake_lower"), key="empty")


def test_noop_style_helpers_return_independent_copies():
    trajectory = [{"role": "assistant", "content": "done", "tools": [{"name": "x", "arguments": {}}]}]
    styled_trajectory, rewrites = tns.apply_style_to_trajectory(trajectory, {})
    assert rewrites == 0
    assert styled_trajectory == trajectory
    assert styled_trajectory is not trajectory
    assert styled_trajectory[0] is not trajectory[0]
    styled_trajectory[0]["tools"][0]["arguments"]["changed"] = True
    assert "changed" not in trajectory[0]["tools"][0]["arguments"]

    messages = [{"role": "user", "content": "hello"}]
    styled_messages, rewrites = tns.apply_style_to_swift_messages(messages, {})
    assert rewrites == 0
    assert styled_messages == messages
    assert styled_messages is not messages
    styled_messages[0]["content"] = "changed"
    assert messages[0]["content"] == "hello"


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


def test_rewrites_case_variant_mentions_but_preserves_argument_and_schema_data():
    name_map = {"hrrecords_get_employee": "hr-records-get_employee"}
    trajectory = [{
        "role": "assistant",
        "content": "Use HRRecords_get_employee.",
        "tools": [{
            "name": "hrrecords_get_employee",
            "arguments": {"source_reference": "hrrecords_get_employee@2026-07-20"},
        }],
    }, {
        "role": "tool",
        "content": "",
        "tools": [{"name": "hrrecords_get_employee", "result": {"next": "HrRecords_get_employee"}}],
    }]
    styled, rewrites = tns.apply_style_to_trajectory(trajectory, name_map)
    assert rewrites == 1
    assert styled[0]["content"] == "Use hr-records-get_employee."
    assert styled[0]["tools"][0]["name"] == "hr-records-get_employee"
    # Arguments are state/data identifiers, not callable tool names.
    assert styled[0]["tools"][0]["arguments"]["source_reference"] == "hrrecords_get_employee@2026-07-20"
    # Observation data is literal business data, even if it looks like a tool name.
    assert styled[1]["tools"][0]["result"]["next"] == "HrRecords_get_employee"

    schemas = [_tool("hrrecords_get_employee", {
        "source": {
            "type": "string",
            "description": "Produced by HRRecords_get_employee.",
            "enum": ["hrrecords_get_employee", "other"],
            "default": "hrrecords_get_employee",
        },
    })]
    styled_schema = tns.apply_style_to_tool_schemas(schemas, name_map)[0]
    assert styled_schema["function"]["name"] == "hr-records-get_employee"
    prop = styled_schema["function"]["parameters"]["properties"]["source"]
    assert prop["description"] == "Produced by hr-records-get_employee."
    assert prop["enum"] == ["hrrecords_get_employee", "other"]
    assert prop["default"] == "hrrecords_get_employee"


def test_business_references_are_not_rewritten_and_mismatches_are_rejected():
    old = "preferencebook_list_current_preferences"
    new = "preference-book-list_current_preferences"
    reference = old + "@2026-07-20T14:00:00Z"
    name_map = {old: new}
    trajectory = [{
        "role": "assistant",
        "reasoning_content": f"Read {reference}, then call {old}.",
        "content": "",
        "tools": [{"name": old, "arguments": {"source_reference": reference}}],
    }, {
        "role": "tool",
        "content": "",
        "tools": [{"name": old, "result": {"source_reference": reference}}],
    }, {"role": "assistant", "content": "Done."}]
    styled, rewrites = tns.apply_style_to_trajectory(trajectory, name_map)
    assert rewrites == 1
    assert styled[0]["reasoning_content"] == f"Read {reference}, then call {new}."
    assert styled[0]["tools"][0]["arguments"]["source_reference"] == reference
    assert styled[1]["tools"][0]["result"]["source_reference"] == reference

    config = _single_style_config("kebab_server", seed=7)
    key = "lc-1:phase_0:reference"
    style_meta = tns.ToolNameStylePlan(
        policy="diverse_v1", style="kebab_server", name_map=name_map,
        tool_styles={old: "kebab_server"}, tool_style_counts={"kebab_server": 1},
        total_tools=1, renamed_tools=1, bare_fallbacks=0,
    ).to_metadata(text_rewrites=1, granularity="row", seed=7,
                  weights=config.effective_weights(), style_key=key, servers=["PreferenceBook"])
    swift = [
        {"role": "assistant", "content": styled[0]["reasoning_content"]},
        {"role": "tool_call", "content": json.dumps(styled[0]["tools"][0])},
        {"role": "tool_response", "content": json.dumps(styled[1]["tools"][0]["result"])},
    ]
    tns.validate_style_metadata(style_meta, menu_names={new}, messages=swift, style_key=key)

    damaged = deepcopy(swift)
    damaged[0]["content"] = damaged[0]["content"].replace(reference, new + "@2026-07-20T14:00:00Z")
    with pytest.raises(ValueError, match="rewrote business literal"):
        tns.validate_style_metadata(style_meta, menu_names={new}, messages=damaged, style_key=key)


def test_response_error_envelope_remaps_only_the_tool_name():
    name_map = {"hrrecords_get_employee": "hr-records-get_employee"}
    trajectory = [{
        "role": "tool", "content": "",
        "tools": [{
            "name": "hrrecords_get_employee",
            "result": {"result": "Error calling hrrecords_get_employee: missing id",
                       "next": "hrrecords_get_employee"},
        }],
    }]
    styled, rewrites = tns.apply_style_to_trajectory(trajectory, name_map)
    assert rewrites == 1
    result = styled[0]["tools"][0]["result"]
    assert result["result"] == "Error calling hr-records-get_employee: missing id"
    assert result["next"] == "hrrecords_get_employee"

    messages = [{
        "role": "tool_response",
        "content": json.dumps({"result": "Error calling hrrecords_get_employee: missing id",
                               "next": "hrrecords_get_employee"}),
    }]
    styled_messages, rewrites = tns.apply_style_to_swift_messages(messages, name_map)
    assert rewrites == 1
    parsed = json.loads(styled_messages[0]["content"])
    assert parsed["result"] == "Error calling hr-records-get_employee: missing id"
    assert parsed["next"] == "hrrecords_get_employee"

    # JSON-stringified error envelopes in raw trajectories and assistant quotes of them must stay synchronized.
    quoted_error_traj = [
        {"role": "tool", "content": "", "tools": [{
            "name": "hrrecords_get_employee",
            "result": json.dumps({"result": "Error calling hrrecords_get_employee: missing id"}),
        }]},
        {"role": "assistant", "reasoning_content": "Saw Error calling hrrecords_get_employee: missing id.", "content": "Done."},
    ]
    styled_quoted, quoted_rewrites = tns.apply_style_to_trajectory(quoted_error_traj, name_map)
    assert quoted_rewrites == 2
    assert json.loads(styled_quoted[0]["tools"][0]["result"])["result"] == "Error calling hr-records-get_employee: missing id"
    assert styled_quoted[1]["reasoning_content"] == "Saw Error calling hr-records-get_employee: missing id."

    # Already-rendered camel_server mentions must not inflate text_rewrites.
    camel_map = {"hrrecords_get_employee": "HRRecords_get_employee"}
    camel_msgs = [{"role": "assistant", "content": "Already HRRecords_get_employee."}]
    _, camel_rewrites = tns.apply_style_to_swift_messages(camel_msgs, camel_map)
    assert camel_rewrites == 0


def test_unicode_case_variant_is_ignored_and_exact_ascii_casing_is_rewritten():
    name_map = {"id_get": "new_id"}
    messages = [{"role": "assistant", "content": "İd_get is literal data."}]
    styled, rewrites = tns.apply_style_to_swift_messages(messages, name_map)
    assert rewrites == 0 and styled[0]["content"] == messages[0]["content"]
    ascii_variant = [{"role": "assistant", "content": "Use ID_GET."}]
    styled, rewrites = tns.apply_style_to_swift_messages(ascii_variant, name_map)
    assert rewrites == 1 and styled[0]["content"] == "Use new_id."


def test_style_weights_reject_overflowing_total():
    with pytest.raises(ValueError, match="total must be finite"):
        tns.parse_tool_name_style_weights({style: 1e308 for style in tns.TOOL_NAME_STYLES})
    with pytest.raises(ValueError, match="finite nonnegative"):
        tns.parse_tool_name_style_weights({"snake_lower": 10**400})


def test_mixed_menu_falls_back_to_identity_for_menus_without_namespaced_tools():
    config = _single_style_config("mixed_menu")
    plan = tns.build_style_plan([_tool("search"), _tool("fetch")], [], config=config, key="bare-only")
    assert plan.style == "snake_lower"
    assert plan.name_map == {"search": "search", "fetch": "fetch"}
    assert plan.renamed_tools == 0 and plan.bare_fallbacks == 0
    assert plan.tool_style_counts == {"snake_lower": 2}
    meta = plan.to_metadata(text_rewrites=0, granularity="row", seed=config.seed,
                            weights=config.effective_weights(), style_key="bare-only", servers=[])
    tns.validate_style_metadata(meta, menu_names={"search", "fetch"}, messages=[], style_key="bare-only")


def test_style_metadata_binds_config_and_rejects_swapped_deterministic_mapping():
    config = _single_style_config("kebab_server", seed=7)
    key = "lc-1:phase_0:deterministic"
    plan = tns.build_style_plan(MENU, SERVERS, config=config, key=key)
    assert plan.style == "kebab_server" and plan.renamed_tools >= 2
    meta = plan.to_metadata(text_rewrites=0, granularity="row", seed=7,
                            weights=config.effective_weights(), style_key=key, servers=sorted(SERVERS))
    menu_names = set(plan.name_map.values())
    tns.validate_style_metadata(meta, menu_names=menu_names, messages=[], style_key=key)

    wrong_config = {
        "tool_name_style_policy": "diverse_v1", "tool_name_style_weights": config.effective_weights(),
        "tool_name_style_granularity": "row", "tool_name_style_seed": 99,
    }
    with pytest.raises(ValueError, match="conflicts with package policy"):
        tns.validate_style_metadata(meta, menu_names=menu_names, messages=[],
                                    style_key=key, expected_config=wrong_config)

    swapped = deepcopy(meta)
    first, second = [old for old, new in plan.name_map.items() if old != new][:2]
    swapped["name_map"][first], swapped["name_map"][second] = (
        swapped["name_map"][second], swapped["name_map"][first],
    )
    with pytest.raises(ValueError, match="deterministic plan mismatch|mapping does not match"):
        tns.validate_style_metadata(swapped, menu_names=menu_names, messages=[], style_key=key)

    camel = tns.build_style_plan(MENU, SERVERS, config=_single_style_config("camel_server"), key=key)
    camel_meta = camel.to_metadata(text_rewrites=0, granularity="row", seed=42,
                                   weights=_single_style_config("camel_server").effective_weights(),
                                   style_key=key, servers=sorted(SERVERS))
    messages = [{"role": "assistant", "content": "Use Keystoneinspection_list_inspection_requests."}]
    stale_map = {"keystoneinspection_list_inspection_requests": "KeystoneInspection_list_inspection_requests"}
    stale_meta = {**camel_meta, "style": "camel_server", "name_map": stale_map, "total_tools": 1,
                  "renamed_tools": 1, "tool_style_counts": {"camel_server": 1}, "servers": [],
                  "weights": _single_style_config("camel_server").effective_weights()}
    stale_meta.pop("style_key")
    with pytest.raises(ValueError, match="stale canonical tool"):
        tns.validate_style_metadata(stale_meta, menu_names=set(stale_map.values()), messages=messages)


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
                    {"name": "hrrecords_get_employee", "result": {"ok": True, "source": "employee-record"}},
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
                "weights": tns.parse_tool_name_style_weights({"kebab_server": 1.0}),
                "total_tools": 1,
                "renamed_tools": 1,
                "bare_fallbacks": 0,
                "tool_style_counts": {"kebab_server": 1},
                "text_rewrites": 1,
                "name_map": {"hrrecords_get_employee": "hr-records-get_employee"},
            },
            "sft_selection": {"tool_call_sha256": exporter.tool_call_trajectory_sha256([
                {"role": "assistant", "tools": [{"name": "hrrecords_get_employee", "arguments": {}}]},
            ])},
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
            "sft_tool_name_style_weights": tns.parse_tool_name_style_weights({"kebab_server": 1.0}),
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
    assert ok["stats"]["SFT canonical tool signatures verified"] == 1

    # Tamper with manifest style count -> caught by validate_membership.
    manifest["sft_tool_name_styles"] = {"snake_lower": 1}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    bad = validate_package(tmp_path, split="sft")
    assert bad["errors"] >= 1

    # Restore and verify CLI validate_data.sh exits 0.
    manifest["sft_tool_name_styles"] = {"kebab_server": 1}
    manifest["policy"]["sft_tool_name_style_seed"] = 99
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert validate_package(tmp_path, split="sft")["errors"] >= 1
    manifest["policy"]["sft_tool_name_style_seed"] = 42
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    proc = subprocess.run(
        ["bash", str(ROOT / "scripts/data/validate_data.sh"), str(tmp_path), "--split", "sft"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "SFT tool_name_style:kebab_server: 1" in proc.stdout

    bad_signature = deepcopy(row)
    bad_signature["metadata"]["sft_selection"]["tool_call_sha256"] = "0" * 64
    bad_path = tmp_path / "bad-signature.jsonl"
    bad_path.write_text(json.dumps(bad_signature) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(bad_path, report, sft_format="export", sft_schema="reasoning-action")
    assert report.summary()["errors"] == 1
    assert report.summary()["issues"]["error:sft_row"] == 1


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

    monkeypatch.setattr(
        "sys.argv",
        ["process_data", "--swift_sft_output_path", "/tmp/sft.jsonl", "--tool-protocol", "mixed"],
    )
    with pytest.raises(ValueError, match="mixed requires folder export"):
        exporter.main()


def test_mixed_menu_preserves_canonical_order_for_deterministic_replay():
    schemas = [
        _tool("AlphaOps_get_item"),
        _tool("AlphaOps_list_items"),
        _tool("BetaDesk_get_ticket"),
        _tool("BetaDesk_close_ticket"),
        _tool("GammaHub_list_nodes"),
        _tool("GammaHub_sync_state"),
    ]
    servers = ["AlphaOps", "BetaDesk", "GammaHub"]
    config = tns.parse_tool_name_style_config({
        "tool_name_style_policy": "diverse_v1",
        "tool_name_style_weights": {"mixed_menu": 1.0},
        "tool_name_style_seed": 42,
    })
    for i in range(40):
        key = f"lc:phase_0:sig-{i}"
        plan = tns.build_style_plan(schemas, servers, config=config, key=key)
        assert list(plan.name_map) == [t["function"]["name"] for t in schemas]
        meta = plan.to_metadata(
            text_rewrites=0,
            granularity="row",
            seed=42,
            weights=config.effective_weights(),
            style_key=key,
            servers=servers,
        )
        tns.validate_style_metadata(
            meta,
            menu_names=set(plan.name_map.values()),
            messages=[],
            expected_config={
                "tool_name_style_policy": "diverse_v1",
                "tool_name_style_weights": config.effective_weights(),
                "tool_name_style_granularity": "row",
                "tool_name_style_seed": 42,
            },
            style_key=key,
        )


def test_validate_style_metadata_supports_fixed_policy_and_rejects_single_tool_mixed():
    fixed_meta = {
        "policy": "fixed",
        "style": "snake_lower",
        "granularity": "row",
        "seed": 42,
        "weights": tns.ToolNameStyleConfig(policy="fixed").effective_weights(),
        "total_tools": 1,
        "renamed_tools": 0,
        "bare_fallbacks": 0,
        "tool_style_counts": {"snake_lower": 1},
        "text_rewrites": 0,
        "name_map": {"hrrecords_get_employee": "hrrecords_get_employee"},
    }
    tns.validate_style_metadata(fixed_meta, menu_names={"hrrecords_get_employee"}, messages=[])

    bad_single_mixed = {
        **fixed_meta,
        "policy": "diverse_v1",
        "style": "mixed_menu",
        "weights": tns.parse_tool_name_style_weights({"mixed_menu": 1.0}),
    }
    with pytest.raises(ValueError, match="at least two active tool styles"):
        tns.validate_style_metadata(bad_single_mixed, menu_names={"hrrecords_get_employee"}, messages=[])


def test_validate_sft_canonical_signature_boundary_and_missing_hash(tmp_path):
    row = {
        "tools": json.dumps([_tool("hr-records-get_employee", {"employee_id": {"type": "string"}})]),
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Old turn."},
            {"role": "tool_call", "content": '{"name":"hr-records-get_employee","arguments":{"employee_id":"OLD"}}', "loss": False},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "user", "content": "Current turn."},
            {"role": "assistant", "content": "<think>\nCall hr-records-get_employee.\n</think>\n", "loss": True},
            {"role": "tool_call", "content": '{"name":"hr-records-get_employee","arguments":{"employee_id":"NEW"}}', "loss": True},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "<think>\nDone.\n</think>\n", "loss": True},
            {"role": "assistant", "content": "Done.", "loss": True},
        ],
        "metadata": {
            "lifecycle_id": "lc-1",
            "phase": "phase_1",
            # 0-based index 3 is the historical tool_response; message at 0-based index 2 (1-based index 3) is history.
            "sft_validation": {"current_message_start": 3, "masked_tool_calls": [], "masked_text_messages": []},
            "sft_tool_name_style": {
                "policy": "diverse_v1",
                "style": "kebab_server",
                "granularity": "row",
                "seed": 42,
                "weights": tns.parse_tool_name_style_weights({"kebab_server": 1.0}),
                "total_tools": 1,
                "renamed_tools": 1,
                "bare_fallbacks": 0,
                "tool_style_counts": {"kebab_server": 1},
                "text_rewrites": 1,
                "name_map": {"hrrecords_get_employee": "hr-records-get_employee"},
            },
            "sft_selection": {"tool_call_sha256": exporter.tool_call_trajectory_sha256([
                {"role": "assistant", "tools": [{"name": "hrrecords_get_employee", "arguments": {"employee_id": "NEW"}}]},
            ])},
        },
    }
    path = tmp_path / "boundary.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action")
    assert report.summary()["errors"] == 0, report.summary()
    assert report.summary()["stats"]["SFT canonical tool signatures verified"] == 1

    # Missing tool_call_sha256 inside sft_selection must fail instead of skipping verification.
    missing_hash = deepcopy(row)
    missing_hash["metadata"]["sft_selection"] = {}
    path.write_text(json.dumps(missing_hash) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action")
    assert report.summary()["errors"] == 1
