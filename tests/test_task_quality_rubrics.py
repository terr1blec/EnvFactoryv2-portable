"""Historical waiver admission does not become a generation contract or semantic proof."""
import pytest

from src.gen.task_quality import quality_acceptance


@pytest.mark.parametrize("construction", [None, [], "passed", {}, {"review": {"accepted": True}}])
def test_missing_review_remains_unknown_not_passed(construction):
    assert quality_acceptance(construction)["status"] == "unknown"


@pytest.mark.parametrize("status", ["passed", "waived"])
def test_explicit_acceptance_receipt_requires_review_provenance(status):
    receipt = {"status": status, "reasons": [], "repair_count": 2, "source": "review"}
    result = quality_acceptance({"quality_acceptance": receipt})
    assert result == {**receipt, "provenance": "explicit"}
    receipt["repair_count"] = True
    result = quality_acceptance({"quality_acceptance": receipt})
    assert result["status"] == ("waived" if status == "waived" else "unknown")


@pytest.mark.parametrize("receipt", [
    {"status": "passed", "reasons": [], "repair_count": 0, "source": "unknown"},
    {"status": "passed", "reasons": "ok", "repair_count": 0, "source": "review"},
    {"status": "passed", "reasons": [], "repair_count": -1, "source": "review"},
])
def test_invalid_pass_receipts_do_not_certify_quality(receipt):
    assert quality_acceptance({"quality_acceptance": receipt})["status"] == "unknown"


def test_incomplete_explicit_waiver_is_not_erased_and_old_accepted_review_is_unknown():
    assert quality_acceptance({"quality_acceptance": {"status": "waived"}}) == {
        "status": "waived", "reasons": ["quality_waiver"], "repair_count": None,
        "source": "review", "provenance": "incomplete_explicit"}
    assert quality_acceptance({"review": {"accepted": True}})["status"] == "unknown"


def test_current_quality_only_findings_infer_waiver_but_earlier_findings_do_not():
    review = {"feedback": [{"owner": "propose", "reason": "naturalness", "judge": "review"}]}
    inferred = quality_acceptance({"judges": {"review": review}})
    assert inferred["status"] == "waived" and inferred["provenance"] == "legacy_quality_only"
    assert inferred["reasons"] == ["naturalness"]
    assert quality_acceptance({"repairs": [{"review": review}], "review": {"accepted": True}})["status"] == "unknown"
