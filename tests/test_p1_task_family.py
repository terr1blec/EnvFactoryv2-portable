import pytest
from src.gen.task_family import freeze_world, WorldPerturbation, default_contrastive_trio, build_contrastive_family
from src.data.process_data import split_raw_data, _family_metadata
from src.utils.hashing import sha256_text


def test_family():
    base = freeze_world({"HR": {"authorized": True}}, ["HR"])
    change = WorldPerturbation(perturbation_id="missing", description="Withdraw authorization",
                              edits=[{"path": "/HR/authorized", "op": "set", "value": False}],
                              expected_effect="Stop")
    specs = default_contrastive_trio("Process request", conflict_perturbation=change)
    family = build_contrastive_family(base, specs)
    assert family.split_group == family.family_id
    assert len(family.variants) == 3
    assert family.variants[0].delta_sha256 is None
    assert family.variants[0].variant_world.state_sha256 == base.state_sha256
    assert family.variants[1].delta_sha256
    assert family.variants[1].variant_world.state_sha256 != base.state_sha256
    family.variants[0].variant_world.state["HR"]["authorized"] = "changed"
    assert base.state["HR"]["authorized"] is True
    assert family.variants[2].variant_world.state["HR"]["authorized"] is True
    assert family.model_validate_json(family.model_dump_json()) == family
    class Manager:
        def canonicalize_config(self, env, state):
            return state
        def validate_state(self, env, state):
            raise ValueError("Invalid domain state")
    with pytest.raises(ValueError, match="Invalid domain"):
        build_contrastive_family(base, specs, tool_manager=Manager())


def test_templates():
    specs = default_contrastive_trio("Review request", forbidden_env="Payroll")
    assert [s.expected_action_mode for s in specs] == ["mutate", "noop_hold", "readonly_reply"]
    assert specs[1].archetype == "boundary_prohibition"
    assert "Payroll" in specs[1].constraint_overlay[0]


def test_split_legacy_and_family():
    old = [(str(i), {"id": str(i)}) for i in range(20)]
    train, val = split_raw_data(old, .5)
    expected = set(sorted((str(i) for i in range(20)), key=sha256_text)[:10])
    assert train == [x for x in old if x[0] in expected]
    assert val == [x for x in old if x[0] not in expected]
    samples = [(str(i), {"id": str(i), "metadata": {"family_id": str(i // 3)}}) for i in range(12)]
    train, val = split_raw_data(samples, .5)
    assert {x[1]["metadata"]["family_id"] for x in train}.isdisjoint(
        {x[1]["metadata"]["family_id"] for x in val})
    assert _family_metadata({}) == {}
    assert _family_metadata({"task": {"construction": {"variant_id": "v"}}}) == {"variant_id": "v"}
    mixed = [("a", {"id": "a", "metadata": {"family_id": "shared"}}),
             ("b", {"id": "b", "task": {"construction": {"split_group": "shared"}}}),
             ("c", {"id": "c"})]
    train, val = split_raw_data(mixed, .5)
    assert any({"a", "b"}.issubset({p for p, _ in split}) for split in (train, val))
