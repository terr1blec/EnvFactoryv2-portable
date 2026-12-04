"""Concrete witnesses used only to route redesigns within the same opening world."""
import re
from collections import Counter
from dataclasses import asdict, dataclass

from src.gen.env_gen.checks import is_read_tool
from src.gen.task_contract import TaskSpec


_RECORD = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-(?:\d+-)*\d+(?:#v?\d+)?\b", re.I)
_FILLER = frozenset("a an the please must should is are be to of for on in with by that record records".split())
_GOAL_FRAMING = _FILLER | {"use", "using", "run", "apply", "perform", "via"}
_GOAL_EQUIVALENTS = {"authorization": "authorize", "authorizing": "authorize", "approval": "approve",
                     "withdrawal": "withdraw", "cancellation": "cancel", "verification": "verify"}


def _mentioned(name: str, text: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I))


def _anchors(text, state, tools):
    entities = {m.group().upper() for m in _RECORD.finditer(text)}
    collections = [(env, name) for env, world in state.items() if isinstance(world, dict)
                   for name, value in world.items() if isinstance(value, (dict, list))]
    counts = Counter(name for _, name in collections)
    for env, name in collections:
        qualified = f"{env}.{name}"
        if _mentioned(qualified, text) or (counts[name] == 1 and _mentioned(name, text)):
            entities.add(qualified)
    return tuple(sorted(entities)), tuple(sorted(name for name in set(tools) if _mentioned(name, text)))


def _target_text(spec):
    return "\n".join([spec.goal, *(c.intent for c in spec.checks)])


@dataclass(frozen=True)
class WorldObstruction:
    category: str
    entities_or_collections: tuple[str, ...]
    tools_or_ops: tuple[str, ...]
    target_entities: tuple[str, ...]
    target_tools: tuple[str, ...]
    refusal_codes: tuple[str, ...]
    goal_tokens: tuple[str, ...]
    check_intents: tuple[str, ...]
    evidence: str
    count: int = 1

    @property
    def invariant_key(self):
        # A repeated machine refusal on the same target can cite different
        # diagnostic/example records without becoming a new obstruction.
        if self.refusal_codes and self.target_entities:
            return self.category, self.target_entities, self.tools_or_ops, self.target_tools, self.refusal_codes
        return self.category, self.entities_or_collections, self.tools_or_ops, self.target_tools

    def matches(self, spec, state, tools):
        entities, ops = _anchors(_target_text(spec), state, tools)
        return (self.count >= 2 and bool(entities or ops)
                and entities == self.target_entities and ops == self.target_tools
                and _goal_tokens(spec) == self.goal_tokens and self.check_intents == _intents(spec))

    def prompt_entry(self):
        return {**asdict(self), "evidence": self.evidence[:2048]}


def _intents(spec):
    # Prefer a missed dedup to closing a changed predicate, operation or negation.
    # Ignore grammatical filler, but retain word order, quantities and operators.
    return tuple(sorted(c.evidence_kind + ":" + " ".join(
        t for t in re.findall(r"\w+|[^\w\s.,;:]", c.intent.casefold()) if t not in _FILLER
    ) for c in spec.checks))


def _goal_tokens(spec):
    words = {_GOAL_EQUIVALENTS.get(word, word) for word in re.findall(r"\w+", spec.goal.casefold())
             if word not in _GOAL_FRAMING}
    # Reversing source/destination is not a paraphrase, even with identical words.
    return (*sorted(words), *(m.group().upper() for m in _RECORD.finditer(spec.goal)))


def extract_obstruction(spec: TaskSpec, rejection, calls, state, tools):
    # The alternative after this marker is reachable, not part of the contradiction.
    evidence = rejection["evidence"]
    blocked = re.split("supported instead:", evidence, maxsplit=1, flags=re.I)[0]
    observed = {call["tool"] for call in calls if call.get("tool")}
    for name in observed.copy():
        short = name.partition("_")[2] or name
        if is_read_tool(short) and not short.startswith("preview") and not any(
            _mentioned(name, sentence) and re.search(r"fail|unavailable|denied|error|reject|cannot", sentence, re.I)
            for sentence in re.split(r"[.;\n]", blocked)
        ):
            observed.remove(name)
    entities, ops = _anchors(blocked, state, observed)
    targets, target_ops = _anchors(_target_text(spec), state, tools)
    if not (entities or ops):
        return None
    codes = tuple(sorted(set(re.findall(r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", blocked))))
    return WorldObstruction(rejection["reason"], tuple(sorted(set(entities) | set(targets))),
                            ops, targets, target_ops, codes, _goal_tokens(spec), _intents(spec), evidence)
