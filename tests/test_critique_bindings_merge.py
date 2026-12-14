"""V1-F critique context wiring: synthetic saved blocks, real builder, no model calls.

These records exercise batch_blocks; they are not authenticated production logs.
Explicit bindings retain complete definitions, not a full-prompt hard character cap.
"""
from copy import deepcopy
from dataclasses import asdict
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.gen.env_gen import evidence
import src.gen.env_gen.evolve as evolution
from src.utils.decorator import ModelOutputValidationError


pytestmark = pytest.mark.asyncio


def _source(owner="Desk", marker="desk"):
    """Long prefix and bodies with distinct head/middle/tail content."""
    snippets = {}
    for name in ("_global", "__init__", "operate", "_private", "_scope"):
        indent = "" if name == "_global" else "    "
        args = "config" if name == "_global" else "self, config=None"
        decorator = indent + "@tool\n" if name == "operate" else ""
        body = [f'{indent}    value = "{marker}:{name}:head"\n']
        body += [f'{indent}    value = "{marker}:{name}:padding:{i:03d}"\n' for i in range(140)]
        body += [f'{indent}    if config == "fail":\n',
                 f'{indent}        raise ValueError("{marker}:{name}:specific recorded failure message")\n']
        body += [f'{indent}    value = "{marker}:{name}:tail-padding:{i:03d}"\n' for i in range(100)]
        body += [f'{indent}    return "{marker}:{name}:tail"\n']
        binding = name if name == "_global" else f"{owner}.{name}"
        snippets[binding] = decorator + f"{indent}def {name}({args}):\n" + "".join(body)
    source = "from src.utils.decorator import tool\n"
    source += "".join(f'PREFIX_{i} = "unused source prefix {i}"\n' for i in range(300))
    source += 'POLICY: dict = {"keep_permissions": True}\n\n'
    source += snippets["_global"] + f"\nclass {owner}:\n"
    source += "\n".join(snippets[f"{owner}.{name}"] for name in ("__init__", "operate", "_private", "_scope"))
    source += f"\nTOOL_CLASS = {owner}\n"
    return source, snippets


def _environment(source, **metadata):
    return {"source": source, "baseline": source.encode(),
            "sketch": {"description": "A synthetic desk", "tools": [{"name": "operate"}],
                       "guidelines": ["Keep original authoring permissions"]}, **metadata}


def _trace(env, name):
    return f'File "/synthetic/envs/{env}.py", line 999, in {name}\nRuntimeError: synthetic failure'


def _blocks(folder, detail):
    """Use the real failed-chain record path rather than mocking batch_blocks."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({"chains": [
        {"stage": "Seed", "outcome": "failed", "error": detail}]}))
    found = evidence.batch_blocks(folder)
    assert set(found) == {"B1"}
    return found


async def _critique(folder, environments, *, packet=None, previous=None, feedback=None,
                    budget=1800, mode="defects", output=None, context=None):
    folder.mkdir(parents=True, exist_ok=True)
    gen = object.__new__(evolution.EnvEvolution)
    gen.config = SimpleNamespace(max_evidence_chars=budget, max_evolve_actions=3)
    gen.critique_agent = SimpleNamespace(name="OfflineCritique")
    context = context or evolution.EvolveContext("v1f", previous_decision=previous,
                                               validation_feedback=feedback)
    seen = []

    async def stage(agent, *, build_prompt, **kwargs):
        assert agent is gen.critique_agent
        assert kwargs["context"] is context
        assert kwargs["id"] == "v1f" and kwargs["sub_id"] == "CritiqueAgent"
        assert kwargs["tags"] == ("decision",) and kwargs["bare_json_tag"] == "decision"
        prompt = json.loads(build_prompt())
        seen.append(prompt)
        raw = output
        if raw is None:
            raw = {"decisions": [{"action": "unchanged", "reason": "Synthetic context probe only"}]}
            if "blocks" in prompt:
                raw["blocks"] = {key: "unknown: Synthetic fixture does not establish blame" for key in prompt["blocks"]}
        return {"decision": raw}

    gen._run_stage = stage
    decisions = await evolution.EnvEvolution._critique.__wrapped__(
        gen, context, folder, packet or {}, environments, evolution.DEFECT_ACTIONS, mode)
    assert len(seen) == 1
    return seen[0], context, decisions


@pytest.mark.parametrize("name", ["__init__", "_global", "operate", "_private"])
@pytest.mark.parametrize("signal", ["traceback", "raise_message"])
async def test_actual_blocks_keep_complete_long_failure_definitions(tmp_path, name, signal):
    source, snippets = _source()
    binding = name if name == "_global" else f"Desk.{name}"
    clue = _trace("Desk", name) if signal == "traceback" else f"desk:{name}:specific recorded failure message"
    # The clue is deliberately outside the displayed 2400-character block excerpt.
    detail = "before detail " * 250 + clue + " after detail" * 250
    folder = tmp_path / "batch"
    found = _blocks(folder, detail)
    assert clue not in evidence._excerpt(detail, 2400)
    assert evidence.failure_sites("Desk", source, detail) == [name]
    prompt, context, decisions = await _critique(folder, {"Desk": _environment(source)}, budget=1200)
    actual = prompt["environments"]["Desk"]
    assert actual.get("bindings") == {binding: snippets[binding]}
    assert len(snippets[binding]) > 1200
    assert snippets[binding] not in actual["code"]  # Not duplicated in ordinary excerpts.
    assert prompt["blocks"]["B1"] == {**found["B1"], "detail": evidence._excerpt(detail, 2400)}
    assert context.block_verdicts == {"B1": "unknown: Synthetic fixture does not establish blame"}
    assert [decision.action for decision in decisions] == ["unchanged"]


@pytest.mark.parametrize("scope", [["Desk._scope"], ["_global"], ["POLICY"], ["Desk._scope", "_global", "POLICY"]])
async def test_previous_scope_is_exact_and_local_even_with_same_owner_in_peer(tmp_path, scope):
    source, snippets = _source()
    peer, _ = _source(marker="peer")  # Same AST owner/binding names do not imply the same environment.
    previous = evolution.EvolutionDecision("repair", "Desk", regression={"scope": scope})
    prior = deepcopy(asdict(previous))
    prompt, context, _ = await _critique(tmp_path / "batch", {
        "Desk": _environment(source), "Peer": _environment(peer)}, previous=previous, budget=1000)
    expected = {name: ('POLICY: dict = {"keep_permissions": True}\n' if name == "POLICY" else snippets[name])
                for name in scope}
    assert prompt["environments"]["Desk"].get("bindings") == expected
    assert not prompt["environments"]["Peer"].get("bindings")
    assert prompt["max_actions"] == 1 and "blocks" not in prompt
    assert context.block_verdicts == {} and asdict(previous) == prior


@pytest.mark.parametrize("previous", [
    None, evolution.EvolutionDecision("repair", "Other", regression={"scope": ["Desk._scope"]}),
    evolution.EvolutionDecision("repair", "Desk", regression=None),
])
async def test_no_previous_same_environment_scope_does_not_add_bindings(tmp_path, previous):
    source, _ = _source()
    prompt, _, _ = await _critique(tmp_path / "batch", {"Desk": _environment(source)}, previous=previous)
    assert not prompt["environments"]["Desk"].get("bindings")


@pytest.mark.parametrize("mode", ["defects", "complexity"])
async def test_packet_citations_are_not_exact_bindings_without_real_blocks(tmp_path, monkeypatch, mode):
    source, snippets = _source()
    folder = tmp_path / "batch"
    clue = _trace("Desk", "operate")
    if mode == "complexity":
        _blocks(folder, clue)
        # Complexity must not even read saved blocks.
        monkeypatch.setattr(evolution, "batch_blocks", Mock(side_effect=AssertionError("Complexity scanned blocks")))
    packet = {"logs/QueryGen/synthetic.json": clue}
    prompt, _, _ = await _critique(folder, {"Desk": _environment(source)}, packet=packet, mode=mode, budget=1800)
    actual = prompt["environments"]["Desk"]
    assert "bindings" not in actual and "blocks" not in prompt
    assert actual["failure_sites"] == ["operate"]
    assert actual["code"] and snippets["Desk.operate"] not in actual["code"]
    expected = evidence.environment_context("Desk", source, _environment(source)["sketch"],
                                            evolution._citation_text(packet, {}), 1800)
    for key, value in expected.items():
        assert actual[key] == value
    assert prompt["evidence"] == packet


async def test_traceback_bindings_do_not_leak_into_peer_with_same_bare_names(tmp_path):
    source, snippets = _source()
    peer, _ = _source(owner="Peer", marker="peer")
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "_global") + "\n" + _trace("Desk", "operate"))
    prompt, _, _ = await _critique(folder, {"Peer": _environment(peer), "Desk": _environment(source)})
    assert prompt["environments"]["Desk"].get("bindings") == {
        "_global": snippets["_global"], "Desk.operate": snippets["Desk.operate"]}
    assert not prompt["environments"]["Peer"].get("bindings")
    assert "peer_operate" in prompt["environments"]["Peer"]["tools"]


async def test_metadata_and_budget_allocation_survive_explicit_binding_soft_limit(tmp_path, monkeypatch):
    source, snippets = _source()
    peer, _ = _source(owner="Peer", marker="peer")
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "operate"))
    packet = {"summary": "desk_operate and peer_operate were considered"}
    feedback = {"validation": {"failure_stage": "review", "reason": "Keep original scope visible"}}
    publications = ["repair: preserve prior result envelope"]
    environments = {
        "Desk": _environment(source, actions=("repair", "clarify"), guidelines=["Dedicated guidance"],
                             shared_contracts={"wire": {"permission": "read-only"}}, publications=publications,
                             changed_since_batch=True, research="Rules: Keep the authoring contract."),
        "Peer": _environment(peer, publications=["clarify: preserve peer docs"]),
        "Changed": _environment(peer, changed_since_batch=True, publications=["repair: changed source"]),
        "Quiet": _environment(peer, publications=["Uncited history stays out"]),
    }
    untouched = deepcopy(environments)
    calls = []
    original = evolution.environment_context

    def capture(env, source, sketch, text, share, research="", **kwargs):
        result = original(env, source, sketch, text, share, research, **kwargs)
        calls.append((env, share, research, kwargs, result))
        return result

    monkeypatch.setattr(evolution, "environment_context", capture)
    rejections = {"Desk": ["repair: earlier same-source failure"]}
    monkeypatch.setattr(evolution, "earlier_rejections", lambda *_args: rejections)
    prompt, _, _ = await _critique(folder, environments, packet=packet, feedback=feedback, budget=2400)
    desk = prompt["environments"]["Desk"]
    assert calls[0][0:3] == ("Desk", 1200, environments["Desk"]["research"])
    assert all(share == 0 for _, share, _, _, _ in calls[1:])
    assert desk.get("bindings") == {"Desk.operate": snippets["Desk.operate"]}
    assert len(json.dumps(desk["bindings"])) > 2400  # Existing complete-binding soft-limit semantics.
    assert desk["actions"] == ["repair", "clarify"] and desk["guidelines"] == ["Dedicated guidance"]
    assert desk["shared_contracts"] == environments["Desk"]["shared_contracts"]
    assert desk["prior_publications"] == publications and desk["changed_since_batch"] is True
    assert prompt["environments"]["Peer"]["guidelines"] == environments["Peer"]["sketch"]["guidelines"]
    assert prompt["environments"]["Peer"]["prior_publications"] == environments["Peer"]["publications"]
    assert prompt["environments"]["Changed"]["prior_publications"] == environments["Changed"]["publications"]
    assert "prior_publications" not in prompt["environments"]["Quiet"]
    assert prompt["actions"] == [*evolution.DEFECT_ACTIONS, "unchanged"] and prompt["max_actions"] == 3
    assert prompt["validation_feedback"] == feedback and prompt["earlier_rejections"] == rejections
    assert prompt["evidence"] == packet and environments == untouched


@pytest.mark.parametrize("verdicts", [None, {}, {"B1": "environment"}, {"B1": "invented: reason"}])
async def test_binding_context_does_not_bypass_block_attribution(tmp_path, verdicts):
    source, _ = _source()
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "operate"))
    output = {"decisions": [{"action": "unchanged", "reason": "No blame inferred"}]}
    if verdicts is not None:
        output["blocks"] = verdicts
    with pytest.raises(ModelOutputValidationError, match="verdict"):
        await _critique(folder, {"Desk": _environment(source)}, output=output)


async def test_failure_bindings_do_not_authorize_correction_scope_growth(tmp_path):
    source, _ = _source()
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "_scope"))
    previous = evolution.EvolutionDecision("repair", "Desk", "Keep the original diagnosis",
        [{"path": "run.json", "detail": "Synthetic saved failure"}], ["Preserve behavior"], ["Preserve permissions"],
        {"scope": ["Desk.operate"], "initial_state": {},
         "calls": [{"tool": "desk_operate", "arguments": {}}],
         "assertions": [{"target": "result", "call": 0, "path": "", "equals": "expected"}]})
    output = asdict(previous)
    output["regression"]["scope"].append("Desk._scope")
    with pytest.raises(ModelOutputValidationError, match="expand repair scope"):
        await _critique(folder, {"Desk": _environment(source)}, previous=previous, output=output)


async def test_correction_uses_block_and_prior_scope_without_reattributing_blocks(tmp_path):
    source, snippets = _source()
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "operate"))
    previous = evolution.EvolutionDecision("repair", "Desk", regression={"scope": ["Desk._scope"]})
    context = evolution.EvolveContext("v1f", previous_decision=previous,
                                      block_verdicts={"B1": "unknown: Prior attribution"})
    prompt, context, _ = await _critique(folder, {"Desk": _environment(source)}, context=context)
    assert prompt["environments"]["Desk"].get("bindings") == {
        "Desk.operate": snippets["Desk.operate"], "Desk._scope": snippets["Desk._scope"]}
    assert "blocks" not in prompt and context.block_verdicts == {} and prompt["max_actions"] == 1


@pytest.mark.parametrize("name", ["__init__", "operate", "_private"])
async def test_actual_tool_class_alias_uses_recognized_ast_owner_in_prompt(tmp_path, name):
    from src.tools.tool_manager import ToolManager

    source, snippets = _source(owner="ActualDesk")
    source = "from pydantic import BaseModel\nclass State(BaseModel):\n    value: int = 0\n" + source
    source += "DATABASE_SCHEMA = [State]\n"
    constructor = snippets["ActualDesk.__init__"].replace(
        "    def __init__(self, config=None):\n",
        "    def __init__(self, config: dict):\n        self.config = State(**(config or {}))\n").replace(
        '        return "desk:__init__:tail"\n', "        return None\n")
    operation = snippets["ActualDesk.operate"].replace(
        "    def operate(self, config=None):\n",
        '    def operate(self) -> str:\n        """Read a deterministic status."""\n        config = None\n')
    for binding, replacement in (("ActualDesk.__init__", constructor), ("ActualDesk.operate", operation)):
        source = source.replace(snippets[binding], replacement)
        snippets[binding] = replacement
    path = tmp_path / "Alias.py"
    path.write_text(source)
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        assert manager.register_server("Alias", str(path))
        assert "alias_operate" in manager.tools
        assert manager._servers["Alias"]["tool_class"].__name__ == "ActualDesk"
    finally:
        manager.shutdown()
    clue = _trace("Alias", name)
    assert evidence.failure_sites("Alias", source, clue) == [name]
    # This was the fixed-slime assumption's counterexample, not a universal owner parser.
    blind = evidence.environment_context("Alias", source, {}, clue, 1000,
                                         bindings=[name, f"Alias.{name}"])
    assert blind["bindings"] == {}
    folder = tmp_path / "batch"
    _blocks(folder, clue)
    prompt, _, _ = await _critique(folder, {"Alias": _environment(source)}, budget=1000)
    assert prompt["environments"]["Alias"].get("bindings") == {
        f"ActualDesk.{name}": snippets[f"ActualDesk.{name}"]}


async def test_module_only_failure_has_bare_binding_without_a_tool_class(tmp_path):
    _, snippets = _source()
    source = snippets["_global"]
    folder = tmp_path / "batch"
    _blocks(folder, _trace("ModuleOnly", "_global"))
    prompt, _, _ = await _critique(folder, {"ModuleOnly": _environment(source)}, budget=800)
    actual = prompt["environments"]["ModuleOnly"]
    assert actual.get("bindings") == {"_global": source}
    assert actual["tools"] == {}


@pytest.mark.parametrize("invalid", [False, True])
async def test_no_recognized_sites_do_not_parse_a_new_owner(tmp_path, monkeypatch, invalid):
    source = "class broken(:\n" if invalid else _source()[0]
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "not_a_definition"))
    owner_probe = Mock(side_effect=AssertionError("No-site input must not perform owner lookup"))
    monkeypatch.setattr(evolution, "tool_methods", owner_probe, raising=False)
    previous = evolution.EvolutionDecision("repair", "Desk", regression={"scope": ["POLICY"]})
    prompt, _, _ = await _critique(folder, {"Desk": _environment(source)}, previous=previous)
    owner_probe.assert_not_called()
    actual = prompt["environments"]["Desk"]
    if invalid:
        assert actual["source"] == source and "bindings" not in actual
    else:
        assert actual.get("bindings") == {"POLICY": 'POLICY: dict = {"keep_permissions": True}\n'}


async def test_inherited_name_collision_keeps_global_and_only_recognized_method_owner(tmp_path):
    source, snippets = _source()
    global_operation = 'def operate():\n    return "module definition with the same bare name"\n'
    source = global_operation + source + '''
class Other:
    @tool
    def operate(self):
        return "other owner is not the helper-selected tool class"
'''
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "operate"))
    prompt, _, _ = await _critique(folder, {"Desk": _environment(source)}, budget=1000)
    # failure_sites identifies names, not authenticated owners; keep its inherited ambiguity bounded.
    assert prompt["environments"]["Desk"].get("bindings") == {
        "operate": global_operation, "Desk.operate": snippets["Desk.operate"]}


async def test_second_environment_retains_its_exact_binding_after_share_is_exhausted(tmp_path):
    source, snippets = _source()
    peer, peer_snippets = _source(owner="Peer", marker="peer")
    folder = tmp_path / "batch"
    _blocks(folder, _trace("Desk", "operate") + "\n" + _trace("Peer", "_private"))
    prompt, _, _ = await _critique(folder, {"Desk": _environment(source), "Peer": _environment(peer)}, budget=1200)
    assert prompt["environments"]["Desk"].get("bindings") == {"Desk.operate": snippets["Desk.operate"]}
    assert prompt["environments"]["Peer"].get("bindings") == {"Peer._private": peer_snippets["Peer._private"]}
    assert len(snippets["Desk.operate"]) > 1200
    assert prompt["environments"]["Peer"]["code"] == ""
