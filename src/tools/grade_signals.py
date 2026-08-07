"""Deciding whether a generated grade function is trustworthy enough to reward with.

The consistency and separation gates only measure how a grade function's verdicts CORRELATE with
the judge's. A check can clear both while still being wrong — hard-coding an id that only one run
produces, matching the assistant's phrasing, or asserting something true of the seeded environment
regardless of what the agent did. Those are the failures this module names.

Each suspicion comes from whichever mechanism can actually see it:

- Comparing one subgoal's result ACROSS attempts. A single attempt cannot reveal that a check never
  passes, that the judge accepted attempts it fails, or that two checks score one outcome twice.
  Exact and free, so it is computed here rather than asked of a model (`inspect_outcomes`).
- Checking a cited span against the query. The rubric skeleton makes the task designer quote the
  words that ask for each subgoal; verifying the quote exists is what makes that rule binding
  (`unquoted_subgoals`).
- Reading the check's own source. Whether a literal traces to the query, whether the check depends
  on one solution's path, whether it matches free text — visible only by reading the code, so the
  grade agent audits its own output and reports back (`parse_audit_report`).

All three produce `Suspicion` records, so the caller treats them alike: any suspicion means the
function is not yet trustworthy, and `render_for_rewrite` says why.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import json
import re


#: Suspicions a model reports about its own code. Anything outside this set is dropped, so a
#: mislabelled finding cannot invent a new failure mode the rewrite prompt has no guidance for.
AUDIT_KINDS = frozenset({
    "literal_provenance",
    "path_dependence",
    "free_text_matching",
    "semantic_incompleteness",
})


@dataclass(frozen=True)
class Suspicion:
    """One reason to distrust one subgoal's check."""

    subgoal_id: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.subgoal_id} | {self.kind} | {self.detail}"


def subgoal_vectors(reports: Sequence[dict], ids: Sequence[str]) -> Dict[str, List[Optional[bool]]]:
    """Map each declared subgoal id to its pass/fail value on each attempt.

    ``None`` means the report carried no verdict for that id, because the grade function raised on
    that attempt or returned an incomplete report.
    """
    def value(report: dict, subgoal_id: str) -> Optional[bool]:
        for item in report.get("subgoals", []):
            if item.get("id") == subgoal_id:
                return item.get("passed")
        return None

    return {sid: [value(r, sid) for r in reports] for sid in ids}


def inspect_outcomes(
    vectors: Dict[str, List[Optional[bool]]], judge_decisions: Sequence[bool]
) -> List[Suspicion]:
    """Suspicions visible only by comparing a subgoal's result across every attempt.

    A check that no attempt satisfies is reading the wrong place or demanding the unattainable. One
    the judge overrode is not the requirement it claims to be. Two checks that vary together, and
    never apart, may be scoring a single outcome twice — checks that never vary at all are excluded,
    because agreeing on a constant carries no evidence that they measure the same thing. Constancy
    is judged over the attempts actually scored, so a crash is reported as its own suspicion rather
    than masquerading as a third outcome.
    """
    correct = [i for i, decided_correct in enumerate(judge_decisions) if decided_correct]
    suspicions: List[Suspicion] = []
    seen_twins: set = set()

    for sid, vector in vectors.items():
        errored = [i for i, v in enumerate(vector) if v is None]
        scored = [v for v in vector if v is not None]

        if errored:
            suspicions.append(Suspicion(
                sid, "raises",
                f"the check raised on attempts {errored}, so those attempts scored nothing"))

        if scored and not any(scored):
            suspicions.append(Suspicion(
                sid, "never_passes",
                "no attempt ever satisfied it, so it reads the wrong place or demands something"
                " unattainable"))

        overridden = [i for i in correct if vector[i] is False]
        if overridden:
            suspicions.append(Suspicion(
                sid, "judge_overrode",
                f"the judge accepted attempts {overridden} that this check fails — either the check"
                f" demands more than the query asked, or the judge was wrong on those attempts"))

        twins = frozenset([sid, *(o for o in vectors if o != sid and vectors[o] == vector)])
        if len(twins) > 1 and len(set(scored)) > 1 and twins not in seen_twins:
            seen_twins.add(twins)
            suspicions.append(Suspicion(
                ", ".join(sorted(twins)), "same_vector",
                f"these {len(twins)} checks agreed on every attempt AND disagreed with each other on"
                f" none, so they may read one outcome drawing {len(twins)} shares of the reward"))

    return suspicions


def parse_audit_report(payload) -> List[Suspicion]:
    """Read the grade agent's audit of its own code into suspicions.

    The payload is whatever came back inside the ``<audit>`` tag: already-parsed JSON, a JSON
    string, or something unusable. Entries without a known kind and a subgoal id are dropped — an
    audit that cannot be read simply raises nothing, and the outcome inspection above still runs.
    """
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []

    findings = payload.get("defects")
    if not isinstance(findings, list):
        return []

    return [
        Suspicion(f["id"], f["defect"], " ".join(str(f.get(k, "")) for k in ("why", "line")).strip())
        for f in findings
        if isinstance(f, dict) and f.get("id") and f.get("defect") in AUDIT_KINDS
    ]


def render_outcome_table(
    vectors: Dict[str, List[Optional[bool]]], judge_decisions: Sequence[bool]
) -> str:
    """Render every subgoal's per-attempt vector as a markdown table, suspicions annotated.

    Unlike `render_for_rewrite`, this shows the sound checks too, so a reader can see what a clean
    vector looks like beside a suspect one.
    """
    raised = {}
    for s in inspect_outcomes(vectors, judge_decisions):
        for sid in s.subgoal_id.split(", "):
            raised.setdefault(sid, []).append(f"{s.kind}: {s.detail}")

    header = "| subgoal | " + " | ".join(f"a{i}" for i in range(len(judge_decisions))) + " | reading |"
    lines = [header, "|" + "---|" * (len(judge_decisions) + 2),
             "| judge | " + " | ".join("T" if d else "F" for d in judge_decisions) + " | reference verdict |"]
    for sid, vector in vectors.items():
        cells = " | ".join("T" if v else ("F" if v is False else "?") for v in vector)
        lines.append(f"| {sid} | {cells} | {' | '.join(raised.get(sid, ['ok']))} |")
    return "\n".join(lines)


def unquoted_subgoals(rubric_draft: str, query: str) -> List[Suspicion]:
    """Subgoals whose `quote` is not actually a span of the query.

    The rubric skeleton requires every subgoal to carry the span of the query that asks for it, so
    that a requirement can be told apart from the designer's inference. A quote that appears nowhere
    in the query means the requirement has no source — the outcome was invented in the goals or the
    reference answer, and no rewrite of the check can make the user have asked for it.

    Checking this in code is what makes the rule binding: asking a model to cite its source does not
    stop it from citing one that does not exist. Matching therefore ignores the differences that
    carry no meaning — surrounding quotation marks, whitespace, case, the curly/straight forms of
    quotes and apostrophes, and elisions, since a citation spanning two clauses is normally
    abbreviated with "..." rather than copied whole. Every segment must still occur in the query.
    """
    def normalize(text: str) -> str:
        for fancy, plain in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"),
                             ("—", "-"), ("–", "-")):
            text = text.replace(fancy, plain)
        return " ".join(text.split()).lower()

    haystack = normalize(query)
    suspicions = []

    for line in rubric_draft.splitlines():
        fields = [f.strip() for f in line.split("|")]
        if len(fields) < 5:
            continue
        subgoal_id, quote = fields[0].lstrip("- "), fields[3].strip("\"'“”")
        if not subgoal_id or quote.upper() == "NONE":
            continue
        segments = [s for s in re.split(r"\.\.\.|…", quote) if s.strip()]
        missing = [s for s in segments if normalize(s) not in haystack]
        if missing:
            suspicions.append(Suspicion(
                subgoal_id, "unquoted",
                f"its cited span {missing[0].strip()!r} does not appear in the query, so nothing"
                f" shows the user asked for this outcome"))

    return suspicions


def render_for_rewrite(suspicions: Sequence[Suspicion]) -> str:
    """Render suspicions as rewrite feedback, or "" when there is nothing to say.

    Empty output lets the caller omit the section entirely rather than tell a model "no problems
    found", which invites it to invent some.
    """
    return "\n".join(f"- {s}" for s in suspicions)
