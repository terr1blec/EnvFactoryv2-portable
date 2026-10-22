from copy import deepcopy

import pytest

from envs.tools.RenewableRowComplianceDesk import RenewableRowComplianceDesk
from envs.tools.TravisCountyFireCommRetrofit import TravisCountyFireCommRetrofit


def test_get_distributor_order_is_read_only():
    environment = TravisCountyFireCommRetrofit({
        "current_time": "2026-07-07T09:00:00Z",
        "distributor_orders": {
            "ORD-FAC-1": {
                "order_id": "ORD-FAC-1",
                "po_id": "PO-TC-1",
                "distributor_id": "dist-adiglobal",
                "status": "processing",
                "placed_at": "2026-07-07T09:00:00Z",
            },
        },
    })
    before = deepcopy(environment.config.model_dump(mode="json"))

    result = environment.get_distributor_order("ORD-FAC-1")

    assert result["status"] == "processing"
    assert environment.config.model_dump(mode="json") == before


def compliance_desk(today="2026-08-04"):
    return RenewableRowComplianceDesk({
        "current_time": f"{today}T13:00:00Z",
        "profile": {"today": today},
        "grants": {
            "G-1": {
                "grant_id": "G-1", "grant_number": "BLM-1", "application_id": "APP-1",
                "project_name": "Solar", "project_type": "solar", "capacity_mw": 100,
                "effective_date": "2026-01-01", "expiration_date": "2055-12-31",
                "construction_start_deadline": "2029-01-01", "termination_risk": True,
                "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
            },
        },
        "noncompliance_notices": {
            "N-1": {
                "notice_id": "N-1", "grant_id": "G-1", "issued_date": "2026-07-08",
                "cure_deadline": "2026-08-07", "remediation_notes": "Outstanding work.",
            },
        },
    })


@pytest.mark.parametrize("cure_date", [
    "not-a-date", "2026-07-07", "2026-08-05", "2026-08-07", "2026-08-20",
])
def test_noncompliance_rejects_invalid_or_uncompleted_cure_without_mutation(cure_date):
    environment = compliance_desk()
    before = deepcopy(environment.config.model_dump(mode="json"))

    result = environment.respond_to_noncompliance("N-1", "cure", cure_date, "Work scheduled.")

    assert result["error"]["code"] == "invalid_date"
    assert environment.config.model_dump(mode="json") == before


@pytest.mark.parametrize("today,cure_date,resolved_date", [
    ("2026-08-04", None, "2026-08-04"),
    ("2026-08-04", "2026-07-08", "2026-07-08"),
    ("2026-08-04", "2026-08-01", "2026-08-01"),
    ("2026-08-04", "2026-08-04", "2026-08-04"),
    ("2026-08-20", "2026-08-07", "2026-08-07"),
])
def test_noncompliance_accepts_completed_cures_within_notice_window(today, cure_date, resolved_date):
    environment = compliance_desk(today)

    result = environment.respond_to_noncompliance("N-1", "cure", cure_date, "Work completed.")

    assert result["status"] == "cured"
    assert result["resolved_date"] == resolved_date
    assert environment.config.noncompliance_notices["N-1"].remediation_notes == "Work completed."
    assert environment.config.grants["G-1"].termination_risk is False
    event, = environment.config.events.values()
    assert event.kind == "noncompliance_cured"
    assert event.payload == {"grant_id": "G-1", "cure_date": resolved_date}


@pytest.mark.parametrize("cure_date", [None, "2026-08-08"])
def test_completed_cures_after_deadline_still_escalate(cure_date):
    environment = compliance_desk("2026-08-20")

    result = environment.respond_to_noncompliance("N-1", "cure", cure_date, "Work completed late.")

    assert result["status"] == "escalated_to_suspension"
    assert result["resolved_date"] == "2026-08-20"
    assert environment.config.grants["G-1"].termination_risk is True
    event, = environment.config.events.values()
    assert event.kind == "noncompliance_escalated"
    assert event.payload == {"grant_id": "G-1", "reason": "cure past deadline"}


def test_no_cure_response_still_escalates_without_using_a_cure_date():
    environment = compliance_desk()

    result = environment.respond_to_noncompliance("N-1", "no_cure", "2026-08-20", "Work not completed.")

    assert result["status"] == "escalated_to_suspension"
    assert result["resolved_date"] == "2026-08-04"
    assert environment.config.grants["G-1"].termination_risk is True
    event, = environment.config.events.values()
    assert event.payload == {"grant_id": "G-1", "reason": "no_cure"}
