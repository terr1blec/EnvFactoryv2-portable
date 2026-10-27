import copy
import importlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _env(name, state=None):
    module = importlib.import_module(f"envs.tools.{name}")
    return getattr(module, name)(copy.deepcopy(state or {}))


def _dump(env):
    return env.config.model_dump(mode="json")


# ---------------------------------------------------------------- 1. pharmacy payment vs reversed claim
def _pharmacy_with_remittance(claim_status):
    state = _dump(_env("PharmacyBenefitAdjudicationDesk"))
    state["claims"]["CLM-000001"] = {"claim_id": "CLM-000001", "pharmacy_id": "1234567",
                                     "adjudication_status": claim_status}
    state["remittances"]["REM-000001"] = {
        "remittance_id": "REM-000001", "pharmacy_id": "1234567", "period_start": "2026-01-01",
        "period_end": "2026-01-31", "claims_paid_count": 1, "gross_paid": 890.0, "net_paid": 890.0,
        "claim_ids": ["CLM-000001"], "status": "approved"}
    return _env("PharmacyBenefitAdjudicationDesk", state)


def test_pharmacy_payment_refused_for_reversed_claim():
    env = _pharmacy_with_remittance("reversed")
    result = env.record_pharmacy_payment("REM-000001", "2026-02-01", "eft", "TRACE-1")
    assert result["error"]["code"] == "remittance_not_payable"
    assert env.config.remittances["REM-000001"].status == "approved"


def test_pharmacy_payment_still_works_for_paid_claim():
    env = _pharmacy_with_remittance("paid")
    result = env.record_pharmacy_payment("REM-000001", "2026-02-01", "eft", "TRACE-1")
    assert result["status"] == "paid"


# ---------------------------------------------------------------- 2. rent schedule final period
def _lease_charges(end_date, start_date="2026-09-01", rent=1500.0, frequency="Monthly"):
    env = _env("PropertyManagementDesk")
    result = env.create_lease("Unit-1", ["Tenant-1"], start_date, end_date, start_date, rent,
                              frequency, 0.0)
    assert "Id" in result, result
    rows = [c for c in env.config.rent_charges.values() if c.lease_id == result["Id"]]
    return sorted(rows, key=lambda c: c.period_start)


def test_rent_final_one_day_period_is_prorated_not_full():
    rows = _lease_charges("2027-09-01")
    assert len(rows) == 13
    assert all(r.amount == 1500.0 for r in rows[:12])
    assert rows[12].period_start == rows[12].period_end == "2027-09-01"
    assert rows[12].amount == pytest.approx(1500.0 / 30, abs=0.01)


def test_rent_full_final_month_is_not_prorated():
    rows = _lease_charges("2027-08-31")
    assert len(rows) == 12
    assert all(r.amount == 1500.0 for r in rows)


def test_rent_partial_final_month_prorated_by_days():
    rows = _lease_charges("2026-10-10", rent=3100.0)
    assert [r.amount for r in rows] == [3100.0, pytest.approx(3100.0 * 10 / 31, abs=0.01)]


def test_rent_partial_final_week_prorated_by_days():
    rows = _lease_charges("2026-09-10", rent=700.0, frequency="Weekly")
    assert [r.amount for r in rows] == [700.0, pytest.approx(700.0 * 3 / 7, abs=0.01)]


# ---------------------------------------------------------------- 3. superseded lab results
NITRATE_PERIOD = ("NITRATE", "2026-05-01", "2026-05-19")


def _water_with_amendment(value, text=None):
    state = _dump(_env("DrinkingWaterComplianceDesk"))
    original = state["results"]["LR-2026-000034"]
    state["results"]["LR-2026-000099"] = dict(
        original, result_id="LR-2026-000099", result_value=value, result_text=text,
        result_status="amended", amendment_reason="lab correction", compliance_flags=[])
    return _env("DrinkingWaterComplianceDesk", state)


def test_amended_result_supersedes_original_in_determination():
    env = _water_with_amendment(0.5)
    out = env.compute_compliance_determination(*NITRATE_PERIOD)
    assert out["determination"]["computed_value"] == 0.5
    assert out["determination"]["input_result_ids"] == ["LR-2026-000099"]


def test_null_amendment_withdraws_original_result():
    env = _water_with_amendment(None)
    out = env.compute_compliance_determination(*NITRATE_PERIOD)
    assert out["error"]["code"] == "INSUFFICIENT_SAMPLES"


def test_unamended_results_unchanged_in_determination():
    env = _env("DrinkingWaterComplianceDesk")
    out = env.compute_compliance_determination(*NITRATE_PERIOD)
    assert out["determination"]["computed_value"] == 2.1
    assert out["determination"]["input_result_ids"] == ["LR-2026-000034"]


def test_submitted_report_records_results_actually_used():
    env = _water_with_amendment(0.5)
    out = env.submit_compliance_report("swtr_monthly_operational_report", "2026-05-01",
                                       "2026-05-19", "2026-05-20")
    assert out["result_ids_used"]
    assert set(out["result_values_used"]) == set(out["result_ids_used"])
    swtr = [r for r in env.config.results.values()
            if env.config.samples[r.sample_id].rule_code == "SWTR"]
    assert set(out["result_ids_used"]) == {r.result_id for r in swtr}
    assert env.config.state_reports[out["report_id"]].result_ids_used == out["result_ids_used"]


def test_submitted_report_excludes_superseded_and_withdrawn_results():
    state = _dump(_env("DrinkingWaterComplianceDesk"))
    swtr = [r for r in state["results"].values()
            if state["samples"][r["sample_id"]]["rule_code"] == "SWTR"]
    original = swtr[0]
    state["results"]["LR-2026-000098"] = dict(
        original, result_id="LR-2026-000098", result_value=None, result_text=None,
        result_status="amended", amendment_reason="withdrawn", compliance_flags=[])
    env = _env("DrinkingWaterComplianceDesk", state)
    out = env.submit_compliance_report("swtr_monthly_operational_report", "2026-05-01",
                                       "2026-05-19", "2026-05-20")
    assert original["result_id"] not in out["result_ids_used"]
    assert "LR-2026-000098" not in out["result_ids_used"]
    assert len(out["result_ids_used"]) == len(swtr) - 1


# ---------------------------------------------------------------- 4. no_read placeholder reads
def _meter_with_no_read(status, codes):
    state = _dump(_env("MeterFieldServiceDesk"))
    cycle = dict(state["read_cycles"]["RC-2026-03-R15"], cycle_id="RC-2026-05-R15", status="in_progress",
                 read_window_start="2026-05-11", read_window_end="2026-05-15", exported_at="",
                 closed_at="", billing_batch_reference="")
    state["read_cycles"]["RC-2026-05-R15"] = cycle
    actual = dict(state["meter_reads"]["RD-2026-03-0031191"], read_id="RD-2026-05-0000001",
                  cycle_id="RC-2026-05-R15", read_date="2026-05-12", register_reading=118500.0,
                  status="pending", exception_codes=[])
    placeholder = dict(state["meter_reads"]["RD-2026-03-0031192"], read_id="RD-2026-05-0000002",
                       cycle_id="RC-2026-05-R15", read_date="2026-05-12", register_reading=0.0,
                       read_type="no_read", consumption_units=0.0, status=status, exception_codes=codes)
    state["meter_reads"]["RD-2026-05-0000001"] = actual
    state["meter_reads"]["RD-2026-05-0000002"] = placeholder
    return _env("MeterFieldServiceDesk", state)


def test_accepting_no_read_is_refused():
    env = _meter_with_no_read("exception", ["missing_read"])
    out = env.resolve_read_exception("RD-2026-05-0000002", "accept", "looks fine")
    assert "error" in out
    read = env.config.meter_reads["RD-2026-05-0000002"]
    assert read.status == "exception" and read.resolution == ""


def test_estimating_no_read_is_still_allowed():
    env = _meter_with_no_read("exception", ["missing_read"])
    out = env.resolve_read_exception("RD-2026-05-0000002", "estimate", "estimated from history")
    assert out["status"] == "validated" and out["read_type"] == "estimated"


@pytest.mark.parametrize("status,codes", [("exception", ["missing_read"]), ("validated", []), ("pending", [])])
def test_export_refuses_cycle_with_no_read(status, codes):
    env = _meter_with_no_read(status, codes)
    out = env.export_read_cycle("RC-2026-05-R15")
    assert out["error"]["code"] == "READ_CYCLE_NOT_EXPORTABLE"
    assert env.config.read_cycles["RC-2026-05-R15"].status != "exported"
    assert env.config.meter_reads["RD-2026-05-0000002"].status != "exported"


# ---------------------------------------------------------------- 5. licence approval comes from the agency
def _export_desk(decisions=None):
    state = _dump(_env("ExportComplianceDesk"))
    state["licenses"]["LIC-000090"] = {
        "license_id": "LIC-000090", "product_ids": ["PRD-000101"], "consignee_id": "PTY-1",
        "end_user_id": "PTY-1", "destination_country": "DE", "value_usd": 1000.0,
        "submitted_at": "2025-05-01T00:00:00Z", "status": "submitted"}
    if decisions is not None:
        state["agency_decisions"] = decisions
    return _env("ExportComplianceDesk", state)


def test_agent_cannot_approve_license_without_agency_decision():
    env = _export_desk()
    out = env.record_license_decision("LIC-000090", "approved", "2025-05-10")
    assert out["error"]["code"] == "LIC_NO_AGENCY_DECISION"
    assert env.config.licenses["LIC-000090"].status == "submitted"
    assert env.config.licenses["LIC-000090"].license_number is None


def test_agent_can_approve_license_with_matching_agency_decision():
    env = _export_desk({"AD-1": {"decision_id": "AD-1", "license_id": "LIC-000090", "outcome": "approved",
                                 "issued_at": "2025-05-10"}})
    out = env.record_license_decision("LIC-000090", "approved", "2025-05-10")
    assert out["status"] == "approved" and out["license_number"]


def test_agency_decision_for_other_license_or_outcome_does_not_authorize():
    env = _export_desk({"AD-1": {"decision_id": "AD-1", "license_id": "LIC-000091", "outcome": "approved"},
                        "AD-2": {"decision_id": "AD-2", "license_id": "LIC-000090", "outcome": "denied"}})
    out = env.record_license_decision("LIC-000090", "approved", "2025-05-10")
    assert out["error"]["code"] == "LIC_NO_AGENCY_DECISION"


def test_denial_and_return_remain_recordable():
    for outcome in ("denied", "returned_without_action"):
        env = _export_desk()
        assert env.record_license_decision("LIC-000090", outcome, "2025-05-10")["status"] == outcome


# ---------------------------------------------------------------- 6. opening an environment must not change its state
def _payables_with_stale_balance():
    state = _dump(_env("PayablesDesk"))
    vendor_id = next(iter(state["vendors"]))
    state["vendors"][vendor_id]["balance"] = 777.0  # stale derived value, as left by a raw edit
    return state, vendor_id


def test_payables_open_keeps_stored_vendor_balance():
    state, vendor_id = _payables_with_stale_balance()
    assert _dump(_env("PayablesDesk", state)) == state


def test_payables_reads_report_derived_vendor_balance():
    state, vendor_id = _payables_with_stale_balance()
    env = _env("PayablesDesk", state)
    row = env.get_vendor(vendor_id)
    assert json.dumps(row).count("777") == 0


def test_rangeland_reads_derive_overdue_without_writing():
    state = _dump(_env("RangelandGrazingDesk"))
    state["uses"]["use-1"] = {"use_id": "use-1", "permit_id": "prm-1", "permit_number": "2701234",
                              "grazing_year": 2026, "billed_aum": 10.0, "gross_fee_usd": 13.5,
                              "bill_date": "2026-03-01", "due_date": "2026-04-01", "status": "billed"}
    env = _env("RangelandGrazingDesk", state)
    assert env.get_billing("use-1")["status"] == "overdue"
    assert [row["use_id"] for row in env.list_billings(status="overdue")["data"]] == ["use-1"]
    env.check_compliance()
    assert _dump(env)["uses"]["use-1"]["status"] == "billed"  # stored status is rewritten only by advance()


def _mining_opening():
    claimant = {"claimant_id": "cst_self", "legal_name": "Desk Operator", "holder_type": "individual",
                "state": "NV", "is_desk_operator": True, "claims_held_count": 5}
    claim = {"claim_id": "clm_0007", "claim_type": "lode", "commodity": "gold", "location_name": "Big Lode",
             "location_date": "2025-01-10", "state": "NV", "county": "Nye", "mining_district": "Bullfrog",
             "legal_description": "T1N R2E S3", "survey_acres": 20.0, "claimant_id": "cst_self",
             "active": True, "assessment_year_current": 2025}
    return {"claimants": {"cst_self": claimant}, "claims": {"clm_0007": claim}}


def test_mining_open_does_not_change_state():
    state = _mining_opening()
    opened = _dump(_env("MiningClaimsDesk", state))
    assert opened["claimants"]["cst_self"]["claims_held_count"] == 5
    assert opened["reference_tables"] == {} and opened["claim_id_seq"] == 0
    assert _dump(_env("MiningClaimsDesk", opened)) == opened


def test_mining_reads_use_derived_counts_and_reference_data():
    env = _env("MiningClaimsDesk", _mining_opening())
    assert env.get_claimant("cst_self")["claims_held_count"] == 1
    assert env.list_claimants()["claimants"][0]["claims_held_count"] == 1
    tables = env.get_reference_data("claim_types")["tables"]["claim_types"]
    assert {row["code"] for row in tables} == {"lode", "placer", "mill_site", "tunnel_site"}
    assert env.get_reference_data("acreage_limits")["tables"]["acreage_limits"]["lode"] == 20.66


def test_mining_new_ids_still_follow_seeded_ids():
    env = _env("MiningClaimsDesk", _mining_opening())
    assert env._next_claim_id() == "clm_0008"


# ---- open -> dump scan over every registered environment
ENV_NAMES = sorted(json.loads((ROOT / "configs" / "environment_config.json").read_text()))
RL_DATA = ROOT / "data" / "rl" / "toolagent_slime_train.jsonl"


def _shift_clock(value, days=45):
    match = re.match(r"(\d{4}-\d{2}-\d{2})(.*)", value)
    if not match:
        return None
    moved = datetime.strptime(match.group(1), "%Y-%m-%d") + timedelta(days=days)
    return moved.strftime("%Y-%m-%d") + match.group(2)


def _opened_vs_model(name, state):
    """Return (dump after opening, dump of the plain state model) for an opening."""
    env = _env(name, state)
    return _dump(env), type(env.config)(**copy.deepcopy(state)).model_dump(mode="json")


@pytest.mark.parametrize("name", ENV_NAMES)
def test_default_world_open_is_idempotent(name):
    first = _dump(_env(name))
    second = _dump(_env(name, first))
    assert second == first
    assert _dump(_env(name, second)) == second


@pytest.mark.parametrize("name", ENV_NAMES)
def test_open_does_not_recompute_clock_derived_state(name):
    state = _dump(_env(name))
    for key in ("current_time", "today"):
        if isinstance(state.get(key), str) and _shift_clock(state[key]):
            state[key] = _shift_clock(state[key])
            break
    else:
        return
    opened, plain = _opened_vs_model(name, state)
    assert opened == plain


# Known remaining drift: Rangeland floors permit_seq at open (pinned by test_generated_authoring_fixtures).
COUNTER_DRIFT_ON_OPEN = {"RangelandGrazingDesk"}


@pytest.mark.parametrize("name", [n for n in ENV_NAMES if n not in COUNTER_DRIFT_ON_OPEN])
def test_open_does_not_advance_stale_counters(name):
    state = _dump(_env(name))
    stale = [k for k, v in state.items() if type(v) is int and re.search(r"(seq|counter)", k)]
    if not stale:
        return
    for key in stale:
        state[key] = 1
    try:
        plain = type(_env(name).config)(**copy.deepcopy(state)).model_dump(mode="json")
    except ValueError:
        return
    assert _dump(_env(name, state)) == plain


@pytest.mark.skipif(not RL_DATA.exists(), reason="no RL dataset snapshot")
def test_saved_openings_do_not_drift_on_open():
    drifted = {}
    for line in RL_DATA.read_text().splitlines():
        for name, state in json.loads(line)["metadata"]["initial_state"].items():
            if name in ENV_NAMES and name not in drifted:
                opened, plain = _opened_vs_model(name, state)
                if opened != plain or _dump(_env(name, opened)) != opened:
                    drifted[name] = [k for k in opened if opened[k] != plain.get(k)]
    assert not drifted, drifted


def test_registry_hashes_match_sources():
    """EnvEvo and env reuse refuse an entry whose code_sha256 no longer matches its file."""
    import hashlib
    stale = []
    for name in ("configs/environment_config.json", "configs/environment_builtin_config.json"):
        for env, entry in json.loads((ROOT / name).read_text()).items():
            if isinstance(entry, dict) and entry.get("code_sha256"):
                if hashlib.sha256((ROOT / entry["path"]).read_bytes()).hexdigest() != entry["code_sha256"]:
                    stale.append(env)
    assert not stale, f"registry code_sha256 is stale for {stale}"
