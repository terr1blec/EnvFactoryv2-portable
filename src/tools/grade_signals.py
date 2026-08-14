"""Deciding whether a generated grade function is trustworthy enough to reward with.

Consistency and separation only measure how a grade function's verdicts CORRELATE with the judge's.
A check can clear both while still being wrong — hard-coding an id that only one run produces,
matching the assistant's phrasing, or asserting something true of the seeded environment regardless
of what the agent did. Those are the failures this module names.

Everything code can measure is computed here and handed to an independent audit agent as evidence:

- Comparing one subgoal's result ACROSS attempts. A single attempt cannot reveal that a check never
  passes, that the judge accepted attempts it fails, or that two checks score one outcome twice.
  Exact and free, so it is computed here rather than asked of a model (`inspect_outcomes`).
- Checking a cited span against the query. The rubric skeleton makes the task designer quote the
  words that ask for each subgoal; verifying the quote exists is what makes that rule binding
  (`unquoted_subgoals`).
- Grading the untouched initial state as a negative control (`noop_suspicion`).

These `Suspicion` records are observations, not verdicts: each states a measured fact and the audit
agent decides whether it reveals a defect or has an innocent explanation. The auditor's defect list
(`parse_audit_review`) is the final word — an empty list accepts the function — and only when the
audit itself is unreadable do the raw observations gate directly.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import json
import re


#: Defect kinds the audit agent may report: impact-based categories, code-reading findings,
#: confirmed computed observations, and metric anomalies.
AUDIT_KINDS = frozenset({
    # Impact-based (primary)
    "false_pass",
    "false_fail",
    "check_broken",
    "off_target",
    # Code-reading findings
    "literal_provenance",
    "path_dependence",
    "free_text_matching",
    "semantic_incompleteness",
    # Computed observations
    "raises",
    "never_passes",
    "judge_overrode",
    "same_vector",
    "unquoted",
    "init_noop",
    "metrics_gap",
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
    """Observations visible only by comparing a subgoal's result across every attempt.

    Each states what was measured — a check that raised, one no attempt satisfied, one the judge's
    accepted attempts fail, two checks with identical vectors — without concluding what it means;
    the audit agent judges that. Checks that never vary are excluded from the twin comparison,
    because agreeing on a constant carries no evidence that they measure the same thing, and
    constancy is judged over the attempts actually scored, so a crash is reported as its own
    observation rather than masquerading as a third outcome.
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
                sid, "never_passes", "no scored attempt satisfied this check"))

        overridden = [i for i in correct if vector[i] is False]
        if overridden:
            suspicions.append(Suspicion(
                sid, "judge_overrode",
                f"the judge accepted attempts {overridden} that this check fails"))

        twins = frozenset([sid, *(o for o in vectors if o != sid and vectors[o] == vector)])
        if len(twins) > 1 and len(set(scored)) > 1 and twins not in seen_twins:
            seen_twins.add(twins)
            suspicions.append(Suspicion(
                ", ".join(sorted(twins)), "same_vector",
                f"these {len(twins)} checks returned the identical result on every attempt while"
                f" both varying across attempts"))

    return suspicions


def parse_audit_review(review_json: dict) -> Optional[List[dict]]:
    """Read the audit agent's output into its defect list, or ``None`` when unreadable.

    The ``<audit>`` payload may arrive as parsed JSON, a JSON string, or duplicated tags (take the
    last). A readable audit returns a list — empty means the auditor accepts the function — with
    each defect keeping ``id``, ``defect``, ``line``, ``why``, and ``fix``. Entries without an id
    and a known kind are dropped. ``None`` tells the caller no verdict exists, so the computed
    observations must gate directly.
    """
    payload = review_json.get("audit")
    if isinstance(payload, list):
        payload = payload[-1]
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = None
    if not isinstance(payload, dict) or not isinstance(payload.get("defects"), list):
        return None

    return [
        {k: str(f.get(k, "")).strip() for k in ("id", "defect", "line", "why", "fix")}
        for f in payload["defects"]
        if isinstance(f, dict) and f.get("id") and f.get("defect") in AUDIT_KINDS
    ]


def drop_ungrounded_defects(
    defects: Sequence[dict],
    vectors: Dict[str, List[Optional[bool]]],
    judge_decisions: Sequence[bool],
) -> List[dict]:
    """Drop defects that lack empirical support from the outcome table.

    - false_fail / path_dependence: if ALL judge-correct attempts pass the named check, the claim
      of false rejection has no evidence in the data.
    - false_pass: if ALL judge-incorrect attempts fail the named check, the claim of false
      acceptance has no evidence.
    """
    correct_set = set(i for i, d in enumerate(judge_decisions) if d)
    incorrect_set = set(i for i, d in enumerate(judge_decisions) if not d)
    kept = []

    for defect in defects:
        kind = defect.get("defect")
        sid = defect.get("id", "").split(",")[0].strip()

        if kind in ("false_fail", "path_dependence") and correct_set:
            vec = vectors.get(sid)
            if vec and all(vec[i] is True for i in correct_set if i < len(vec)):
                continue

        elif kind == "false_pass" and incorrect_set:
            vec = vectors.get(sid)
            if vec and all(vec[i] is False for i in incorrect_set if i < len(vec)):
                continue

        kept.append(defect)

    return kept


def render_defects(defects: Sequence[dict]) -> str:
    """Render the auditor's defects as rewrite feedback, or "" when the list is empty."""
    lines = []
    for d in defects:
        line = f"- {d['id']} | {d['defect']} | {d['why']}"
        if d.get("line"):
            line += f" (offending line: {d['line']})"
        if d.get("fix"):
            line += f"\n  Fix: {d['fix']}"
        lines.append(line)
    return "\n".join(lines)


def render_outcome_table(
    vectors: Dict[str, List[Optional[bool]]],
    judge_decisions: Sequence[bool],
    rewards: Optional[Sequence[float]] = None,
    heldout: Optional[set] = None,
    noop_index: Optional[int] = None,
) -> str:
    """Render every subgoal's per-attempt vector as a markdown table, suspicions annotated.

    Unlike `render_for_rewrite`, this shows the sound checks too, so a reader can see what a clean
    vector looks like beside a suspect one. Held-out attempts are starred so a disagreement there
    can be weighed as a generalization gap rather than a calibration one. If noop_index is set,
    that column is labelled 'noop' instead of 'aN'.
    """
    raised = {}
    for s in inspect_outcomes(vectors, judge_decisions):
        for sid in s.subgoal_id.split(", "):
            raised.setdefault(sid, []).append(f"{s.kind}: {s.detail}")

    heldout = heldout or set()

    def col_label(i):
        if i == noop_index:
            return "noop"
        # Offset real attempt indices when noop is prepended
        real_i = i - 1 if noop_index == 0 else i
        label = f"a{real_i}"
        if i in heldout:
            label += "*"
        return label

    header = "| subgoal | " + " | ".join(col_label(i) for i in range(len(judge_decisions))) + " | reading |"
    lines = [header, "|" + "---|" * (len(judge_decisions) + 2),
             "| judge | " + " | ".join("T" if d else "F" for d in judge_decisions) + " | reference verdict |"]
    if rewards is not None:
        lines.append("| reward | " + " | ".join(f"{r:.2f}" for r in rewards) + " | total reward per attempt |")
    for sid, vector in vectors.items():
        cells = " | ".join("T" if v else ("F" if v is False else "?") for v in vector)
        lines.append(f"| {sid} | {cells} | {' | '.join(raised.get(sid, ['ok']))} |")
    if heldout:
        lines.append("\n`*` = held-out attempt, not shown to the author while writing the function.")
    return "\n".join(lines)


def noop_suspicion(report) -> Optional[Suspicion]:
    """Observation when grading the untouched initial state already earns credit.

    The report comes from evaluating the grade function against the seed state with no tool calls.
    """
    if not (report.success or report.reward > 0):
        return None
    return Suspicion(
        "<init_noop>", "init_noop",
        f"the untouched initial state, with no tool call made, scores reward {report.reward:.2f}"
        f"{' with full success' if report.success else ''}")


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
                f"its cited span {missing[0].strip()!r} does not appear anywhere in the query"))

    return suspicions


def render_for_rewrite(suspicions: Sequence[Suspicion]) -> str:
    """Render suspicions as rewrite feedback, or "" when there is nothing to say.

    Empty output lets the caller omit the section entirely rather than tell a model "no problems
    found", which invites it to invent some.
    """
    return "\n".join(f"- {s}" for s in suspicions)
