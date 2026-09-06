"""Staff Well-Being Pilot Workspace.

A planning workspace for hospital/health-system staff well-being teams: import and
analyze staff well-being survey data (Qualtrics-style CSV export), consult NAM and
CDC/NIOSH workforce well-being reference materials, build an R&R-style pilot budget,
and assemble a one-page staff stress-reduction pilot proposal.

Deterministic by construction: no random values, no wall-clock time, and no set
fields. All mutable state lives in ``self.config`` (WorkspaceState).
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Lookup tables / shipped reference data
# ---------------------------------------------------------------------------

BUDGET_CATEGORY_ORDER: Dict[str, int] = {
    "personnel": 1,
    "fringe_benefits": 2,
    "equipment": 3,
    "travel": 4,
    "materials_supplies": 5,
    "consultant_services": 6,
    "contractual": 7,
    "other": 8,
    "indirect": 9,
}

PROPOSAL_SECTION_KEYS: List[str] = [
    "problem_statement",
    "intervention",
    "evidence_base",
    "evaluation",
    "budget_narrative",
    "sustainability",
]

CORE_SECTION_KEYS: List[str] = [
    "problem_statement",
    "intervention",
    "evidence_base",
    "evaluation",
]

METADATA_KEYS = {
    "startdate", "enddate", "status", "duration", "finished", "responseid",
    "distributionchannel", "ipaddress", "locationlatitude", "locationlongitude",
    "progress", "recordeddate", "userlanguage", "externaldatareference",
    "externalreference", "recipientlastname", "recipientfirstname", "recipientemail",
}

LIKERT4_STD: Dict[int, str] = {1: "Strongly disagree", 2: "Disagree", 3: "Agree", 4: "Strongly agree"}
LIKERT4_INV: Dict[int, str] = {1: "Strongly agree", 2: "Agree", 3: "Disagree", 4: "Strongly disagree"}
FREQ_STRESS: Dict[int, str] = {1: "Never", 2: "Rarely", 3: "Sometimes", 4: "Often"}
FREQ_PHQ: Dict[int, str] = {1: "Not at all", 2: "Several days", 3: "More than half the days", 4: "Nearly every day"}
HEALTH5: Dict[int, str] = {1: "Poor", 2: "Fair", 3: "Good", 4: "Very good", 5: "Excellent"}
DAYS5: Dict[int, str] = {0: "0 days", 1: "1-2 days", 2: "3-5 days", 3: "6-14 days", 4: "15+ days"}

WELLBQ_DOMAIN_CONSTRUCTS: Dict[str, List[str]] = {
    "work_evaluation_experience": [
        "job_satisfaction", "wage_satisfaction", "advancement_satisfaction",
        "supervisor_support", "coworker_support", "job_autonomy", "work_overload",
        "meaningful_work", "work_engagement", "work_negative_affect",
    ],
    "workplace_policies_culture": ["supportive_work_culture", "management_trust", "workplace_flexibility"],
    "workplace_physical_safety": ["safety_climate"],
    "health_status": ["overall_health", "days_poor_physical", "days_poor_mental", "poor_mental_health", "overall_stress"],
    "home_community_society": ["financial_insecurity"],
}

WELLBQ_CONSTRUCT_MAP: Dict[str, dict] = {
    "job_satisfaction": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["i am satisfied with my job overall."],
    },
    "wage_satisfaction": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["i am satisfied with my pay."],
    },
    "advancement_satisfaction": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["i am satisfied with my opportunities for advancement."],
    },
    "work_overload": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": True,
        "scale": "likert4", "recode": LIKERT4_INV, "stems": ["i have enough time to get everything done in my job."],
    },
    "supervisor_support": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["my supervisor listens to me."],
    },
    "coworker_support": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["my coworkers support me."],
    },
    "job_autonomy": {
        "domain": "work_evaluation_experience", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["i have control over how i do my work."],
    },
    "meaningful_work": {
        "domain": "work_evaluation_experience", "scoring_rule": "scale_mean", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": ["my work is meaningful to me.", "the work i do makes a difference."],
    },
    "work_engagement": {
        "domain": "work_evaluation_experience", "scoring_rule": "scale_mean", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": ["i am enthusiastic about my work.", "i am proud of the work i do.", "time passes quickly when i am working."],
    },
    "work_negative_affect": {
        "domain": "work_evaluation_experience", "scoring_rule": "scale_mean", "reverse": True,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": [
            "i feel burned out from my work.", "i feel emotionally drained from my work.",
            "i feel frustrated by my job.", "i feel worn out at the end of the workday.",
        ],
    },
    "supportive_work_culture": {
        "domain": "workplace_policies_culture", "scoring_rule": "scale_mean", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": [
            "my organization values employee well-being.", "my manager supports a culture of well-being.",
            "i feel comfortable discussing stress at work.", "my organization provides resources for stress management.",
            "leadership is committed to reducing burnout.",
        ],
    },
    "management_trust": {
        "domain": "workplace_policies_culture", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD, "stems": ["i trust management at my organization."],
    },
    "workplace_flexibility": {
        "domain": "workplace_policies_culture", "scoring_rule": "scale_mean", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": ["my work schedule is flexible enough to meet my family needs.", "i am able to take time off when i need to."],
    },
    "safety_climate": {
        "domain": "workplace_physical_safety", "scoring_rule": "scale_mean", "reverse": False,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": [
            "my workplace takes steps to prevent injuries.", "i feel safe from physical hazards at work.",
            "my organization provides adequate safety training.", "i am encouraged to report safety concerns.",
            "my workplace is free from violence and harassment.", "safety is a priority in my work environment.",
        ],
    },
    "overall_health": {
        "domain": "health_status", "scoring_rule": "single_value", "reverse": False,
        "scale": "likert5", "recode": HEALTH5, "stems": ["overall, how would you rate your health?"],
    },
    "days_poor_physical": {
        "domain": "health_status", "scoring_rule": "days_band", "reverse": True,
        "scale": "days", "recode": DAYS5,
        "stems": ["during the past 30 days, for how many days did poor physical health keep you from doing your usual activities?"],
    },
    "days_poor_mental": {
        "domain": "health_status", "scoring_rule": "days_band", "reverse": True,
        "scale": "days", "recode": DAYS5,
        "stems": ["during the past 30 days, for how many days did poor mental health keep you from doing your usual activities?"],
    },
    "poor_mental_health": {
        "domain": "health_status", "scoring_rule": "scale_mean", "reverse": True,
        "scale": "likert4", "recode": FREQ_PHQ,
        "stems": [
            "over the last 2 weeks, how often have you been bothered by feeling down, depressed, or hopeless?",
            "over the last 2 weeks, how often have you been bothered by feeling nervous, anxious, or on edge?",
            "over the last 2 weeks, how often have you felt little interest or pleasure in doing things?",
            "over the last 2 weeks, how often have you felt tired or had little energy?",
        ],
    },
    "overall_stress": {
        "domain": "health_status", "scoring_rule": "scale_mean", "reverse": True,
        "scale": "likert4", "recode": FREQ_STRESS,
        "stems": [
            "how often have you felt stressed at work?", "how often have you felt stressed about your finances?",
            "how often have you felt stressed about your health?", "how often have you felt stressed about your relationships?",
        ],
    },
    "financial_insecurity": {
        "domain": "home_community_society", "scoring_rule": "scale_mean", "reverse": True,
        "scale": "likert4", "recode": LIKERT4_STD,
        "stems": ["i have difficulty paying my bills.", "i worry about my financial situation."],
    },
}

DEMOGRAPHIC_SPEC: Dict[str, dict] = {
    "department": {
        "scale": "categorical", "recode": {1: "Med-Surg", 2: "ICU", 3: "Emergency Dept", 4: "Behavioral Health"},
        "stems": ["which unit do you primarily work on?"],
    },
    "shift": {"scale": "categorical", "recode": {1: "Day", 2: "Night"}, "stems": ["which shift do you primarily work?"]},
    "role": {"scale": "categorical", "recode": {1: "RN", 2: "LPN", 3: "CNA", 4: "Unit Clerk"}, "stems": ["what is your role?"]},
    "years_tenure": {"scale": "numeric", "recode": {}, "stems": ["how many years have you worked at this organization?"]},
}

# ---------------------------------------------------------------------------
# Sample fixture (deterministic Qualtrics-style 120-row export)
# ---------------------------------------------------------------------------

DEPT_SIZES: Dict[str, int] = {"Med-Surg": 38, "ICU": 31, "Emergency Dept": 27, "Behavioral Health": 24}
DEPT_DAY: Dict[str, int] = {"Med-Surg": 20, "ICU": 16, "Emergency Dept": 14, "Behavioral Health": 12}
DEPT_CODE: Dict[str, int] = {"Med-Surg": 1, "ICU": 2, "Emergency Dept": 3, "Behavioral Health": 4}
DEPT_ROLES: Dict[str, Dict[int, int]] = {
    "Med-Surg": {1: 22, 2: 8, 3: 6, 4: 2},
    "ICU": {1: 24, 2: 4, 3: 2, 4: 1},
    "Emergency Dept": {1: 20, 2: 4, 3: 2, 4: 1},
    "Behavioral Health": {1: 18, 2: 3, 3: 2, 4: 1},
}

Q_TEXT: Dict[str, str] = {
    "Q1": "I am satisfied with my job overall.",
    "Q2": "My supervisor listens to me.",
    "Q3": "My coworkers support me.",
    "Q4": "I have enough time to get everything done in my job.",
    "Q5": "I have control over how I do my work.",
    "Q6": "My work is meaningful to me.",
    "Q7": "The work I do makes a difference.",
    "Q8": "I am enthusiastic about my work.",
    "Q9": "I feel burned out from my work.",
    "Q10": "I feel emotionally drained from my work.",
    "Q11": "I feel frustrated by my job.",
    "Q12": "I feel worn out at the end of the workday.",
    "Q13": "I am proud of the work I do.",
    "Q14": "Time passes quickly when I am working.",
    "Q15": "My organization values employee well-being.",
    "Q16": "My manager supports a culture of well-being.",
    "Q17": "I feel comfortable discussing stress at work.",
    "Q18": "My organization provides resources for stress management.",
    "Q19": "Leadership is committed to reducing burnout.",
    "Q20": "I trust management at my organization.",
    "Q21": "My work schedule is flexible enough to meet my family needs.",
    "Q22": "How often have you felt stressed at work?",
    "Q23": "How often have you felt stressed about your finances?",
    "Q24": "Over the last 2 weeks, how often have you been bothered by feeling down, depressed, or hopeless?",
    "Q25": "How often have you felt stressed about your health?",
    "Q26": "Over the last 2 weeks, how often have you been bothered by feeling nervous, anxious, or on edge?",
    "Q27": "Over the last 2 weeks, how often have you felt little interest or pleasure in doing things?",
    "Q28": "How often have you felt stressed about your relationships?",
    "Q29": "Over the last 2 weeks, how often have you felt tired or had little energy?",
    "Q30": "I am able to take time off when I need to.",
    "Q31": "My workplace takes steps to prevent injuries.",
    "Q32": "I feel safe from physical hazards at work.",
    "Q33": "My organization provides adequate safety training.",
    "Q34": "I am encouraged to report safety concerns.",
    "Q35": "My workplace is free from violence and harassment.",
    "Q36": "Safety is a priority in my work environment.",
    "Q37": "Overall, how would you rate your health?",
    "Q38": "During the past 30 days, for how many days did poor physical health keep you from doing your usual activities?",
    "Q39": "During the past 30 days, for how many days did poor mental health keep you from doing your usual activities?",
    "Q40": "I have difficulty paying my bills.",
    "Q41": "I worry about my financial situation.",
    "Q42": "Which unit do you primarily work on?",
    "Q43": "Which shift do you primarily work?",
    "Q44": "What is your role?",
    "Q45": "How many years have you worked at this organization?",
}

WORK_OVERLOAD_DEPT_COUNTS: Dict[str, Dict[int, int]] = {
    "Med-Surg": {1: 7, 2: 4, 3: 5, 4: 22},
    "ICU": {1: 5, 2: 9, 3: 4, 4: 13},
    "Emergency Dept": {1: 4, 2: 11, 3: 1, 4: 11},
    "Behavioral Health": {1: 4, 2: 11, 3: 0, 4: 9},
}

D2_COUNTS: Dict[int, int] = {1: 45, 2: 17, 3: 18, 4: 40}
OVERALL_STRESS_COUNTS: Dict[int, int] = {1: 30, 2: 29, 3: 26, 4: 35}
POOR_MENTAL_COUNTS: Dict[int, int] = {1: 28, 2: 36, 3: 12, 4: 44}
NEG_AFFECT_1_COUNTS: Dict[int, int] = {1: 12, 2: 22, 3: 43, 4: 43}
NEG_AFFECT_OTHER_COUNTS: Dict[int, int] = {1: 34, 2: 41, 3: 16, 4: 29}

FINANCIAL_DEPT_COUNTS: Dict[str, Dict[int, int]] = {
    "Med-Surg": {2: 27, 3: 11},
    "ICU": {2: 22, 3: 9},
    "Emergency Dept": {2: 20, 3: 7},
    "Behavioral Health": {2: 17, 3: 7},
}

VALUE_PLANS: Dict[str, dict] = {
    "Q1": {"kind": "split_1_4", "c1": 54, "c4": 66, "night_bias": True, "bad_direction": "low"},
    "Q2": {"kind": "mean", "m": 2.70, "night_bias": True, "bad_direction": "low"},
    "Q3": {"kind": "mean", "m": 2.60, "night_bias": True, "bad_direction": "low"},
    "Q4": {"kind": "custom_dept", "dept_counts": WORK_OVERLOAD_DEPT_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q5": {"kind": "split_1_4", "c1": 54, "c4": 66, "night_bias": True, "bad_direction": "low"},
    "Q6": {"kind": "mean", "m": 2.95, "night_bias": True, "bad_direction": "low"},
    "Q7": {"kind": "mean", "m": 2.95, "night_bias": True, "bad_direction": "low"},
    "Q8": {"kind": "mean", "m": 2.66, "night_bias": True, "bad_direction": "low"},
    "Q9": {"kind": "counts", "counts": NEG_AFFECT_1_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q10": {"kind": "counts", "counts": NEG_AFFECT_OTHER_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q11": {"kind": "counts", "counts": NEG_AFFECT_OTHER_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q12": {"kind": "counts", "counts": NEG_AFFECT_OTHER_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q13": {"kind": "mean", "m": 2.66, "night_bias": True, "bad_direction": "low"},
    "Q14": {"kind": "mean", "m": 2.66, "night_bias": True, "bad_direction": "low"},
    "Q15": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q16": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q17": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q18": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q19": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q20": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q21": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q22": {"kind": "counts", "counts": OVERALL_STRESS_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q23": {"kind": "counts", "counts": OVERALL_STRESS_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q24": {"kind": "counts", "counts": POOR_MENTAL_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q25": {"kind": "counts", "counts": OVERALL_STRESS_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q26": {"kind": "counts", "counts": POOR_MENTAL_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q27": {"kind": "counts", "counts": POOR_MENTAL_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q28": {"kind": "counts", "counts": OVERALL_STRESS_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q29": {"kind": "counts", "counts": POOR_MENTAL_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q30": {"kind": "counts", "counts": D2_COUNTS, "night_bias": True, "bad_direction": "low"},
    "Q31": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q32": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q33": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q34": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q35": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q36": {"kind": "mean", "m": 2.89, "night_bias": True, "bad_direction": "low"},
    "Q37": {"kind": "split_1_5", "c1": 60, "c5": 60, "night_bias": True, "bad_direction": "low"},
    "Q38": {"kind": "mean", "m": 2.04, "lo": 0, "hi": 4, "night_bias": True, "bad_direction": "high"},
    "Q39": {"kind": "mean", "m": 2.04, "lo": 0, "hi": 4, "night_bias": True, "bad_direction": "high"},
    "Q40": {"kind": "custom_dept", "dept_counts": FINANCIAL_DEPT_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q41": {"kind": "custom_dept", "dept_counts": FINANCIAL_DEPT_COUNTS, "night_bias": True, "bad_direction": "high"},
    "Q42": {"kind": "dept"},
    "Q43": {"kind": "shift"},
    "Q44": {"kind": "role"},
    "Q45": {"kind": "tenure"},
}


def _distribute(n: int, total: int, lo: int = 1, hi: int = 4) -> List[int]:
    """Return a deterministic list of n integers in [lo, hi] summing to total."""
    vals = [lo] * n
    extra = total - lo * n
    if extra <= 0:
        return vals
    max_extra = (hi - lo) * n
    if extra > max_extra:
        extra = max_extra
    i = 0
    while extra > 0:
        idx = i % n
        if vals[idx] < hi:
            vals[idx] += 1
            extra -= 1
        i += 1
    return vals


def _split_counts(counts: Dict[int, int], n_d: int) -> Dict[int, int]:
    """Split an overall count table proportionally into a department of size n_d."""
    total = sum(counts.values())
    if total == 0 or n_d <= 0:
        return {}
    exact = {v: counts[v] * n_d / total for v in counts}
    result = {v: int(exact[v]) for v in counts}
    rem = n_d - sum(result.values())
    order = sorted(counts.keys(), key=lambda v: (exact[v] - result[v], v), reverse=True)
    for i in range(rem):
        result[order[i % len(order)]] += 1
    return result


def _expand_counts(counts: Dict[int, int]) -> List[int]:
    vals: List[int] = []
    for v in sorted(counts):
        vals.extend([v] * counts[v])
    return vals


def _gen_plan_values(plan: dict, dept: str, n: int) -> List[int]:
    kind = plan["kind"]
    if kind == "mean":
        lo = plan.get("lo", 1)
        hi = plan.get("hi", 4)
        return _distribute(n, round(n * plan["m"]), lo, hi)
    if kind == "counts":
        return _expand_counts(_split_counts(plan["counts"], n))
    if kind == "split_1_4":
        total = plan["c1"] + plan["c4"]
        c1 = round(plan["c1"] * n / total)
        return [1] * c1 + [4] * (n - c1)
    if kind == "split_1_5":
        total = plan["c1"] + plan["c5"]
        c1 = round(plan["c1"] * n / total)
        return [1] * c1 + [5] * (n - c1)
    if kind == "custom_dept":
        return _expand_counts(plan["dept_counts"][dept])
    return []


def _build_sample_rows() -> List[dict]:
    rows: List[dict] = []
    for dept in DEPT_SIZES:
        n = DEPT_SIZES[dept]
        day_n = DEPT_DAY[dept]
        roles = _expand_counts(DEPT_ROLES[dept])
        for i in range(n):
            rows.append({
                "dept": dept,
                "dept_code": DEPT_CODE[dept],
                "shift": 2 if i >= day_n else 1,
                "role": roles[i],
            })
    return rows


def _question_values(plan: dict, rows: List[dict]) -> List[int]:
    per_dept: Dict[str, List[int]] = {}
    for dept in DEPT_SIZES:
        vals = _gen_plan_values(plan, dept, DEPT_SIZES[dept])
        if plan.get("night_bias"):
            if plan.get("bad_direction") == "low":
                vals.sort(reverse=True)
            else:
                vals.sort()
        per_dept[dept] = vals
    idx = {dept: 0 for dept in DEPT_SIZES}
    out: List[int] = []
    for row in rows:
        dept = row["dept"]
        out.append(per_dept[dept][idx[dept]])
        idx[dept] += 1
    return out


def _build_sample_csv() -> str:
    """Build the bundled 120-row Qualtrics-style sample export (properly quoted)."""
    rows = _build_sample_rows()
    header = ["StartDate", "EndDate", "Status", "Duration", "Finished", "ResponseID", "DistributionChannel"]
    header += [f"Q{i}" for i in range(1, 46)]
    q2 = [""] * 7 + [Q_TEXT[f"Q{i}"] for i in range(1, 46)]
    q3 = [""] * 7 + [f"QID{i}" for i in range(1, 46)]

    value_lists: Dict[str, List[int]] = {}
    for i in range(1, 46):
        key = f"Q{i}"
        plan = VALUE_PLANS[key]
        if plan["kind"] in ("dept", "shift", "role", "tenure"):
            continue
        value_lists[key] = _question_values(plan, rows)

    start_base = datetime(2026, 2, 10, 9, 15, tzinfo=timezone.utc)
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(header)
    writer.writerow(q2)
    writer.writerow(q3)
    for ri, row in enumerate(rows):
        start = start_base + timedelta(minutes=ri)
        duration = 150 + (ri * 17) % 400
        end = start + timedelta(seconds=duration)
        cells = [
            start.strftime("%Y-%m-%d %H:%M:%S"),
            end.strftime("%Y-%m-%d %H:%M:%S"),
            "0",
            str(duration),
            "1",
            f"R_{100000 + ri}",
            "anonymous",
        ]
        for i in range(1, 46):
            key = f"Q{i}"
            plan = VALUE_PLANS[key]
            kind = plan["kind"]
            if kind == "dept":
                cells.append(str(row["dept_code"]))
            elif kind == "shift":
                cells.append(str(row["shift"]))
            elif kind == "role":
                cells.append(str(row["role"]))
            elif kind == "tenure":
                cells.append(str(1 + (ri * 7) % 20))
            else:
                val = value_lists[key][ri]
                if key in ("Q6", "Q7") and ri in (10, 11):
                    cells.append("")
                else:
                    cells.append(str(val))
        writer.writerow(cells)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Shipped reference library (15 documents)
# ---------------------------------------------------------------------------

REFERENCE_DATA: List[dict] = [
    {
        "doc_id": "NAM-NATIONAL-PLAN-2022",
        "title": "National Plan for Health Workforce Well-Being",
        "source_org": "NAM",
        "doc_type": "national_plan",
        "publication_year": 2022,
        "url": "https://nam.edu/publications/national-plan-for-health-workforce-well-being/",
        "priority_area": 1,
        "summary": "The National Academy of Medicine's consensus plan to reverse burnout among health workers across seven priority areas, from positive work environments to routine measurement of well-being.",
        "key_strategies": [
            "Create and sustain positive work and learning environments and culture",
            "Invest in measurement, assessment, strategies, and research",
            "Support mental health and reduce stigma",
            "Address compliance, regulatory, and policy barriers",
            "Institutionalize well-being as a long-term value",
        ],
        "full_text": "The NAM National Plan for Health Workforce Well-Being is a consensus study that lays out seven priority areas and supporting goals to address the well-being of the health workforce. Priority Area 1 focuses on creating and sustaining positive work and learning environments, including leadership recognition that burnout damages care quality. Priority Area 2 calls for routinely measuring burnout and well-being with validated instruments such as the NIOSH Worker Well-Being Questionnaire (WellBQ). The plan emphasizes that burnout is a systems issue requiring organizational change rather than individual resilience alone.",
    },
    {
        "doc_id": "NAM-VALID-INSTRUMENTS",
        "title": "Valid and Reliable Survey Instruments to Measure Burnout, Well-Being",
        "source_org": "NAM",
        "doc_type": "tool",
        "publication_year": 2019,
        "url": "https://nam.edu/valid-reliable-survey-instruments-measure-burnout-well-work-related-dimensions/",
        "priority_area": 2,
        "summary": "A curated list of validated instruments for measuring burnout and well-being in health care settings, including the Maslach Burnout Inventory and the NIOSH WellBQ.",
        "key_strategies": [
            "Select a validated instrument matched to the question being answered",
            "Administer the same instrument repeatedly to track trends",
            "Report unit- and system-level results with anonymity protections",
        ],
        "full_text": "This NAM resource catalogs survey instruments with evidence of validity and reliability for measuring burnout, engagement, and related dimensions of health worker well-being. It helps organizations choose instruments matched to their measurement goal and warns against using informal or unvalidated scales. The resource supports NAM Priority Area 2 by making routine, credible measurement feasible for health systems.",
    },
    {
        "doc_id": "NAM-COMPENDIUM",
        "title": "Resource Compendium for Health Care Worker Well-Being",
        "source_org": "NAM",
        "doc_type": "compendium",
        "publication_year": 2021,
        "url": "https://nam.edu/compendium-of-key-resources-for-improving-clinician-well-being/",
        "priority_area": 6,
        "summary": "A searchable compendium of key resources, tools, and publications for improving clinician and health care worker well-being.",
        "key_strategies": [
            "Use the compendium to locate vetted well-being resources",
            "Institutionalize well-being programming as a lasting organizational value",
        ],
        "full_text": "The Resource Compendium consolidates tools, case studies, and publications from across the field of health worker well-being. It is designed for leaders who want to move from isolated interventions to sustained, evidence-informed well-being programs. The compendium reinforces NAM Priority Area 6: institutionalizing well-being as a long-term value of the organization.",
    },
    {
        "doc_id": "NAM-PRAGMATIC-MEASUREMENT",
        "title": "A Pragmatic Approach for Organizations to Measure Health Care Professional Well-Being",
        "source_org": "NAM",
        "doc_type": "white_paper",
        "publication_year": 2021,
        "url": "https://nam.edu/white-papers/pragmatic-approach-for-organizations-to-measure-health-care-professional-well-being/",
        "priority_area": 2,
        "summary": "Action-oriented guidance for health care organizations on how to measure professional well-being pragmatically and use the results for improvement.",
        "key_strategies": [
            "Start measurement with a small set of validated core metrics",
            "Use results to drive improvement cycles, not individual performance reviews",
            "Protect anonymity when reporting small-group results",
        ],
        "full_text": "This white paper translates NAM's measurement priority into practical steps for health systems. It recommends a small core set of validated metrics, repeated over time, with results used for quality improvement. It emphasizes protecting respondent anonymity, especially when reporting results for small units, consistent with safe and credible measurement.",
    },
    {
        "doc_id": "NIOSH-WELLBQ-2021",
        "title": "NIOSH Worker Well-Being Questionnaire (WellBQ) Full Document & User Manual",
        "source_org": "CDC/NIOSH",
        "doc_type": "tool",
        "publication_year": 2021,
        "url": "https://www.cdc.gov/niosh/twh/php/wellbq/index.html",
        "priority_area": 2,
        "summary": "The NIOSH Worker Well-Being Questionnaire measures five domains of worker well-being and provides a validated tool for baseline and follow-up assessment.",
        "key_strategies": [
            "Administer the WellBQ to establish baseline well-being",
            "Re-administer at defined intervals to measure change",
            "Score domains so that higher scores indicate better well-being",
        ],
        "full_text": "The WellBQ is a validated, public-domain instrument covering five domains: work evaluation and experience, workplace policies and culture, workplace physical environment and safety climate, health status, and home/community/society. It is recommended by the NAM National Plan for measuring health worker well-being. The user manual provides scoring guidance including reverse-coding of negatively keyed items and banding of days-based items.",
    },
    {
        "doc_id": "NIOSH-FUNDAMENTALS-TWH",
        "title": "Fundamentals of Total Worker Health Approaches",
        "source_org": "CDC/NIOSH",
        "doc_type": "workbook",
        "publication_year": 2017,
        "url": "https://www.cdc.gov/niosh/docs/2017-112/",
        "priority_area": 1,
        "summary": "A workbook introducing the Total Worker Health approach, which integrates workplace safety and health protection with programs that advance worker well-being.",
        "key_strategies": [
            "Use a hierarchy of controls to prioritize organizational change",
            "Integrate safety and well-being rather than treating them separately",
            "Engage workers in designing solutions",
        ],
        "full_text": "Total Worker Health (TWH) is an approach that integrates worker safety, health, and well-being. The Fundamentals workbook explains the TWH hierarchy of controls, which prioritizes organizational-level changes such as staffing, scheduling, and workload design over individual-level programs. It guides employers to address root causes of stress and injury rather than only managing symptoms.",
    },
    {
        "doc_id": "NIOSH-IDEAS-NOW",
        "title": "Ideas You Can Implement Right Now",
        "source_org": "CDC/NIOSH",
        "doc_type": "guide",
        "publication_year": 2015,
        "url": "https://www.cdc.gov/niosh/twh/ideas.html",
        "priority_area": 1,
        "summary": "Low-cost actions to integrate safety, health, and well-being, including giving workers more flexibility and control over schedules.",
        "key_strategies": [
            "Give workers more flexibility and control over working conditions and schedules whenever possible",
            "Provide paid time for stress reduction resources and health education",
            "Prevent work intensification",
            "Encourage routine two-way communication between workers and supervisors",
        ],
        "full_text": "This NIOSH guide lists practical, low-cost actions employers can implement immediately. It emphasizes worker control over schedules, paid time for stress reduction, prevention of work intensification, and routine supervisor communication. The strategies are grounded in the Total Worker Health hierarchy, which favors organizational changes over individual coping.",
    },
    {
        "doc_id": "NIOSH-IMPACT-WELLBEING",
        "title": "Impact Wellbeing Guide: Taking Action to Improve Healthcare Worker Wellbeing",
        "source_org": "CDC/NIOSH",
        "doc_type": "guide",
        "publication_year": 2024,
        "url": "https://www.cdc.gov/niosh/healthcare/impactwellbeingguide/index.html",
        "priority_area": 3,
        "summary": "A step-by-step guide to help hospital leaders improve healthcare worker wellbeing through a 12-month advancement plan and concrete actions.",
        "key_strategies": [
            "Build a dedicated well-being team and visible leadership commitment",
            "Create a 12-month advancement plan",
            "Provide confidential mental health services and reduce stigma",
            "Engage staff in problem-solving about workload barriers",
        ],
        "full_text": "The Impact Wellbeing Guide translates NIOSH and NAM recommendations into a hospital-specific action plan. It guides leaders through assessing well-being, engaging staff, choosing interventions, and creating a 12-month advancement plan. The guide emphasizes leadership visibility, confidential mental health supports, and meaningful staff engagement.",
    },
    {
        "doc_id": "NIOSH-HIERARCHY-CONTROLS",
        "title": "Hierarchy of Controls applied to Total Worker Health",
        "source_org": "CDC/NIOSH",
        "doc_type": "guide",
        "publication_year": 2023,
        "url": "https://www.cdc.gov/niosh/twh/php/hierarchy/index.html",
        "priority_area": 1,
        "summary": "Applies the classic hierarchy of controls to workplace well-being, prioritizing elimination and substitution of stressors over individual-level controls.",
        "key_strategies": [
            "Eliminate or reduce stressors at their source before adding individual coping programs",
            "Design work, schedules, and workloads to support well-being",
            "Use individual-level programs only as complements to organizational change",
        ],
        "full_text": "This resource adapts the hierarchy of controls - elimination, substitution, engineering, administrative, and personal protective equipment - to the Total Worker Health framework. It advises that organizations should first reduce or eliminate sources of work-related stress, such as unsafe staffing or excessive workload, before relying on resilience training for individual workers.",
    },
    {
        "doc_id": "CDC-VITALSIGNS-HW-2023",
        "title": "Vital Signs: Health Workers Face a Mental Health Crisis",
        "source_org": "CDC",
        "doc_type": "fact_sheet",
        "publication_year": 2023,
        "url": "https://www.cdc.gov/vitalsigns/health-worker-mental-health/index.html",
        "priority_area": 3,
        "summary": "CDC Vital Signs report showing that 46% of U.S. health workers reported burnout in 2022, up from 32% in 2018, with harassment increasing the odds of burnout.",
        "key_strategies": [
            "Use surveillance data to make the case for well-being investment",
            "Address harassment and violence as contributors to burnout",
            "Support mental health services for health workers",
        ],
        "full_text": "This CDC Vital Signs report found that 46% of U.S. health workers reported feeling burned out often or very often in 2022, up from 32% in 2018. Health workers who experienced harassment had sharply higher odds of burnout. The report calls on health systems to act on workplace conditions, not just individual resilience, to reverse the crisis.",
    },
    {
        "doc_id": "HHS-SG-FRAMEWORK-2022",
        "title": "U.S. Surgeon General's Framework for Workplace Mental Health and Well-Being",
        "source_org": "HHS/OSG",
        "doc_type": "framework",
        "publication_year": 2022,
        "url": "https://www.hhs.gov/surgeongeneral/priorities/workplace-well-being/index.html",
        "priority_area": 1,
        "summary": "A framework built around five essentials: protection from harm, connection and community, work-life harmony, mattering at work, and opportunity for growth.",
        "key_strategies": [
            "Protect workers from harm, including harassment, discrimination, and unsafe workloads",
            "Foster connection and community among workers",
            "Design for work-life harmony with flexible and predictable scheduling",
            "Ensure workers matter and have voice",
            "Provide opportunity for growth and skill-building",
        ],
        "full_text": "The Surgeon General's Framework outlines five essentials for workplace mental health and well-being: protection from harm, connection and community, work-life harmony, mattering at work, and opportunity for growth. It emphasizes that worker well-being is an organizational responsibility and that workplace design, policies, and culture shape mental health outcomes.",
    },
    {
        "doc_id": "IHI-JOY-IN-WORK",
        "title": "Framework for Improving Joy in Work",
        "source_org": "IHI",
        "doc_type": "white_paper",
        "publication_year": 2017,
        "url": "http://www.ihi.org/resources/Pages/IHIWhitePapers/Framework-Improving-Joy-in-Work.aspx",
        "priority_area": 1,
        "summary": "IHI's framework identifies four steps - ask, remove, contribute, and test - for leaders to improve joy and engagement in health care work.",
        "key_strategies": [
            "Ask staff what matters to them",
            "Remove sources of frustration and waste from daily work",
            "Contribute to a culture of recognition and meaning",
            "Test improvements in real time with frontline input",
        ],
        "full_text": "The IHI Framework for Improving Joy in Work gives leaders a practical sequence: ask staff what matters, identify and remove the greatest sources of frustration, build recognition and meaning, and test improvements. It is grounded in the principle that improving joy in work is a leadership responsibility and a driver of quality and safety.",
    },
    {
        "doc_id": "AHA-WELLBEING-PLAYBOOK",
        "title": "Well-Being Playbook: A Guide for Hospital and Health System Leaders",
        "source_org": "AHA",
        "doc_type": "guide",
        "publication_year": 2019,
        "url": "https://www.aha.org/system/files/media/file/2019/05/plf-well-being-playbook.pdf",
        "priority_area": 6,
        "summary": "A playbook for hospital and health system leaders to assess, build, and sustain a culture of well-being across the organization.",
        "key_strategies": [
            "Assess current well-being culture and leadership commitment",
            "Align well-being with quality and safety goals",
            "Sustain momentum through governance and accountability",
        ],
        "full_text": "The AHA Well-Being Playbook helps hospital leaders assess their organization's well-being culture, select evidence-informed interventions, and build governance structures to sustain them. It emphasizes aligning well-being with existing quality and safety infrastructure and making well-being a durable organizational priority.",
    },
    {
        "doc_id": "AMA-CHIEF-WELLNESS-OFFICER",
        "title": "Establishing a Chief Wellness Officer Position",
        "source_org": "AMA",
        "doc_type": "guide",
        "publication_year": 2018,
        "url": "https://edhub.ama-assn.org/steps-forward/module/2767739",
        "priority_area": 6,
        "summary": "AMA Steps Forward guidance on establishing a Chief Wellness Officer role to champion well-being with dedicated resources and accountability.",
        "key_strategies": [
            "Create a dedicated executive role accountable for well-being",
            "Provide dedicated budget and leadership authority",
            "Integrate well-being metrics into governance reporting",
        ],
        "full_text": "This AMA Steps Forward module explains how to establish a Chief Wellness Officer position with the authority, budget, and accountability needed to improve clinician well-being. It argues that well-being programs fail without dedicated executive ownership and that leadership structure is itself an evidence-based intervention.",
    },
    {
        "doc_id": "HERO-CLEARINGHOUSE",
        "title": "HERO Worker Well-Being Clearinghouse",
        "source_org": "HERO",
        "doc_type": "tool",
        "publication_year": 2023,
        "url": "https://hero-health.org/hero-worker-well-being-clearinghouse/",
        "priority_area": 6,
        "summary": "A clearinghouse of evidence-based worker well-being resources and peer-reviewed tools from the Health Enhancement Research Organization.",
        "key_strategies": [
            "Browse vetted well-being tools and case examples",
            "Benchmark well-being practices across organizations",
        ],
        "full_text": "The HERO Worker Well-Being Clearinghouse curates evidence-based resources for employers seeking to improve worker well-being. It provides tools, case studies, and benchmarking opportunities that organizations can use to inform and sustain well-being strategies.",
    },
]

# ---------------------------------------------------------------------------
# Strategy map (need -> evidence-based strategies)
# ---------------------------------------------------------------------------

STRATEGY_MAP: Dict[str, List[dict]] = {
    "work_overload": [
        {
            "strategy": "Implement safe staffing ratios and voluntary overtime policies; prevent work intensification",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Organizational policies that address workload are prioritized over individual coping per the TWH hierarchy of controls (NIOSH Hierarchy of Controls).",
        },
        {
            "strategy": "Give workers more flexibility and control over schedules",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Worker control over schedules is a low-cost, high-impact TWH strategy.",
        },
        {
            "strategy": "Engage staff in problem-solving about workload barriers",
            "category": "administrative",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IMPACT-WELLBEING",
            "priority_area": 2,
            "description": "Impact Wellbeing Action 4: develop communication tools for staff engagement.",
        },
    ],
    "burnout": [
        {
            "strategy": "Build a dedicated well-being team and visible leadership commitment",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IMPACT-WELLBEING",
            "priority_area": 1,
            "description": "Impact Wellbeing Action 2 and NAM Priority Area 1 Goal 4: leadership recognizes burnout and fosters a culture of well-being.",
        },
        {
            "strategy": "Create a 12-month advancement plan with clear milestones",
            "category": "administrative",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IMPACT-WELLBEING",
            "priority_area": 2,
            "description": "Routine measurement and structured planning align with NAM Priority Area 2.",
        },
        {
            "strategy": "Establish a Chief Wellness Officer or well-being champion role",
            "category": "administrative",
            "source_org": "AMA",
            "source_doc": "AMA-CHIEF-WELLNESS-OFFICER",
            "priority_area": 6,
            "description": "Dedicated executive ownership with budget and authority sustains well-being programs.",
        },
    ],
    "schedule_inflexibility": [
        {
            "strategy": "Increase worker flexibility and control over schedules",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Self-scheduling and predictable scheduling are core Total Worker Health strategies.",
        },
        {
            "strategy": "Design for work-life harmony with flexible and predictable scheduling",
            "category": "organizational",
            "source_org": "HHS/OSG",
            "source_doc": "HHS-SG-FRAMEWORK-2022",
            "priority_area": 1,
            "description": "The Surgeon General's Framework lists Work-Life Harmony as an essential.",
        },
    ],
    "low_support": [
        {
            "strategy": "Supervisor training on supportive leadership and two-way communication",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Routine two-way communications between workers and supervisors is a low-cost TWH strategy.",
        },
        {
            "strategy": "Foster connection and community among workers",
            "category": "organizational",
            "source_org": "HHS/OSG",
            "source_doc": "HHS-SG-FRAMEWORK-2022",
            "priority_area": 1,
            "description": "Connection and community is one of the Surgeon General's five essentials.",
        },
    ],
    "mental_health_stigma": [
        {
            "strategy": "Provide confidential mental health services and promote EAP",
            "category": "individual",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IMPACT-WELLBEING",
            "priority_area": 3,
            "description": "Impact Wellbeing Action 3: make confidential supports visible and reduce stigma.",
        },
        {
            "strategy": "Remove intrusive credentialing and licensure questions about mental health",
            "category": "administrative",
            "source_org": "NAM",
            "source_doc": "NAM-NATIONAL-PLAN-2022",
            "priority_area": 3,
            "description": "NAM Priority Area 3: support mental health and reduce stigma.",
        },
    ],
    "financial_stress": [
        {
            "strategy": "Offer financial wellness benefits and equitable wages",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Financial strain is a home/community domain stressor addressed by organizational policy.",
        },
    ],
    "poor_sleep": [
        {
            "strategy": "Implement fatigue risk management and review shift scheduling and workload",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-WELLBQ-2021",
            "priority_area": 1,
            "description": "Scheduling and workload changes reduce fatigue-related health burden.",
        },
    ],
    "low_meaning": [
        {
            "strategy": "Invest in recognition programs and skill-building opportunities",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Meaningful recognition and growth support mattering at work (HHS/OSG).",
        },
        {
            "strategy": "Ensure workers matter and have voice",
            "category": "organizational",
            "source_org": "HHS/OSG",
            "source_doc": "HHS-SG-FRAMEWORK-2022",
            "priority_area": 1,
            "description": "Mattering at Work is one of the Surgeon General's five essentials.",
        },
    ],
    "harassment_violence": [
        {
            "strategy": "Enforce discrimination, harassment, and violence prevention policies",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Harassment sharply increases burnout odds (CDC Vital Signs 2023).",
        },
        {
            "strategy": "Protect workers from harm including harassment and violence",
            "category": "organizational",
            "source_org": "CDC",
            "source_doc": "CDC-VITALSIGNS-HW-2023",
            "priority_area": 3,
            "description": "Protection from Harm is the first essential of the Surgeon General's Framework.",
        },
    ],
    "work_life_conflict": [
        {
            "strategy": "Adopt work-life integration policies, flexible scheduling, and paid leave",
            "category": "organizational",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IDEAS-NOW",
            "priority_area": 1,
            "description": "Flexibility and paid time are core TWH strategies.",
        },
        {
            "strategy": "Design for work-life harmony",
            "category": "organizational",
            "source_org": "HHS/OSG",
            "source_doc": "HHS-SG-FRAMEWORK-2022",
            "priority_area": 1,
            "description": "Work-Life Harmony is an essential of the Surgeon General's Framework.",
        },
    ],
    "measurement_gap": [
        {
            "strategy": "Administer validated instruments (e.g., WellBQ) routinely and integrate into quality improvement",
            "category": "administrative",
            "source_org": "NAM",
            "source_doc": "NAM-NATIONAL-PLAN-2022",
            "priority_area": 2,
            "description": "NAM Priority Area 2: burnout and well-being are routinely measured.",
        },
        {
            "strategy": "Create a 12-month advancement plan with re-measurement",
            "category": "administrative",
            "source_org": "CDC/NIOSH",
            "source_doc": "NIOSH-IMPACT-WELLBEING",
            "priority_area": 2,
            "description": "Impact Wellbeing Action 5: use data to drive improvement.",
        },
    ],
    "administrative_burden": [
        {
            "strategy": "Reduce documentation burden and streamline regulations and prior authorization",
            "category": "administrative",
            "source_org": "NAM",
            "source_doc": "NAM-NATIONAL-PLAN-2022",
            "priority_area": 4,
            "description": "NAM Priority Area 4: address compliance, regulatory, and policy barriers for daily work.",
        },
        {
            "strategy": "Remove sources of frustration and waste from daily work",
            "category": "administrative",
            "source_org": "IHI",
            "source_doc": "IHI-JOY-IN-WORK",
            "priority_area": 1,
            "description": "IHI Joy in Work step: identify and remove the greatest sources of frustration.",
        },
    ],
}

# ---------------------------------------------------------------------------
# Pydantic database schema
# ---------------------------------------------------------------------------


class SurveyColumn(BaseModel):
    """Metadata for one column of a Survey, binding it to a WellBQ construct."""

    column_key: str = Field(..., description="Internal column ID from Qualtrics header row 1, e.g. Q1 or Finished.")
    question_text: Optional[str] = Field(default=None, description="Question or answer text from header row 2; null for metadata columns.")
    import_id: Optional[str] = Field(default=None, description="Qualtrics import ID from header row 3, where present.")
    data_type: Literal["metadata", "response", "scoring", "embedded"] = Field(default="response", description="Column class.")
    response_scale: Optional[Literal["likert4", "likert5", "numeric", "days", "categorical", "text"]] = Field(default=None, description="Answer scale.")
    recode_values: Dict[int, str] = Field(default_factory=dict, description="Numeric recode code-to-label map.")
    wellbq_domain: Optional[Literal["work_evaluation_experience", "workplace_policies_culture", "workplace_physical_safety", "health_status", "home_community_society"]] = Field(default=None, description="NIOSH WellBQ domain.")
    construct: Optional[str] = Field(default=None, description="WellBQ construct name.")
    scoring_rule: Optional[Literal["scale_mean", "index_sum", "single_value", "days_band", "reverse"]] = Field(default=None, description="WellBQ scoring rule.")
    reverse_scored: bool = Field(default=False, description="True when high raw value indicates poor well-being and must be flipped so higher = better.")


class Survey(BaseModel):
    """A single imported staff well-being survey dataset."""

    survey_id: str = Field(..., description="Unique survey identifier, e.g. SURV-2026-001.")
    name: str = Field(..., description="Display name for the imported survey.")
    source_filename: str = Field(default="", description="Original uploaded file name; sample_staff_wellbeing_2026.csv for the bundled fixture.")
    imported_at: str = Field(default="", description="ISO-8601 creation timestamp.")
    n_rows: int = Field(default=0, ge=0, description="Total response rows in the file.")
    n_completed: int = Field(default=0, ge=0, description="Rows with Finished == 1 (and Status not 1/2); only completed rows are analyzed.")
    n_excluded: int = Field(default=0, ge=0, description="Rows excluded as preview/test or incomplete, equal to n_rows - n_completed.")
    status: Literal["imported", "analyzed"] = Field(default="imported", description="Lifecycle state: imported or analyzed.")
    columns: List[SurveyColumn] = Field(default_factory=list, description="Parsed SurveyColumn metadata for every CSV/TSV column.")
    sample: bool = Field(default=False, description="True when loaded from the bundled sample fixture.")
    invited_count: Optional[int] = Field(default=None, ge=1, description="Optional denominator for response-rate reporting.")


class ReferenceDocument(BaseModel):
    """A curated entry in the shipped NAM/CDC-NIOSH/HHS reference library."""

    doc_id: str = Field(..., description="Unique reference identifier, e.g. NAM-NATIONAL-PLAN-2022.")
    title: str = Field(default="", description="Document title.")
    source_org: Literal["NAM", "CDC/NIOSH", "CDC", "HHS/OSG", "AHA", "IHI", "AMA", "HERO"] = Field(default="NAM", description="Publishing organization.")
    doc_type: Literal["national_plan", "framework", "guide", "tool", "workbook", "fact_sheet", "compendium", "white_paper"] = Field(default="guide", description="Document kind.")
    publication_year: int = Field(default=2022, description="Publication year.")
    url: str = Field(default="", description="Authoritative source URL.")
    priority_area: Optional[int] = Field(default=None, ge=1, le=7, description="NAM National Plan priority area 1-7 supported by the document.")
    summary: str = Field(default="", description="One-to-three sentence abstract.")
    key_strategies: List[str] = Field(default_factory=list, description="Evidence-based actions extracted from the document.")
    full_text: str = Field(default="", description="Stored body text returned by get_reference and searched by search_references.")


class BudgetLine(BaseModel):
    """One pilot cost line in an NIH R&R budget category."""

    line_id: str = Field(..., description="Unique budget line identifier, e.g. BL-001.")
    category: Literal["personnel", "fringe_benefits", "equipment", "travel", "materials_supplies", "consultant_services", "contractual", "other", "indirect"] = Field(..., description="R&R budget category.")
    description: str = Field(default="", description="Cost item description.")
    quantity: int = Field(default=1, ge=0, description="Units such as people, sessions, months, or items; defaults to 1.")
    unit_cost: float = Field(default=0.0, ge=0, description="Cost per unit in USD.")
    total: int = Field(default=0, ge=0, description="round(quantity * unit_cost) to the nearest whole dollar.")
    justification: str = Field(default="", description="Budget justification narrative required for every line.")
    category_order: int = Field(default=0, ge=0, description="R&R form sort order across budget categories.")


class Proposal(BaseModel):
    """The draft one-page staff stress-reduction pilot proposal."""

    proposal_id: str = Field(..., description="Unique proposal identifier, e.g. PROP-2026-003.")
    title: str = Field(..., description="Proposal title.")
    status: Literal["draft", "ready", "submitted"] = Field(default="draft", description="Lifecycle state: draft, ready, or submitted.")
    pilot_goal: str = Field(default="", description="One-sentence pilot objective.")
    target_population: str = Field(default="", description="Population targeted by the pilot.")
    pilot_duration_months: int = Field(default=12, ge=1, description="Pilot length in months; defaults to 12.")
    survey_id: Optional[str] = Field(default=None, description="Linked Survey used for auto-filling problem/needs.")
    linked_doc_ids: List[str] = Field(default_factory=list, description="ReferenceDocument doc_ids linked for evidence citations.")
    sections: Dict[str, str] = Field(
        default_factory=lambda: {k: "" for k in PROPOSAL_SECTION_KEYS},
        description="Proposal section text keyed by problem_statement, intervention, evidence_base, evaluation, budget_narrative, and sustainability.",
    )
    created_at: str = Field(default="", description="ISO-8601 creation timestamp.")
    updated_at: str = Field(default="", description="ISO-8601 last edit timestamp.")
    submitted_at: Optional[str] = Field(default=None, description="ISO-8601 submission timestamp; null until submit_proposal.")


class WorkspaceState(BaseModel):
    """Top-level scenario model holding the full workspace state."""

    current_time: str = Field(default="2026-01-01T00:00:00Z", description="Current time as an ISO-8601 string.")
    clock_minutes: int = Field(default=0, ge=0, description="Minutes elapsed from the base time, driving deterministic timestamps.")
    next_survey_seq: int = Field(default=1, ge=1, description="Sequential counter for survey identifiers.")
    next_budget_seq: int = Field(default=1, ge=1, description="Sequential counter for budget line identifiers.")
    next_proposal_seq: int = Field(default=1, ge=1, description="Sequential counter for proposal identifiers.")
    surveys: Dict[str, Survey] = Field(default_factory=dict, description="Imported surveys keyed by survey_id.")
    survey_data: Dict[str, List[Dict[str, Optional[str]]]] = Field(default_factory=dict, description="Raw response rows keyed by survey_id.")
    references: Dict[str, ReferenceDocument] = Field(default_factory=dict, description="Shipped reference library keyed by doc_id.")
    budget_lines: Dict[str, BudgetLine] = Field(default_factory=dict, description="Pilot budget lines keyed by line_id.")
    proposals: Dict[str, Proposal] = Field(default_factory=dict, description="Draft proposals keyed by proposal_id.")


DATABASE_SCHEMA = [SurveyColumn, Survey, ReferenceDocument, BudgetLine, Proposal, WorkspaceState]


class _CsvError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class StaffWellBeingPilotWorkspace:
    """Hospital staff well-being pilot planning workspace."""

    def __init__(self, config: dict):
        self.config = WorkspaceState(**config)
        self.config.references = {d["doc_id"]: ReferenceDocument(**d) for d in REFERENCE_DATA}

    # ----- deterministic time helpers -----

    def _now_iso(self) -> str:
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        return (base + timedelta(minutes=self.config.clock_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _tick(self, minutes: int = 1) -> None:
        self.config.clock_minutes += minutes
        self.config.current_time = self._now_iso()

    # ----- generic helpers -----

    @staticmethod
    def _clean(text: Optional[str]) -> Optional[str]:
        if text is None:
            return None
        s = str(text).strip()
        return s if s else None

    def _completed_rows(self, survey: Survey) -> List[Dict[str, Optional[str]]]:
        rows = self.config.survey_data.get(survey.survey_id, [])
        has_finished = any(c.column_key == "Finished" for c in survey.columns)
        if not has_finished:
            return list(rows)
        completed: List[Dict[str, Optional[str]]] = []
        for r in rows:
            fin = r.get("Finished")
            if fin is None or str(fin).strip() != "1":
                continue
            st = r.get("Status")
            if st is not None and str(st).strip() in ("1", "2"):
                continue
            completed.append(r)
        return completed

    def _parse_raw(self, row: Dict[str, Optional[str]], col: SurveyColumn) -> Optional[float]:
        v = row.get(col.column_key)
        if v is None:
            return None
        s = str(v).strip()
        if s == "":
            return None
        try:
            return float(s)
        except ValueError:
            return None

    def _score_raw(self, raw: Optional[float], col: SurveyColumn) -> Optional[float]:
        if raw is None:
            return None
        if col.scoring_rule == "days_band":
            # Stored values are already band codes (0-4 per recode_values).
            if col.reverse_scored:
                max_key = max(col.recode_values.keys()) if col.recode_values else 4
                return float(max_key - raw)
            return float(raw)
        if col.reverse_scored:
            if col.recode_values:
                max_key = max(col.recode_values.keys())
                return float(max_key + 1 - raw)
            return float(5 - raw)
        return float(raw)

    def _item_unfavorable(self, raw: float, col: SurveyColumn, favorable_direction: str) -> bool:
        if col.response_scale not in ("likert4", "likert5", "days"):
            return False
        keys = sorted(col.recode_values.keys())
        if len(keys) < 2:
            return False
        bottom_two = keys[:2]
        top_two = keys[-2:]
        if col.reverse_scored:
            if favorable_direction == "higher_better":
                return raw in top_two
            return raw in bottom_two
        if favorable_direction == "higher_better":
            return raw in bottom_two
        return raw in top_two

    def _construct_scores(self, survey: Survey, construct: str, rows: List[dict]) -> List[float]:
        cols = [c for c in survey.columns if c.construct == construct and c.data_type == "response"]
        if not cols:
            return []
        scores: List[float] = []
        for row in rows:
            vals = [self._score_raw(raw, c) for c in cols for raw in [self._parse_raw(row, c)]]
            vals = [v for v in vals if v is not None]
            if not vals:
                continue
            rule = cols[0].scoring_rule
            if rule == "scale_mean":
                scores.append(sum(vals) / len(vals))
            elif rule == "index_sum":
                scores.append(sum(vals))
            else:
                scores.append(vals[0])
        return scores

    def _construct_present(self, survey: Survey, construct: str) -> bool:
        return any(c.construct == construct for c in survey.columns)

    @staticmethod
    def _mean_sd_n(scores: List[float]):
        if not scores:
            return None, None, 0
        n = len(scores)
        m = sum(scores) / n
        if n == 1:
            sd = 0.0
        else:
            var = sum((x - m) ** 2 for x in scores) / (n - 1)
            sd = var ** 0.5
        return m, sd, n

    def _domain_row_count(self, survey: Survey, domain: str, rows: List[dict]) -> int:
        present = [c for c in WELLBQ_DOMAIN_CONSTRUCTS[domain] if self._construct_present(survey, c)]
        count = 0
        for row in rows:
            has_score = False
            for construct in present:
                cols = [c for c in survey.columns if c.construct == construct and c.data_type == "response"]
                for c in cols:
                    if self._parse_raw(row, c) is not None:
                        has_score = True
                        break
                if has_score:
                    break
            if has_score:
                count += 1
        return count

    def _domain_stats(self, survey: Survey, domain: str, rows: List[dict]) -> Optional[dict]:
        domain_constructs = WELLBQ_DOMAIN_CONSTRUCTS[domain]
        present = [c for c in domain_constructs if self._construct_present(survey, c)]
        if not present:
            return None
        if len(present) / len(domain_constructs) < 0.5:
            return None
        construct_stats = []
        for construct in present:
            scores = self._construct_scores(survey, construct, rows)
            if not scores:
                continue
            m, sd, n = self._mean_sd_n(scores)
            construct_stats.append({"construct": construct, "mean": m, "sd": sd, "n": n})
        if not construct_stats:
            return None
        domain_mean = sum(cs["mean"] for cs in construct_stats) / len(construct_stats)
        return {"domain_mean": domain_mean, "constructs": construct_stats, "n": self._domain_row_count(survey, domain, rows)}

    def _construct_unfavorable(self, survey: Survey, construct: str, rows: List[dict], favorable_direction: str = "higher_better") -> Optional[float]:
        cols = [c for c in survey.columns if c.construct == construct and c.data_type == "response"]
        if not cols:
            return None
        unfavorable = 0
        total = 0
        for c in cols:
            for row in rows:
                raw = self._parse_raw(row, c)
                if raw is None:
                    continue
                total += 1
                if self._item_unfavorable(raw, c, favorable_direction):
                    unfavorable += 1
        if total == 0:
            return None
        return unfavorable / total

    def _domain_unfavorable(self, survey: Survey, domain: str, rows: List[dict], favorable_direction: str = "higher_better") -> Optional[float]:
        present = [c for c in WELLBQ_DOMAIN_CONSTRUCTS[domain] if self._construct_present(survey, c)]
        unfavorable = 0
        total = 0
        for construct in present:
            cols = [c for c in survey.columns if c.construct == construct and c.data_type == "response"]
            for c in cols:
                for row in rows:
                    raw = self._parse_raw(row, c)
                    if raw is None:
                        continue
                    total += 1
                    if self._item_unfavorable(raw, c, favorable_direction):
                        unfavorable += 1
        if total == 0:
            return None
        return unfavorable / total

    def _row_domain_score(self, survey: Survey, domain: str, row: dict) -> Optional[float]:
        present = [c for c in WELLBQ_DOMAIN_CONSTRUCTS[domain] if self._construct_present(survey, c)]
        vals: List[float] = []
        for construct in present:
            cols = [c for c in survey.columns if c.construct == construct and c.data_type == "response"]
            cv = [self._score_raw(raw, c) for c in cols for raw in [self._parse_raw(row, c)]]
            cv = [v for v in cv if v is not None]
            if cv:
                rule = cols[0].scoring_rule if cols else None
                if rule == "index_sum":
                    vals.append(sum(cv))
                else:
                    vals.append(sum(cv) / len(cv))
        if not vals:
            return None
        return sum(vals) / len(vals)

    def _top_stressor_items(self, survey: Survey, rows: List[dict], domain: Optional[str] = None) -> List[dict]:
        items: List[dict] = []
        seen = set()
        for col in survey.columns:
            if not col.construct or col.construct in seen:
                continue
            if domain is not None and col.wellbq_domain != domain:
                continue
            seen.add(col.construct)
            uf = self._construct_unfavorable(survey, col.construct, rows)
            scores = self._construct_scores(survey, col.construct, rows)
            if uf is None or not scores:
                continue
            items.append({
                "construct": col.construct,
                "column_key": col.column_key,
                "domain": col.wellbq_domain,
                "unfavorable_pct": uf,
                "mean": sum(scores) / len(scores),
                "n": len(scores),
            })
        items.sort(key=lambda it: (-it["unfavorable_pct"], it["mean"], it["construct"]))
        return items

    @staticmethod
    def _format_stressor_items(items: List[dict], limit: int) -> List[dict]:
        out = []
        for it in items[:limit]:
            out.append({
                "construct": it["construct"],
                "column_key": it["column_key"],
                "domain": it["domain"],
                "unfavorable_pct": round(it["unfavorable_pct"], 2),
                "mean": round(it["mean"], 2),
                "n": it["n"],
            })
        return out

    @staticmethod
    def _round_construct(cs: dict) -> dict:
        return {"construct": cs["construct"], "mean": round(cs["mean"], 2), "sd": round(cs["sd"], 2), "n": cs["n"]}

    @staticmethod
    def _scoring_note(domain: str, n_constructs: int) -> str:
        total = len(WELLBQ_DOMAIN_CONSTRUCTS[domain])
        return f"Scales averaged after reverse-coding; higher = better. Domain reported ({n_constructs}/{total} constructs present)."

    def _group_rows(self, rows: List[dict], group_col: SurveyColumn) -> Dict[str, List[dict]]:
        groups: Dict[str, List[dict]] = {}
        for row in rows:
            raw = row.get(group_col.column_key)
            if raw is None or str(raw).strip() == "":
                continue
            label = self._group_label(group_col, raw)
            groups.setdefault(label, []).append(row)
        return groups

    @staticmethod
    def _group_label(col: SurveyColumn, raw: Optional[str]) -> str:
        try:
            v = int(float(str(raw).strip()))
        except (ValueError, TypeError):
            return str(raw).strip()
        if col.recode_values and v in col.recode_values:
            return col.recode_values[v]
        return str(v)

    def _mark_analyzed(self, survey_id: str) -> None:
        survey = self.config.surveys.get(survey_id)
        if survey is not None and survey.status != "analyzed":
            survey.status = "analyzed"

    # ----- survey import & inspection -----

    @tool
    def import_survey(self, name: str, csv_text: str = None, format: str = "qualtrics_csv", invited_count: int = None) -> dict:
        """Import a Qualtrics-style staff well-being survey dataset.

        Args:
            name: Display name for the imported survey.
            csv_text: CSV/TSV export text; if omitted, loads the bundled sample fixture.
            format: qualtrics_csv or simple_csv.
            invited_count: Optional denominator for later response-rate reporting.

        Returns:
            The imported Survey object with parsed column metadata.
        """
        if csv_text is None or not str(csv_text).strip():
            csv_text = _build_sample_csv()
            sample = True
            format = "qualtrics_csv"
            if invited_count is None:
                invited_count = 200
        else:
            sample = False
        if format not in ("qualtrics_csv", "simple_csv"):
            return {"error": "InvalidCsvFormat", "message": "Unrecognized CSV structure."}
        if invited_count is not None and invited_count < 1:
            invited_count = None
        try:
            header, qtext_row, qid_row, data_rows = self._parse_csv_text(str(csv_text), format)
        except _CsvError as e:
            return {"error": e.code, "message": e.message}

        columns: List[SurveyColumn] = []
        for i in range(len(header)):
            key = header[i].strip() if i < len(header) else ""
            if not key:
                key = f"COL{i + 1}"
            qt = qtext_row[i] if qtext_row and i < len(qtext_row) else None
            qi = qid_row[i] if qid_row and i < len(qid_row) else None
            values = [r[i] if i < len(r) else None for r in data_rows]
            columns.append(self._build_column(key, self._clean(qt), self._clean(qi), values))

        data_cols = [c for c in columns if c.data_type in ("response", "scoring", "embedded")]
        if not data_cols:
            return {"error": "ColumnMappingError", "message": "No usable data columns were found in the file."}

        rows_data: List[Dict[str, Optional[str]]] = []
        for r in data_rows:
            row: Dict[str, Optional[str]] = {}
            for i, col in enumerate(columns):
                row[col.column_key] = r[i] if i < len(r) else None
            rows_data.append(row)

        n_rows = len(rows_data)
        has_finished = any(c.column_key == "Finished" for c in columns)
        n_completed = 0
        for r in rows_data:
            if has_finished:
                fin = r.get("Finished")
                if fin is None or str(fin).strip() != "1":
                    continue
                st = r.get("Status")
                if st is not None and str(st).strip() in ("1", "2"):
                    continue
                n_completed += 1
            else:
                n_completed += 1
        n_excluded = n_rows - n_completed

        self._tick(2)
        survey_id = f"SURV-2026-{self.config.next_survey_seq:03d}"
        self.config.next_survey_seq += 1
        survey = Survey(
            survey_id=survey_id,
            name=name,
            source_filename="sample_staff_wellbeing_2026.csv" if sample else "uploaded_survey_export.csv",
            imported_at=self.config.current_time,
            n_rows=n_rows,
            n_completed=n_completed,
            n_excluded=n_excluded,
            status="imported",
            columns=columns,
            sample=sample,
            invited_count=invited_count,
        )
        self.config.surveys[survey_id] = survey
        self.config.survey_data[survey_id] = rows_data
        return survey.model_dump()

    def _parse_csv_text(self, csv_text: str, format: str):
        csv_text = csv_text.lstrip("\ufeff")
        lines = csv_text.splitlines()
        if not lines:
            raise _CsvError("InvalidCsvFormat", "Unrecognized CSV structure.")
        first = lines[0]
        delimiter = "\t" if ("\t" in first and first.count("\t") >= first.count(",")) else ","
        reader = csv.reader(io.StringIO(csv_text), delimiter=delimiter)
        rows: List[List[str]] = []
        for r in reader:
            if r and (len(r) > 1 or (len(r) == 1 and r[0].strip() != "")):
                rows.append([c.strip() for c in r])
        if format == "qualtrics_csv":
            if len(rows) < 4:
                raise _CsvError("InvalidCsvFormat", "Unrecognized CSV structure.")
            header, qtext, qid, data = rows[0], rows[1], rows[2], rows[3:]
        else:
            if len(rows) < 2:
                raise _CsvError("InvalidCsvFormat", "Unrecognized CSV structure.")
            header, qtext, qid, data = rows[0], None, None, rows[1:]
        if not data:
            raise _CsvError("NoResponseRows", "The file contains no response rows.")
        # trim trailing empty header cells
        last = 0
        for i, h in enumerate(header):
            if h.strip() != "":
                last = i
        header = header[: last + 1]
        return header, qtext, qid, data

    @staticmethod
    def _distinct_values(values: List[Optional[str]]) -> List[str]:
        seen: List[str] = []
        for v in values:
            if v is None or str(v).strip() == "":
                continue
            s = str(v).strip()
            if s not in seen:
                seen.append(s)
        return seen

    @staticmethod
    def _match_wellbq(qtext: Optional[str]) -> Optional[str]:
        if not qtext:
            return None
        norm = qtext.strip().lower()
        for construct, spec in WELLBQ_CONSTRUCT_MAP.items():
            for stem in spec["stems"]:
                if stem in norm:
                    return construct
        return None

    @staticmethod
    def _match_demographic(qtext: Optional[str]) -> Optional[str]:
        if not qtext:
            return None
        norm = qtext.strip().lower()
        for key, spec in DEMOGRAPHIC_SPEC.items():
            for stem in spec["stems"]:
                if stem in norm:
                    return key
        return None

    def _build_column(self, key: str, qtext: Optional[str], qid: Optional[str], values: List[Optional[str]]) -> SurveyColumn:
        if key.lower() in METADATA_KEYS:
            return SurveyColumn(column_key=key, question_text=None, import_id=qid, data_type="metadata")
        if re.match(r"^SC\d*$", key):
            return SurveyColumn(column_key=key, question_text=qtext, import_id=qid, data_type="scoring", response_scale="numeric", recode_values={})
        construct = self._match_wellbq(qtext)
        if construct:
            spec = WELLBQ_CONSTRUCT_MAP[construct]
            return SurveyColumn(
                column_key=key,
                question_text=qtext,
                import_id=qid,
                data_type="response",
                response_scale=spec["scale"],
                recode_values=dict(spec["recode"]),
                wellbq_domain=spec["domain"],
                construct=construct,
                scoring_rule=spec["scoring_rule"],
                reverse_scored=spec["reverse"],
            )
        demo = self._match_demographic(qtext)
        if demo:
            spec = DEMOGRAPHIC_SPEC[demo]
            return SurveyColumn(
                column_key=key,
                question_text=qtext,
                import_id=qid,
                data_type="response",
                response_scale=spec["scale"],
                recode_values=dict(spec["recode"]),
            )
        dtype = "response" if key.startswith("Q") else "embedded"
        distinct = self._distinct_values(values)
        numeric_vals = []
        for v in distinct:
            try:
                float(v)
                numeric_vals.append(v)
            except ValueError:
                pass
        if numeric_vals and len(numeric_vals) == len(distinct) and len(distinct) <= 10:
            ints = sorted({int(float(v)) for v in numeric_vals})
            all_integer = all(float(v).is_integer() for v in numeric_vals)
            if all_integer and len(ints) <= 10:
                recode = {v: str(v) for v in ints}
                scale = "categorical" if len(ints) <= 5 else "numeric"
                return SurveyColumn(column_key=key, question_text=qtext, import_id=qid, data_type=dtype, response_scale=scale, recode_values=recode)
            return SurveyColumn(column_key=key, question_text=qtext, import_id=qid, data_type=dtype, response_scale="numeric", recode_values={})
        return SurveyColumn(column_key=key, question_text=qtext, import_id=qid, data_type=dtype, response_scale="text", recode_values={})

    @tool
    def list_surveys(self) -> list:
        """List imported surveys ordered by import time descending.

        Returns:
            Array of survey summaries.
        """
        surveys = sorted(self.config.surveys.values(), key=lambda s: s.imported_at, reverse=True)
        return [
            {
                "survey_id": s.survey_id,
                "name": s.name,
                "n_rows": s.n_rows,
                "n_completed": s.n_completed,
                "status": s.status,
                "imported_at": s.imported_at,
            }
            for s in surveys
        ]

    @tool
    def get_survey(self, survey_id: str) -> dict:
        """Return the full Survey object including column metadata.

        Args:
            survey_id: Survey identifier from import_survey or list_surveys.

        Returns:
            The Survey object with all column metadata.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        return survey.model_dump()

    @tool
    def delete_survey(self, survey_id: str) -> dict:
        """Delete an imported survey and its response rows.

        Args:
            survey_id: Survey identifier to delete.

        Returns:
            Confirmation with the deleted survey_id.
        """
        if survey_id not in self.config.surveys:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        del self.config.surveys[survey_id]
        self.config.survey_data.pop(survey_id, None)
        return {"deleted": True, "survey_id": survey_id}

    # ----- analysis -----

    @tool
    def survey_summary(self, survey_id: str, invited_count: int = None) -> dict:
        """Compute overall survey statistics and top stressors.

        Args:
            survey_id: Survey identifier.
            invited_count: Optional denominator override for response-rate reporting.

        Returns:
            Summary with completion/response rates, domain scores, and top stressors.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        rows = self._completed_rows(survey)
        if not rows:
            return {"error": "NoCompletedResponses", "message": "No completed responses are available for analysis."}
        self._mark_analyzed(survey_id)
        n_rows = survey.n_rows
        n_completed = len(rows)
        n_excluded = n_rows - n_completed
        completion_rate = round(n_completed / n_rows, 4) if n_rows else 0.0
        ic = invited_count if invited_count is not None else survey.invited_count
        result = {
            "survey_id": survey_id,
            "n_rows": n_rows,
            "n_completed": n_completed,
            "n_excluded": n_excluded,
            "completion_rate": completion_rate,
        }
        if ic is not None and ic > 0:
            result["invited_count"] = ic
            result["response_rate"] = round(n_completed / ic, 4)
        domain_scores = {}
        for domain in WELLBQ_DOMAIN_CONSTRUCTS:
            stats = self._domain_stats(survey, domain, rows)
            if stats:
                domain_scores[domain] = {"mean": round(stats["domain_mean"], 2), "n": stats["n"]}
        result["domain_scores"] = domain_scores
        items = self._top_stressor_items(survey, rows)
        result["top_stressors"] = [
            {"construct": it["construct"], "unfavorable_pct": round(it["unfavorable_pct"], 2)}
            for it in items[:3]
        ]
        return result

    @tool
    def domain_scores(self, survey_id: str, domain: str = None, group_by: str = None) -> dict:
        """Compute NIOSH WellBQ domain and construct scores.

        Args:
            survey_id: Survey identifier.
            domain: Optional WellBQ domain; if omitted, all mapped domains are returned.
            group_by: Optional categorical column_key for grouped scores.

        Returns:
            Construct/domain means, standard deviations, and sample sizes.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        rows = self._completed_rows(survey)
        if not rows:
            return {"error": "NoCompletedResponses", "message": "No completed responses are available for analysis."}
        if domain is not None and domain not in WELLBQ_DOMAIN_CONSTRUCTS:
            return {"error": "DomainNotMapped", "message": "The requested domain has no mapped constructs in this survey."}
        group_col = None
        if group_by:
            group_col = next((c for c in survey.columns if c.column_key == group_by), None)
            if group_col is None or group_col.response_scale != "categorical":
                return {"error": "InvalidGroupColumn", "message": "The group_by column is not categorical or does not exist."}
        self._mark_analyzed(survey_id)

        if group_col is not None:
            groups = self._group_rows(rows, group_col)
            out_groups = []
            suppressed = []
            for label in sorted(groups):
                g_rows = groups[label]
                if len(g_rows) < 5:
                    suppressed.append(label)
                    continue
                if domain is not None:
                    stats = self._domain_stats(survey, domain, g_rows)
                    if stats:
                        out_groups.append({
                            "group": label,
                            "n": len(g_rows),
                            "domain_mean": round(stats["domain_mean"], 2),
                            "constructs": [self._round_construct(cs) for cs in stats["constructs"]],
                        })
                else:
                    dm = {}
                    for d in WELLBQ_DOMAIN_CONSTRUCTS:
                        stats = self._domain_stats(survey, d, g_rows)
                        if stats:
                            dm[d] = round(stats["domain_mean"], 2)
                    out_groups.append({"group": label, "n": len(g_rows), "domain_means": dm})
            return {
                "survey_id": survey_id,
                "domain": domain if domain else "all",
                "group_by": group_by,
                "groups": out_groups,
                "suppressed_cells": suppressed,
            }

        if domain is not None:
            stats = self._domain_stats(survey, domain, rows)
            if stats is None:
                return {"error": "DomainNotMapped", "message": "The requested domain has no mapped constructs in this survey."}
            return {
                "survey_id": survey_id,
                "domain": domain,
                "constructs": [self._round_construct(cs) for cs in stats["constructs"]],
                "domain_mean": round(stats["domain_mean"], 2),
                "scoring_note": self._scoring_note(domain, len(stats["constructs"])),
            }
        domains = {}
        for d in WELLBQ_DOMAIN_CONSTRUCTS:
            stats = self._domain_stats(survey, d, rows)
            if stats:
                domains[d] = {
                    "domain_mean": round(stats["domain_mean"], 2),
                    "constructs": [self._round_construct(cs) for cs in stats["constructs"]],
                    "n": stats["n"],
                }
        return {
            "survey_id": survey_id,
            "domains": domains,
            "scoring_note": "Scales averaged after reverse-coding; higher = better.",
        }

    @tool
    def question_breakdown(self, survey_id: str, column_key: str, include_text: bool = True) -> dict:
        """Produce a frequency distribution for a single survey question.

        Args:
            survey_id: Survey identifier.
            column_key: Column identifier from get_survey columns.
            include_text: Whether to report labels instead of code values.

        Returns:
            Distribution, mean, and unfavorable percentage for the question.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        col = next((c for c in survey.columns if c.column_key == column_key), None)
        if col is None:
            return {"error": "ColumnNotFound", "message": "No column with that column_key exists in the survey."}
        rows = self._completed_rows(survey)
        if not rows:
            return {"error": "NoCompletedResponses", "message": "No completed responses are available for analysis."}
        self._mark_analyzed(survey_id)

        counts: Dict[int, int] = {}
        raw_vals: List[float] = []
        for row in rows:
            raw = self._parse_raw(row, col)
            if raw is None:
                continue
            raw_vals.append(raw)
            v = int(raw) if float(raw).is_integer() else raw
            counts[v] = counts.get(v, 0) + 1
        n_responses = len(raw_vals)
        distribution = []
        for v in sorted(counts.keys()):
            label = self._group_label(col, str(v)) if include_text else str(v)
            distribution.append({
                "value": v,
                "label": label,
                "count": counts[v],
                "percent": round(counts[v] / n_responses, 4) if n_responses else 0.0,
            })
        mean = None
        if col.response_scale in ("likert4", "likert5", "numeric", "days"):
            mean = round(sum(raw_vals) / n_responses, 2) if n_responses else None
        unfavorable_pct = None
        if n_responses and col.response_scale in ("likert4", "likert5", "days"):
            uf_count = sum(1 for raw in raw_vals if self._item_unfavorable(raw, col, "higher_better"))
            unfavorable_pct = round(uf_count / n_responses, 4)
        result = {
            "column_key": column_key,
            "question_text": col.question_text,
            "domain": col.wellbq_domain,
            "construct": col.construct,
            "n_responses": n_responses,
            "distribution": distribution,
            "mean": mean,
            "unfavorable_pct": unfavorable_pct,
        }
        note = self._benchmark_note(col)
        if note:
            result["benchmark_note"] = note
        return result

    @staticmethod
    def _benchmark_note(col: SurveyColumn) -> Optional[str]:
        if col.construct == "work_negative_affect":
            return "46% of U.S. health workers reported burnout often/very often in 2022, up from 32% in 2018 (CDC Vital Signs, 2023)."
        if col.construct == "harassment_violence":
            return "In 2022, 13.4% of health workers reported harassment at work (Nigam et al., MMWR 2023)."
        return None

    @tool
    def cross_tab(self, survey_id: str, metric: str, group_by: str, favorable_direction: str = "higher_better") -> dict:
        """Compare well-being scores across categorical groups.

        Args:
            survey_id: Survey identifier.
            metric: WellBQ construct name, mapped column_key, or domain enum.
            group_by: Categorical column_key used for grouping.
            favorable_direction: higher_better or lower_better.

        Returns:
            Per-group size, metric mean, unfavorable percentage, and suppressed cells.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        group_col = next((c for c in survey.columns if c.column_key == group_by), None)
        if group_col is None or group_col.response_scale != "categorical":
            return {"error": "InvalidGroupColumn", "message": "The group_by column is not categorical or does not exist."}
        rows = self._completed_rows(survey)
        if not rows:
            return {"error": "NoCompletedResponses", "message": "No completed responses are available for analysis."}
        if favorable_direction not in ("higher_better", "lower_better"):
            favorable_direction = "higher_better"

        metric_type = None
        if metric in WELLBQ_DOMAIN_CONSTRUCTS:
            if any(c.wellbq_domain == metric for c in survey.columns):
                metric_type = "domain"
        elif any(c.construct == metric for c in survey.columns):
            metric_type = "construct"
        elif any(c.column_key == metric for c in survey.columns):
            metric_type = "column"
        if metric_type is None:
            return {"error": "InvalidMetric", "message": "The metric is not a known domain, construct, or column."}
        self._mark_analyzed(survey_id)

        groups = self._group_rows(rows, group_col)
        out_groups = []
        suppressed = []
        for label in sorted(groups):
            g_rows = groups[label]
            n = len(g_rows)
            if n < 5:
                suppressed.append(label)
                continue
            mean, uf = self._metric_stats(metric, metric_type, survey, g_rows, favorable_direction)
            if mean is None:
                continue
            out_groups.append({
                "group": label,
                "n": n,
                "mean": round(mean, 2),
                "unfavorable_pct": round(uf, 2) if uf is not None else None,
            })
        out_groups.sort(key=lambda g: g["mean"])
        return {
            "survey_id": survey_id,
            "metric": metric,
            "group_by": group_by,
            "groups": out_groups,
            "suppressed_cells": suppressed,
        }

    def _metric_stats(self, metric: str, metric_type: str, survey: Survey, rows: List[dict], favorable_direction: str):
        if metric_type == "column":
            col = next(c for c in survey.columns if c.column_key == metric)
            scores = []
            uf = 0
            total = 0
            for row in rows:
                raw = self._parse_raw(row, col)
                if raw is None:
                    continue
                s = self._score_raw(raw, col)
                if s is not None:
                    scores.append(s)
                total += 1
                if self._item_unfavorable(raw, col, favorable_direction):
                    uf += 1
            mean = sum(scores) / len(scores) if scores else None
            return mean, (uf / total if total else None)
        if metric_type == "construct":
            scores = self._construct_scores(survey, metric, rows)
            mean = sum(scores) / len(scores) if scores else None
            uf = self._construct_unfavorable(survey, metric, rows, favorable_direction)
            return mean, uf
        if metric_type == "domain":
            scores = []
            for row in rows:
                s = self._row_domain_score(survey, metric, row)
                if s is not None:
                    scores.append(s)
            mean = sum(scores) / len(scores) if scores else None
            uf = self._domain_unfavorable(survey, metric, rows, favorable_direction)
            return mean, uf
        return None, None

    @tool
    def top_stressors(self, survey_id: str, domain: str = None, group_by: str = None, limit: int = 10) -> dict:
        """Rank WellBQ constructs by unfavorable percentage.

        Args:
            survey_id: Survey identifier.
            domain: Optional WellBQ domain enum to filter.
            group_by: Optional categorical column_key for within-group ranking.
            limit: Maximum number of stressor items to return.

        Returns:
            Ranked stressor items tagged with domain and construct.
        """
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        rows = self._completed_rows(survey)
        if not rows:
            return {"error": "NoCompletedResponses", "message": "No completed responses are available for analysis."}
        if domain is not None and domain not in WELLBQ_DOMAIN_CONSTRUCTS:
            domain = None
        if not any(c.construct for c in survey.columns):
            return {"error": "NoMappedWellBQColumns", "message": "No mapped WellBQ columns are present in this survey."}
        self._mark_analyzed(survey_id)

        if group_by:
            group_col = next((c for c in survey.columns if c.column_key == group_by), None)
            if group_col is None or group_col.response_scale != "categorical":
                return {"error": "InvalidGroupColumn", "message": "The group_by column is not categorical or does not exist."}
            groups = self._group_rows(rows, group_col)
            out_groups = []
            suppressed = []
            for label in sorted(groups):
                g_rows = groups[label]
                if len(g_rows) < 5:
                    suppressed.append(label)
                    continue
                items = self._top_stressor_items(survey, g_rows, domain)
                out_groups.append({"group": label, "items": self._format_stressor_items(items, limit)})
            return {
                "survey_id": survey_id,
                "group_by": group_by,
                "groups": out_groups,
                "suppressed_cells": suppressed,
            }
        items = self._top_stressor_items(survey, rows, domain)
        return {"survey_id": survey_id, "items": self._format_stressor_items(items, limit)}

    # ----- reference library -----

    @staticmethod
    def _reference_brief(d: ReferenceDocument) -> dict:
        return {
            "doc_id": d.doc_id,
            "title": d.title,
            "source_org": d.source_org,
            "doc_type": d.doc_type,
            "year": d.publication_year,
            "priority_area": d.priority_area,
            "summary": d.summary,
            "key_strategies": list(d.key_strategies),
        }

    @tool
    def search_references(self, query: str = "", source_org: str = None, priority_area: int = None) -> dict:
        """Search the shipped NAM/CDC-NIOSH/HHS reference library.

        Args:
            query: Keyword search text; empty means list all documents.
            source_org: Optional source organization filter.
            priority_area: Optional NAM National Plan priority area filter.

        Returns:
            Matching reference documents sorted by relevance, then year.
        """
        docs = list(self.config.references.values())
        if source_org:
            docs = [d for d in docs if d.source_org == source_org]
        if priority_area is not None:
            docs = [d for d in docs if d.priority_area == priority_area]
        if query and str(query).strip():
            q = str(query).strip().lower()
            terms = [t for t in re.split(r"\W+", q) if t]
            scored = []
            for d in docs:
                hay = " ".join([d.title, d.summary, " ".join(d.key_strategies), d.full_text]).lower()
                score = sum(hay.count(t) for t in terms)
                scored.append((score, d))
            scored.sort(key=lambda pair: (-pair[0], -pair[1].publication_year, pair[1].doc_id))
            docs = [d for score, d in scored]
        else:
            docs = sorted(docs, key=lambda d: (-d.publication_year, d.doc_id))
        return {"query": query or "", "count": len(docs), "results": [self._reference_brief(d) for d in docs]}

    @tool
    def get_reference(self, doc_id: str, max_chars: int = 5000) -> dict:
        """Return the full stored text of a reference document.

        Args:
            doc_id: Reference identifier from search_references or get_strategy_recommendations.
            max_chars: Maximum number of full_text characters to return.

        Returns:
            ReferenceDocument fields plus truncated full_text.
        """
        d = self.config.references.get(doc_id)
        if d is None:
            return {"error": "ReferenceNotFound", "message": "No reference document exists with that doc_id."}
        ft = d.full_text or ""
        if len(ft) > max_chars:
            ft = ft[:max_chars] + "..."
        return {
            "doc_id": d.doc_id,
            "title": d.title,
            "source_org": d.source_org,
            "doc_type": d.doc_type,
            "publication_year": d.publication_year,
            "url": d.url,
            "priority_area": d.priority_area,
            "summary": d.summary,
            "key_strategies": list(d.key_strategies),
            "full_text": ft,
        }

    @tool
    def get_strategy_recommendations(self, need: str, category: str = None) -> dict:
        """Translate a stress driver into evidence-based intervention strategies.

        Args:
            need: WellBQ-derived need enum (work_overload, burnout, schedule_inflexibility, etc.).
            category: Optional strategy category filter: organizational, individual, or administrative.

        Returns:
            Strategies tagged with source organization/document and NAM priority area.
        """
        if need not in STRATEGY_MAP:
            return {"error": "UnknownNeed", "message": "That need is not a recognized strategy-map need."}
        strategies = STRATEGY_MAP[need]
        if category:
            strategies = [s for s in strategies if s["category"] == category]
        return {"need": need, "strategies": strategies}

    # ----- budget -----

    def _resolve_budget_inputs(self, category: Optional[str], quantity: Optional[int], unit_cost: Optional[float], justification: Optional[str], existing: Optional[BudgetLine] = None):
        """Validate and normalize proposed budget inputs on one shared path.

        Returns (ok, result). On failure ok=False and result is a structured error
        dict; on success ok=True and result is a dict with resolved category,
        quantity, unit_cost, and justification. No state is mutated here.
        """
        if category is not None:
            new_cat = category
        elif existing is not None:
            new_cat = existing.category
        else:
            new_cat = None
        if justification is not None:
            new_jus = justification
        elif existing is not None:
            new_jus = existing.justification
        else:
            new_jus = justification
        if new_cat is None or new_cat not in BUDGET_CATEGORY_ORDER:
            return False, {"error": "InvalidCategory", "message": "Unknown R&R budget category."}
        if new_jus is None or not str(new_jus).strip():
            return False, {"error": "MissingJustification", "message": "Every budget line requires a justification narrative."}
        if quantity is not None:
            try:
                new_qty = int(quantity)
            except (TypeError, ValueError):
                return False, {"error": "InvalidQuantity", "message": "quantity must be a non-negative integer."}
            if new_qty < 0:
                return False, {"error": "InvalidQuantity", "message": "quantity must be a non-negative integer."}
        elif existing is not None:
            new_qty = existing.quantity
        else:
            new_qty = 1
        if unit_cost is not None:
            try:
                new_uc = float(unit_cost)
            except (TypeError, ValueError):
                return False, {"error": "InvalidCost", "message": "unit_cost must be a non-negative number."}
            if new_uc < 0:
                return False, {"error": "InvalidCost", "message": "unit_cost must be a non-negative number."}
        elif existing is not None:
            new_uc = existing.unit_cost
        else:
            return False, {"error": "InvalidCost", "message": "unit_cost is required and must be a non-negative number."}
        if new_cat == "equipment" and new_uc < 10000:
            return False, {
                "error": "EquipmentThreshold",
                "message": "Equipment items must have an acquisition cost of $10,000 or more.",
                "category_suggestion": "materials_supplies",
            }
        return True, {
            "category": new_cat,
            "quantity": new_qty,
            "unit_cost": new_uc,
            "justification": str(new_jus).strip(),
        }

    @tool
    def create_budget_line(self, category: str, description: str, quantity: int = 1, unit_cost: float = None, justification: str = "") -> dict:
        """Add a pilot cost line in an NIH R&R budget category.

        Args:
            category: R&R category (personnel, fringe_benefits, equipment, travel, materials_supplies, consultant_services, contractual, other, indirect).
            description: Item description.
            quantity: Number of units, default 1.
            unit_cost: Cost per unit in USD.
            justification: Non-empty budget justification narrative.

        Returns:
            The created BudgetLine.
        """
        ok, resolved = self._resolve_budget_inputs(category, quantity, unit_cost, justification, existing=None)
        if not ok:
            return resolved
        qty = resolved["quantity"]
        uc = resolved["unit_cost"]
        total = round(qty * uc)
        line_id = f"BL-{self.config.next_budget_seq:03d}"
        self.config.next_budget_seq += 1
        line = BudgetLine(
            line_id=line_id,
            category=resolved["category"],
            description=description,
            quantity=qty,
            unit_cost=uc,
            total=total,
            justification=resolved["justification"],
            category_order=BUDGET_CATEGORY_ORDER[resolved["category"]],
        )
        self.config.budget_lines[line_id] = line
        self._tick(1)
        return line.model_dump()

    @tool
    def update_budget_line(self, line_id: str, category: str = None, description: str = None, quantity: int = None, unit_cost: float = None, justification: str = None) -> dict:
        """Update an existing pilot budget line.

        Args:
            line_id: Budget line identifier.
            category: Optional new R&R category.
            description: Optional new description.
            quantity: Optional new quantity.
            unit_cost: Optional new unit cost in USD.
            justification: Optional new justification.

        Returns:
            The updated BudgetLine.
        """
        line = self.config.budget_lines.get(line_id)
        if line is None:
            return {"error": "LineNotFound", "message": "No budget line exists with that line_id."}
        ok, resolved = self._resolve_budget_inputs(category, quantity, unit_cost, justification, existing=line)
        if not ok:
            return resolved
        line.category = resolved["category"]
        line.description = description if description is not None else line.description
        line.quantity = resolved["quantity"]
        line.unit_cost = resolved["unit_cost"]
        line.justification = resolved["justification"]
        line.total = round(line.quantity * line.unit_cost)
        line.category_order = BUDGET_CATEGORY_ORDER[line.category]
        self._tick(1)
        return line.model_dump()

    @tool
    def delete_budget_line(self, line_id: str) -> dict:
        """Remove a pilot budget line.

        Args:
            line_id: Budget line identifier to delete.

        Returns:
            Confirmation with the deleted line_id.
        """
        if line_id not in self.config.budget_lines:
            return {"error": "LineNotFound", "message": "No budget line exists with that line_id."}
        del self.config.budget_lines[line_id]
        return {"deleted": True, "line_id": line_id}

    @tool
    def list_budget_lines(self, category: str = None) -> list:
        """List pilot budget lines ordered by R&R category.

        Args:
            category: Optional R&R category filter.

        Returns:
            Array of BudgetLine objects.
        """
        lines = list(self.config.budget_lines.values())
        if category:
            lines = [l for l in lines if l.category == category]
        lines.sort(key=lambda l: (l.category_order, l.line_id))
        return [l.model_dump() for l in lines]

    @tool
    def budget_summary(self, indirect_rate: float = 0.0, include_lines: bool = True) -> dict:
        """Summarize the pilot funding request.

        Args:
            indirect_rate: Indirect cost rate applied to direct costs, default 0.0.
            include_lines: Whether to include the by_category breakdown.

        Returns:
            Per-category totals, direct/indirect costs, and total request.
        """
        lines = list(self.config.budget_lines.values())
        lines.sort(key=lambda l: (l.category_order, l.line_id))
        direct = sum(l.total for l in lines if l.category != "indirect")
        indirect = round(direct * indirect_rate)
        total = direct + indirect
        incomplete = [l.line_id for l in lines if not l.justification or not str(l.justification).strip()]
        result = {}
        if include_lines:
            by_category = {}
            for l in lines:
                if l.category != "indirect":
                    by_category[l.category] = by_category.get(l.category, 0) + l.total
            ordered = {}
            for cat in sorted(by_category.keys(), key=lambda c: BUDGET_CATEGORY_ORDER[c]):
                ordered[cat] = by_category[cat]
            result["by_category"] = ordered
        result["direct_costs"] = direct
        result["indirect_rate"] = indirect_rate
        result["indirect_costs"] = indirect
        result["total_request"] = total
        result["incomplete_justifications"] = incomplete
        return result

    # ----- proposal drafting -----

    def _auto_problem_statement(self, survey_id: str) -> str:
        survey = self.config.surveys.get(survey_id)
        if survey is None:
            return ""
        rows = self._completed_rows(survey)
        if not rows:
            return ""
        items = self._top_stressor_items(survey, rows)
        if not items:
            return ""
        top = items[:3]
        parts = [f"{it['construct']} ({it['unfavorable_pct']:.0%} unfavorable)" for it in top]
        resp = ""
        if survey.invited_count:
            resp = f", {len(rows) / survey.invited_count:.0%} response rate"
        text = f"Baseline staff well-being survey (N={len(rows)}{resp}): top stressors are {', '.join(parts)}. "
        means = []
        for domain in WELLBQ_DOMAIN_CONSTRUCTS:
            stats = self._domain_stats(survey, domain, rows)
            if stats:
                means.append(f"{domain} {stats['domain_mean']:.2f}")
        if means:
            text += "Domain means (higher = better): " + "; ".join(means) + "."
        return text

    @tool
    def create_proposal(self, title: str, pilot_goal: str, target_population: str, pilot_duration_months: int = 12, survey_id: str = None, link_doc_ids: list = None) -> dict:
        """Create a draft one-page pilot proposal.

        Args:
            title: Proposal title.
            pilot_goal: One-sentence pilot objective.
            target_population: Population targeted by the pilot.
            pilot_duration_months: Pilot length in months, default 12.
            survey_id: Optional linked Survey identifier for auto-filling problem/needs.
            link_doc_ids: Optional ReferenceDocument identifiers to cite.

        Returns:
            The created Proposal in draft status.
        """
        if survey_id is not None and survey_id not in self.config.surveys:
            return {"error": "SurveyNotFound", "message": "No survey exists with that survey_id."}
        docs = link_doc_ids or []
        for d in docs:
            if d not in self.config.references:
                return {"error": "ReferenceNotFound", "message": "No reference document exists with that doc_id."}
        self._tick(1)
        proposal_id = f"PROP-2026-{self.config.next_proposal_seq:03d}"
        self.config.next_proposal_seq += 1
        sections = {k: "" for k in PROPOSAL_SECTION_KEYS}
        if survey_id:
            sections["problem_statement"] = self._auto_problem_statement(survey_id)
        prop = Proposal(
            proposal_id=proposal_id,
            title=title,
            status="draft",
            pilot_goal=pilot_goal,
            target_population=target_population,
            pilot_duration_months=pilot_duration_months,
            survey_id=survey_id,
            linked_doc_ids=list(docs),
            sections=sections,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
            submitted_at=None,
        )
        self.config.proposals[proposal_id] = prop
        return prop.model_dump()

    @tool
    def set_proposal_section(self, proposal_id: str, section: str, content: str) -> dict:
        """Draft or edit a section of the one-page proposal.

        Args:
            proposal_id: Proposal identifier.
            section: Section key (problem_statement, intervention, evidence_base, evaluation, budget_narrative, sustainability).
            content: Section text to store.

        Returns:
            Status and completeness after the edit.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": "ProposalNotFound", "message": "No proposal exists with that proposal_id."}
        if section not in prop.sections:
            return {"error": "InvalidSection", "message": "Unknown proposal section."}
        if prop.status == "submitted":
            return {"error": "ProposalNotEditable", "message": "Submitted proposals cannot be edited."}
        prop.sections[section] = content
        self._tick(1)
        prop.updated_at = self.config.current_time
        complete = [s for s in CORE_SECTION_KEYS if prop.sections.get(s, "").strip()]
        prop.status = "ready" if len(complete) == len(CORE_SECTION_KEYS) else "draft"
        return {
            "proposal_id": proposal_id,
            "section": section,
            "status": prop.status,
            "sections_complete": complete,
            "updated_at": prop.updated_at,
        }

    @tool
    def get_proposal(self, proposal_id: str) -> dict:
        """Return the full Proposal object plus a readiness checklist.

        Args:
            proposal_id: Proposal identifier.

        Returns:
            The Proposal object with readiness information.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": "ProposalNotFound", "message": "No proposal exists with that proposal_id."}
        complete = [s for s in CORE_SECTION_KEYS if prop.sections.get(s, "").strip()]
        missing = [s for s in CORE_SECTION_KEYS if s not in complete]
        data = prop.model_dump()
        data["readiness"] = {"complete": complete, "missing": missing, "status": prop.status}
        return data

    def _citation_text(self, doc_ids: List[str]) -> str:
        parts = []
        for d in doc_ids:
            doc = self.config.references.get(d)
            if doc:
                parts.append(f"{doc.source_org} ({doc.title})")
        return "; ".join(parts) + "." if parts else ""

    @staticmethod
    def _budget_table_md(bs: dict) -> str:
        lines = ["| Category | Amount |", "|---|---|"]
        if "by_category" in bs:
            for cat, amt in bs["by_category"].items():
                lines.append(f"| {cat.replace('_', ' ').title()} | ${amt:,} |")
        lines.append(f"| **Total request** | **${bs['total_request']:,}** |")
        return "\n".join(lines)

    @tool
    def generate_one_pager(self, proposal_id: str, include_budget: bool = True, indirect_rate: float = 0.0) -> dict:
        """Render the assembled one-page proposal as Markdown.

        Args:
            proposal_id: Proposal identifier.
            include_budget: Whether to include the budget table.
            indirect_rate: Indirect rate used for the budget table.

        Returns:
            Markdown, word count, and over_one_page flag.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": "ProposalNotFound", "message": "No proposal exists with that proposal_id."}
        # Auto-fill the problem statement and evidence base before checking readiness,
        # so linked-document citations can satisfy the Evidence Base section.
        problem = prop.sections.get("problem_statement", "").strip()
        if not problem:
            if prop.survey_id and prop.survey_id in self.config.surveys:
                problem = self._auto_problem_statement(prop.survey_id)
            else:
                problem = ""
        eb = prop.sections.get("evidence_base", "").strip()
        if not eb and prop.linked_doc_ids:
            eb = self._citation_text(prop.linked_doc_ids)
        if not prop.sections.get("intervention", "").strip():
            return {"error": "NotReady", "message": "Core proposal sections are incomplete."}
        if not prop.sections.get("evaluation", "").strip():
            return {"error": "NotReady", "message": "Core proposal sections are incomplete."}
        if not problem:
            return {"error": "NotReady", "message": "Core proposal sections are incomplete."}
        if not eb:
            return {"error": "NotReady", "message": "Core proposal sections are incomplete."}

        lines = []
        lines.append(f"# {prop.title}")
        lines.append(f"**Goal:** {prop.pilot_goal}")
        if prop.target_population:
            lines.append(f"**Target population:** {prop.target_population}")
        if prop.pilot_duration_months:
            lines.append(f"**Pilot duration:** {prop.pilot_duration_months} months")
        lines.append("")
        lines.append("## Problem / Needs")
        lines.append(problem)
        lines.append("")
        lines.append("## Intervention")
        lines.append(prop.sections.get("intervention", "").strip())
        lines.append("")
        lines.append("## Evidence Base")
        lines.append(eb)
        lines.append("")
        lines.append("## Evaluation")
        lines.append(prop.sections.get("evaluation", "").strip())
        lines.append("")
        if include_budget:
            lines.append("## Budget")
            bs = self.budget_summary(indirect_rate=indirect_rate, include_lines=True)
            lines.append(self._budget_table_md(bs))
            lines.append("")
        sus = prop.sections.get("sustainability", "").strip()
        if sus:
            lines.append("## Sustainability")
            lines.append(sus)
            lines.append("")
        bn = prop.sections.get("budget_narrative", "").strip()
        if bn and not include_budget:
            lines.append("## Budget Narrative")
            lines.append(bn)
            lines.append("")
        lines.append("## Next Steps")
        lines.append("1. Approve budget and leadership sponsorship. 2. Train peer-support champions. 3. Launch interventions on target units. 4. Re-administer the WellBQ at month 12 and report progress against the 12-month advancement plan.")
        markdown = "\n".join(lines).strip()
        word_count = len(markdown.split())
        return {
            "proposal_id": proposal_id,
            "title": prop.title,
            "word_count": word_count,
            "over_one_page": word_count > 650,
            "markdown": markdown,
        }

    @tool
    def submit_proposal(self, proposal_id: str) -> dict:
        """Finalize a ready proposal for submission.

        Args:
            proposal_id: Proposal identifier.

        Returns:
            Confirmation with the submitted status and timestamp.
        """
        prop = self.config.proposals.get(proposal_id)
        if prop is None:
            return {"error": "ProposalNotFound", "message": "No proposal exists with that proposal_id."}
        if prop.status == "submitted":
            return {"error": "AlreadySubmitted", "message": "The proposal has already been submitted."}
        if prop.status != "ready":
            return {"error": "NotReady", "message": "The proposal is not ready; core sections are incomplete."}
        self._tick(10)
        prop.status = "submitted"
        prop.submitted_at = self.config.current_time
        return {"proposal_id": proposal_id, "status": prop.status, "submitted_at": prop.submitted_at}


TOOL_CLASS = StaffWellBeingPilotWorkspace
