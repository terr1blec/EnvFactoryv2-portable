"""V1-I prompt policy and real offline context/parser contracts.

Policy examples below are synthetic, author-selected inputs and outputs. They do not
prove LLM classification, authenticate evidence, or establish a vendor API's truth.
No runtime canonicalizer or natural-language contract validator is introduced.
"""
from copy import deepcopy
from dataclasses import asdict
import json

import pytest

from src.gen.env_gen.evolve import DEFECT_ACTIONS, _review_input, parse_decision, parse_review
from src.gen.env_gen.prompts import CRITIQUE_PROMPT, EDIT_REVIEW_PROMPT
from src.gen.env_gen.validation import validate_candidate
from src.utils.decorator import ModelOutputValidationError
from tests.test_critique_bindings_merge import _blocks, _critique
from tests.test_envgen_evolve import SOURCE, fixture


def _compact(text):
    return " ".join(text.split())


@pytest.mark.parametrize("prompt", [CRITIQUE_PROMPT, EDIT_REVIEW_PROMPT], ids=["critique", "review"])
def test_governing_authority_is_not_candidate_implementation(prompt):
    text = _compact(prompt)
    for clause in (
        "frozen shared business contracts and the sketch/guidelines",
        "Research supplies grounded details where those contracts are silent",
        "implementation code and docstrings do not override explicit rules",
    ):
        assert clause in text


def test_critique_distinguishes_missing_supported_values_from_unsupported_seed_values():
    text = _compact(CRITIQUE_PROMPT)
    for clause in (
        "If governing requirements conflict, cite the conflict and choose unchanged",
        "an implementation table can be incomplete when the supplied contract explicitly supports the missing value",
        "Real-world plausibility alone is not that evidence",
        "an implementation vocabulary missing values the supplied contract explicitly supports",
        "A value appearing only in a seeded record does not authorize expanding a contractually closed vocabulary",
        "attribute that block to seed/design and choose unchanged",
    ):
        assert clause in text
    assert "add the values the real system commonly uses" not in text
    assert "a closed constant table or vocabulary missing values tasks need" not in text
    assert "contract (its docstrings, schema, sketch and the code shown)" not in text


def test_review_traces_representation_without_inventing_normalization():
    text = _compact(EDIT_REVIEW_PROMPT)
    for clause in (
        "Trace changed values through the affected writers, readers and consumers in the supplied source and contracts",
        "preserve every distinction later business decisions need and the documented output format",
        "a successful witness does not excuse lossy normalization",
        "identity, version, units, temporal constraints or documented normalization",
        "Do not invent a new canonical representation or normalize away contract-required distinctions",
        "An unresolved conflict between governing requirements belongs to critique",
    ):
        assert clause in text


def test_review_distinguishes_unsupported_seed_from_incomplete_implementation():
    text = _compact(EDIT_REVIEW_PROMPT)
    for clause in (
        "A seeded record that violates a contractually closed vocabulary or state-machine rule is a Seed defect",
        "accepting it or dropping its validation is blocking",
        "Distinguish this from an implementation table missing a value the contract explicitly supports",
        "A governing rule stays blocking even when a docstring in the source says otherwise",
        "the governing contract documents the embedded data as part of the tool's result",
    ):
        assert clause in text


@pytest.mark.parametrize("prompt,clauses", [
    pytest.param(CRITIQUE_PROMPT, [
        'Mode "defects" (the batch is not fully qualified)',
        'Mode "complexity" (every phase qualified)',
        "Unreadable or omitted evidence is unknown, not a clean run and not proof of an environment defect",
        "A refused terminal transition, absent approval, stale evidence or exhausted resource is not a source bug",
        "Reproducing a refusal in a fail-before witness proves occurrence, not that accepting the call would be correct",
        "Never hide errors, add task-specific answers or remove valid shortcuts",
        "never deletes or silently clears obligations, violations or history the contract tracks",
        "neither owner permits changing the frozen behavioral target",
        "Both openings still must pass the existing schema and domain rules before the witness runs",
        "Historical published witnesses remain binding for decompose",
    ], id="hard-critique-guards"),
    pytest.param(EDIT_REVIEW_PROMPT, [
        "For a preserved approval, check the required evidence has arrived in the opening or an earlier call",
        "a write that deletes or overwrites records, obligations, violations or history the contract tracks",
        "A stricter refusal is still blocking when it rejects previously valid behavior",
        "baseline_drift counts stale references whose complete candidate and current-baseline replay outcomes agree",
        "lost is NOT a count of unrecoverable data",
        "Always include findings, using [] when there are none",
        "Historical published witnesses also bind decompose",
        "reject with owner=critique and explicitly require withdrawal",
    ], id="hard-review-guards"),
])
def test_precise_v1b_g_h_contracts_survive(prompt, clauses):
    for clause in clauses:
        assert clause in _compact(prompt)


@pytest.mark.asyncio
@pytest.mark.parametrize("supported,attribution", [(True, "environment"), (False, "seed")],
                         ids=["contract-supports-missing-value", "seed-only-unsupported-value"])
async def test_actual_critique_context_preserves_authority_and_implementation_separately(tmp_path, supported, attribution):
    # Deliberately conflicting synthetic implementation/docstring versus policy.
    source = 'SUPPORTED_AMOUNTS = (1,)\n' + SOURCE.replace(
        'if amount < 0:', 'if amount not in SUPPORTED_AMOUNTS:').replace(
        'Increment by a nonnegative amount.', 'Only amount 1 is supported by this implementation.')
    amounts = [1, 2] if supported else [1]
    rule = f"The closed supported amounts are {amounts}; reject other values without mutation."
    sketch = {"description": "Synthetic counter policy", "tools": [
        {"name": "add", "behavior": rule}, {"name": "get", "behavior": "Read stored value"}],
        "entities": []}
    environment = {"source": source, "baseline": source.encode(), "sketch": sketch,
                   "guidelines": [rule], "shared_contracts": {"supported_amounts": amounts},
                   "research": "Rules: add uses integer units; plausible larger amounts do not expand the closed set."}
    untouched = deepcopy(environment)
    folder = tmp_path / "batch"
    _blocks(folder, "counter_add amount=2 refused; synthetic policy example")
    reason = "Synthetic diagnosis only; no edit selected without a complete supported witness."
    output = {"decisions": [{"action": "unchanged", "reason": reason}],
              "blocks": {"B1": f"{attribution}: author-selected synthetic policy case"}}
    prompt, context, decisions = await _critique(folder, {"Counter": environment}, output=output, budget=24000)
    actual = prompt["environments"]["Counter"]
    assert actual["shared_contracts"] == {"supported_amounts": amounts}
    assert actual["guidelines"] == [rule]
    assert json.loads(actual["sketch"]) == {"tools": sketch["tools"][:1], "entities": []}
    assert "SUPPORTED_AMOUNTS = (1,)" in actual["constants"]
    assert "Only amount 1 is supported by this implementation" in actual["code"]
    assert "plausible larger amounts do not expand the closed set" in actual["research"]
    assert context.block_verdicts == output["blocks"]
    assert decisions[0].action == "unchanged" and decisions[0].reason == reason
    assert environment == untouched


def test_actual_review_context_keeps_full_source_contract_and_real_witness(fixture):
    staging = fixture.tmp / "authority-validation"
    staging.mkdir()
    validation = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), fixture.candidate,
                                    fixture.decision, staging, [])
    assert validation["passed"], validation
    environment = {"source": SOURCE, "sketch": fixture.sketch,
                   "guidelines": ["Synthetic approvals require stored evidence."],
                   "shared_contracts": {"output": {"identifier": "opaque string", "version": "integer"}},
                   "research": "Rules: preserve documented units; no inferred vendor API claims.",
                   "publications": ["Keep prior public read contracts"]}
    diff = '-        self.config.value += amount + 1\n+        self.config.value += amount\n'
    payload = _review_input(fixture.decision, environment, {}, validation, diff, 30000, fixture.folder)
    for key in ("sketch", "research", "guidelines", "shared_contracts"):
        assert payload[key] == environment[key]
    assert payload["baseline_source"] == SOURCE and payload["diff"] == diff
    assert payload["prior_publications"] == environment["publications"]
    assert "def add(" in payload["baseline_source"] and "def get(" in payload["baseline_source"]
    observed = json.loads(payload["witness"])
    assert observed[0] == {"assertion": fixture.decision.regression["assertions"][0],
                           "baseline": 3, "candidate": 2}
    assert "2 became 3" in payload["decision"]["evidence"][0]["detail"]
    assert payload["evidence"]["logs/QueryGen/tool.json"]


@pytest.mark.parametrize("claim,cite,owner", [
    ("Governing requirements conflict; cite both and withdraw this target.",
     "shared_contracts requires approval; sketch.add permits omission", "critique"),
    ("Unsupported seeded value is not authorization to expand the closed set.",
     "shared_contracts.supported_amounts=[1]; run.json seeded 2", "critique"),
    ("Implementation still omits an explicitly supported value.",
     "sketch.add supports [1,2]; diff keeps SUPPORTED_AMOUNTS=(1,)", "code"),
    ("Opaque identifiers must remain distinct; numeric conversion is lossy.",
     "synthetic diff: int(identifier) collapses output ids '01' and '1'", "code"),
    ("Units, version identity and documented time representation must survive readback.",
     "synthetic output contract: retain version, units and original effective-date field", "code"),
])
def test_synthetic_blocking_findings_parse_without_claiming_model_classification(claim, cite, owner):
    finding = {"claim": claim, "cite": cite, "blocking": True}
    result = parse_review(json.dumps({"findings": [finding], "owner": owner,
                                     "reason": "Author-selected synthetic policy example", "verdict": "approve"}))
    assert result == {"verdict": "reject", "owner": owner, "findings": [finding],
                      "reason": "Author-selected synthetic policy example"}


def test_conflicting_frozen_target_withdraws_instead_of_rewriting_contract(fixture):
    prior = fixture.decision
    changed = asdict(prior)
    changed["required_behavior"] = ["Accept even when a governing prerequisite is missing"]
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse_decision(changed, fixture.folder, {"Counter": SOURCE.encode()}, DEFECT_ACTIONS,
                       previous=prior, scope_may_grow=True)
    reason = "Synthetic conflict: shared_contracts requires approval but sketch.add forbids it; withdraw unchanged."
    withdrawn = parse_decision({"action": "unchanged", "reason": reason}, fixture.folder,
                               {"Counter": SOURCE.encode()}, DEFECT_ACTIONS, previous=prior)
    assert withdrawn.action == "unchanged" and withdrawn.reason == reason
    assert withdrawn.required_behavior == withdrawn.preserve == withdrawn.evidence == []
    assert withdrawn.regression is None


def test_review_notes_and_explicit_empty_findings_do_not_invent_a_blocker():
    note = {"claim": "Unchanged unrelated gap is outside the declared rule.", "blocking": False}
    for findings in ([], [note]):
        result = parse_review({"findings": findings, "reason": "Synthetic scope example"})
        assert result["verdict"] == "approve" and result["owner"] is None
        assert result["findings"] == findings
    with pytest.raises(ModelOutputValidationError, match="findings"):
        parse_review({"owner": "critique", "reason": "An absent findings list is not a verdict"})
