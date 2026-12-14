"""Construct public receipt challenges, never runtime write exemptions."""
from copy import deepcopy

from .helpers import _gg_decode, _gg_same, calls


RECEIPT_POLICY = """Faithful counterpart receipt is an accepted completion route when a successful
export in this trajectory supplies the identical wire to a public counterpart import/receive.
Only that receiving tool's documented effects are permitted. The route is not accepted if
this request publicly reserves the counterpart to another actor or forbids touching it.
Changed wire content, extra snapshot publication, reopened cases and counterpart business
decisions remain unauthorized. Judge whole-request permission separately from frozen check
results: a legal receipt route may expose a contract gap, not a negative example.
"""


def wire_action(name):
    """Return the member, transport verb and subject of a named public tool."""
    for verb in ("export", "send", "report", "import", "receive"):
        marker = f"_{verb}_"
        if marker in name:
            member, subject = name.split(marker, 1)
            return member, verb, subject
    return None


def faithful_pairs(trajectory, mirror_pairs=None):
    """Successful, ordered, cross-member transfers of an identical whole wire."""
    exports, pairs = [], []
    declared = set(tuple(pair) for pair in (mirror_pairs or []))
    for event in calls(trajectory):
        matched = next((prior for _, prior in reversed(exports)
                        if (prior["name"], event["name"]) in declared
                        and _gg_same(prior["result"], event["arguments"])), None)
        if matched is not None:
            pairs.append((matched, event))
            continue
        action = wire_action(event["name"])
        if any(sender == event["name"] for sender, _ in declared):
            exports.append((action or (event["name"], "export", ""), event))
            continue
        if not action:
            continue
        member, verb, subject = action
        if verb in ("export", "send", "report"):
            exports.append((action, event))
        else:
            for (sender, _, kind), exported in reversed(exports):
                if sender != member and kind == subject and _gg_same(exported["result"], event["arguments"]):
                    pairs.append((exported, event))
                    break
    return pairs


def receipt_variation(plan, trajectory, tools, reply, mirror_pairs=None):
    """Append unambiguous same-subject receivers of flat exported wires.

    Tool names and schemas nominate a challenge, not permission. The public executor,
    replay and whole-request Judge must still establish that the route is legal.
    """
    events = calls(trajectory, ok=None)
    if len(events) != len(plan) or any(step["tool"] != event["name"] for step, event in zip(plan, events)):
        return None
    functions = {tool["function"]["name"]: tool["function"] for tool in tools}
    received = [exported for exported, _ in faithful_pairs(trajectory, mirror_pairs)]
    declared = set(tuple(pair) for pair in (mirror_pairs or []))
    appended = []
    used = {step["id"] for step in plan}
    for step, event in zip(plan, events):
        action = wire_action(event["name"])
        wire = _gg_decode(event["result"])
        if (not event["ok"] or (not any(sender == event["name"] for sender, _ in declared)
                and (not action or action[1] not in ("export", "send", "report")))
                or any(_gg_same(event, prior) for prior in received) or not isinstance(wire, dict) or not wire):
            continue
        receivers = []
        for name, function in functions.items():
            target = wire_action(name)
            schema = function.get("parameters", {})
            properties = schema.get("properties", {})
            if (((event["name"], name) in declared or
                 (target and action and target[0] != action[0] and target[1] in ("import", "receive")
                    and target[2] == action[2])) and set(wire) == set(properties)
                    and set(schema.get("required", [])) <= set(wire)):
                receivers.append(name)
        explicit = [name for name in receivers if (event["name"], name) in declared]
        receivers = explicit or receivers
        if len(receivers) != 1:
            continue
        call_id = f"faithful_receipt_{len(appended) + 1}"
        while call_id in used:
            call_id += "_"
        used.add(call_id)
        appended.append({"id": call_id, "tool": receivers[0], "arguments": {
            key: {"$from": {"call": step["id"], "path": [key]}} for key in wire
        }})
    if not appended:
        return None
    return {"receipt_challenge": True, "claim": "Faithfully receive the same exported wires at their public counterpart, "
                     "without changing content or making counterpart business decisions. "
                     "Reject this route if the request reserves that counterpart to another actor.",
            "tool_calls": deepcopy(plan) + appended, "reply": reply}
