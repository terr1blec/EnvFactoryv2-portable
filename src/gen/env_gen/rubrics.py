"""Baseline ("basic") rubrics applied during the rubric-review step.

These are the default requirements every generated environment is judged against,
in addition to the draft-stage rubric. The split mirrors the two test phases:

- ``BASIC_DB_RUBRICS``  -> judged against the schema (Section 1) in DBReviewing.
- ``BASIC_CODE_RUBRICS`` -> judged against the code (Section 2 + schema) in
  Reviewing, together with the draft-stage rubric (``context.extra_info["rubric"]``).

The draft-stage rubric applies to the CODE only, never the schema.

Each entry is one concrete, verifiable requirement string (same style as a
draft-stage rubric item). An empty list means "no basic rubric yet" — the
corresponding rubric-review step is skipped until items are added here.

TODO(you): fill these lists with the baseline requirements you want enforced.
Examples (commented out) are shown for reference only.
"""

# Judged against the database schema (Section 1).
BASIC_DB_RUBRICS: list[str] = [
    # "Every field of the top-level Scenario model has a default so it is "
    # "constructible from an empty config (ScenarioModel()).",
    # "No field uses datetime.now()/real-clock defaults; time is a string field.",
    # "Reference/lookup tables ship 10-20 realistic default entries.",
]

# Judged against the environment code (Section 2 + schema), alongside the
# draft-stage rubric.
BASIC_CODE_RUBRICS: list[str] = [
    # "All environment state lives in self.config; no state is spread across "
    # "other instance attributes.",
    # "Tool methods read and mutate state through self.config, never hardcoded "
    # "values.",
    # "Tool methods let exceptions propagate; they do not wrap logic in "
    # "try/except.",
]
