"""BadgerClaims retained-value assessments through the production tool interface."""

import json
from pathlib import Path

import pytest

from src.tools.tool_manager import ToolManager


SOURCE = Path(__file__).resolve().parents[1] / "envs_new/tools/BadgerClaims.py"
NOW = "2026-07-10T15:00:00Z"


@pytest.fixture
def claims():
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        assert manager.register_server("BadgerClaims", str(SOURCE))
        client = "BadgerClaims-retained-value"
        manager.get_or_create_client(client, {"current_time": NOW})

        def call(name, **arguments):
            result = json.loads(manager.call_tool(client, f"badgerclaims_{name}", arguments))
            assert "error" not in result, result
            return result

        yield call
    finally:
        manager.shutdown()


def import_claim(claims, coverage):
    return claims(
        "import_valuation_claim",
        claim_id="CLM-2026-0142",
        version=1,
        supersedes_version=None,
        move_id="MOVE-2026-0142",
        move_version=1,
        client_id="MER-0142",
        employee_id="EMP-0142",
        delivery_confirmation_id="DEL-2026-0142",
        delivery_confirmation_version=1,
        valuation_coverage=coverage,
        claimed_amount_usd=1000,
        status="OPEN",
        line_items=[{
            "item_id": "ITM-0003",
            "damage_type": "DAMAGE",
            "claimed_amount_usd": 1000,
        }],
    )


def test_remaining_value_basis_is_exposed_by_reference_and_preview(claims):
    reference = claims("get_reference_data")
    basis = next(row["valuation_basis"] for row in reference["coverage_tiers"]
                 if row["valuation_coverage"] == "BASIC")
    assert "remaining-value fraction" in basis
    assert "not the depreciation rate" in basis
    import_claim(claims, "BASIC")
    preview = claims("preview_claim_settlement", claim_id="CLM-2026-0142", claim_version=1)
    assert preview["coverage_basis"] == basis


@pytest.mark.parametrize("assessment_type,method", [
    ("REPLACEMENT_QUOTE", "REPLACE"),
    ("TOTAL_LOSS", "CASH"),
])
@pytest.mark.parametrize("factor,current_value,deductible,payout", [
    (0, 0, 0, 0),
    (0.3, 300, 250, 50),
    (1, 1000, 250, 750),
])
def test_basic_remaining_value_preview_and_export(
    claims, assessment_type, method, factor, current_value, deductible, payout
):
    import_claim(claims, "BASIC")
    assessment = claims(
        "record_item_assessment",
        claim_id="CLM-2026-0142",
        claim_version=1,
        item_id="ITM-0003",
        item_description="Dining table",
        assessment_type=assessment_type,
        evidence_reference="Replacement quote Q-1042",
        assessed_at=NOW,
        replacement_cost_usd=1000,
        depreciation_factor=factor,
    )
    assert assessment["depreciation_factor"] == factor
    assert assessment["current_actual_value_usd"] == current_value
    assert_preview_and_export(claims, current_value, deductible, payout, method)


def assert_preview_and_export(claims, current_value, deductible, payout, method):
    preview = claims("preview_claim_settlement", claim_id="CLM-2026-0142", claim_version=1)
    assert preview["can_settle"] is True
    assert preview["blockers"] == []
    assert preview["line_assessments"][0]["current_actual_value_usd"] == current_value
    assert preview["line_assessments"][0]["allowed_amount_usd"] == current_value
    assert preview["gross_allowed_usd"] == current_value
    assert preview["deductible_usd"] == deductible
    assert preview["approved_amount_usd"] == payout
    expected_status = "DENIED" if payout == 0 else "APPROVED"
    expected_method = None if payout == 0 else method
    assert preview["settlement_status"] == expected_status
    assert preview["settlement_method"] == expected_method

    settlement = claims(
        "export_claim_settlement",
        claim_id="CLM-2026-0142",
        claim_version=1,
        settled_at=NOW,
    )
    assert settlement == {
        "settlement_id": "SET-2026-0142",
        "claim_id": "CLM-2026-0142",
        "claim_version": 1,
        "status": preview["settlement_status"],
        "approved_amount_usd": preview["approved_amount_usd"],
        "deductible_usd": preview["deductible_usd"],
        "settlement_method": preview["settlement_method"],
        "settled_at": NOW,
    }
    readback = claims("get_claim", claim_id="CLM-2026-0142", version=1)
    assert readback["claim_file"]["settlements"] == [settlement]


@pytest.mark.parametrize("coverage,assessment_type,costs,current_value,deductible,payout,method", [
    ("BASIC", "REPAIR_ESTIMATE", {"repair_cost_usd": 300}, 300, 250, 50, "REPAIR"),
    ("FULL_VALUE", "REPAIR_ESTIMATE", {"repair_cost_usd": 300}, 300, 0, 300, "REPAIR"),
    ("FULL_VALUE", "REPLACEMENT_QUOTE", {"replacement_cost_usd": 1000}, 1000, 0, 1000, "REPLACE"),
    ("FULL_VALUE", "TOTAL_LOSS", {"replacement_cost_usd": 1000}, 1000, 0, 1000, "CASH"),
])
def test_repair_and_full_value_are_preserved(
    claims, coverage, assessment_type, costs, current_value, deductible, payout, method
):
    import_claim(claims, coverage)
    assessment = claims(
        "record_item_assessment",
        claim_id="CLM-2026-0142",
        claim_version=1,
        item_id="ITM-0003",
        item_description="Dining table",
        assessment_type=assessment_type,
        evidence_reference="Evidence E-1042",
        assessed_at=NOW,
        depreciation_factor=None,
        **costs,
    )
    assert assessment["depreciation_factor"] is None
    assert assessment["current_actual_value_usd"] == current_value
    assert_preview_and_export(claims, current_value, deductible, payout, method)
