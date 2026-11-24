# Query writing baseline

## Scope and result

The goal is to diversify query writing without changing task validity or grading requirements. This baseline measures the 134 saved queries in the historical `tasks_xhy` snapshot. It does not claim that the new generator improves that distribution. No generation or model calls were run.

The snapshot contains 113 batch folders and 247 observed planned phases. Only 134 phases have committed query text. All 134 contribute observed features, including unqualified grader drafts. There were no input parse issues. The other 113 planned phases do not contribute text features.

All four assigned writing dimensions are unknown for all 247 planned phases and all 134 committed phases. Historical queries do not receive guessed `length`, `form`, `organization`, or `protection` quota labels.

## Measured baseline

All query-presence counts below use 134 as their denominator. Numeric medians include zero counts. The p90 uses nearest rank, position `ceil(0.9 * n)` in ascending order.

| Observation | Minimum | Median | p90 | Maximum | Total |
|---|---:|---:|---:|---:|---:|
| Characters, including saved whitespace | 568 | 1,441.5 | 2,108 | 2,708 | 202,017 |
| Sentence segments | 3 | 7 | 11 | 26 | 1,033 |
| Negation term occurrences | 0 | 4 | 7 | 12 | 552 |
| Protection term occurrences | 0 | 2 | 4 | 6 | 219 |
| First-person indicators | 1 | 7 | 12 | 22 | 961 |
| Second-person indicators | 0 | 0 | 1 | 2 | 21 |

These are lexical measurements. Negation and protection occurrences are not counts of semantic clauses or constraints. Person indicators do not establish a narrator classification.

| Exact term or phrase | Queries with a match | Total occurrences |
|---|---:|---:|
| `don't` | 71 | 105 |
| `not` | 93 | 176 |
| `no` | 69 | 140 |
| `never` | 36 | 47 |
| `cannot` | 7 | 8 |
| `can't` | 29 | 33 |
| `won't` | 29 | 33 |
| `without` | 9 | 10 |
| Any counted negation term | 128 | 552 |
| `keep` | 27 | 30 |
| `stay` | 57 | 79 |
| `exactly as` | 83 | 107 |
| `unchanged` | 2 | 3 |
| `preserve` | 0 | 0 |
| Any counted protection term | 97 | 219 |

Observed list form is `none` for 131 queries and `bulleted` for 3. Those 3 queries contain 19 bullet items in total. No numbered or mixed lists were observed. Every query has at least one first-person indicator. Twenty queries contain a second-person indicator.

The fixed opening-boilerplate detector matches `please` in 3 queries. The other 131 match none of its prefixes. This does not establish that their openings are semantically diverse. Exact opening trigrams and their frequency distribution remain available in the JSON report.

The measurements establish a prose-heavy, first-person-indicator baseline with frequent explicit protection vocabulary. They do not establish semantic task diversity, independent task quality, or compliance with future assigned writing quotas. The earlier [12-task audit](</tmp/envfactoryv2-tasks-xhy-analysis/audit-findings.md>) found recurring record correction and protection themes, but its sample was purposive rather than random.

## Feature contract

The extractor is [query_writing.py](<../src/analysis/query_writing.py>). The report integration is [task_quality_report.py](<../src/analysis/task_quality_report.py>).

- `characters` is Python `len` of the saved text before normalization. It includes trailing newlines and other whitespace.
- Text normalization uses Unicode NFKC, case folding, and replacement of U+2019 with the ASCII apostrophe.
- Tokens match `\b[a-z]+(?:'[a-z]+)*\b`. Counts use exact tokens without stemming. Thus `keep` does not count `keepers`, `keeps`, `keep2`, or `keep_it`. `don't` and `don’t` both count. `do not` contributes one `not` occurrence.
- `exactly as` counts adjacent tokens. Punctuation between tokens does not interrupt adjacency. This is a lexical phrase detector.
- Sentence segments split on `[.!?]+(?:\s+|$)`. Only segments containing a letter or digit count. Abbreviations can overcount, and unpunctuated separate paragraphs can undercount.
- List markers must begin a line after optional whitespace. Bullets are `-`, `*`, `+`, or `•` followed by whitespace. Number markers are digits followed by `.` or `)` and whitespace. This does not classify inline lists or infer ticket and forwarded-message forms.
- First-person indicators are `i`, `me`, `my`, `mine`, `myself`, `we`, `us`, `our`, `ours`, `ourselves`, `i'm`, `i've`, `i'll`, `i'd`, `we're`, `we've`, `we'll`, and `we'd`.
- Second-person indicators are `you`, `your`, `yours`, `yourself`, `yourselves`, `you're`, `you've`, `you'll`, and `you'd`. Case folding can make names or abbreviations match pronouns. Counts remain indicators.
- Opening boilerplate is the first matching token prefix among `i need`, `i want`, `i would like`, `we need`, `we want`, `please`, `can you`, `could you`, `would you`, `your task`, `you are`, `as a`, and `as an`. The report also retains the first three tokens, or fewer for shorter queries.

The JSON report retains per-query observations at `lifecycles[].phases[].writing_features`. Aggregate distributions are under `query_writing.features_committed`. Every feature has its full frequency counts, observed count, unknown count, concentration, and entropy. Numeric features also have minimum, median, p90, maximum, and sum.

Assigned labels are separate under `query_writing.labels.planned` and `query_writing.labels.committed`. The report reads merged phase metadata from the saved plan and lifecycle ladder. For committed phases only, `construction.writing_style` is a fallback when the phase has no `writing_style` field. A present phase field wins, even if incomplete or invalid. Invalid values remain unknown rather than borrowing conflicting construction labels. These labels record assigned quotas, not independently observed styles.

## Reproduction and safety

Run from the repository root. The interpreter used for this run was Python 3.12.10 at `/tmp/envfactory-offline-3f2ea370a8c8/bin/python`. The report uses the standard library and also runs with site packages disabled.

```bash
PY=/tmp/envfactory-offline-3f2ea370a8c8/bin/python
POLICY='(version 1) (allow default) (deny network*) (deny file-write* (subpath "/private/tmp/tasks_xhy"))'
PYTHONDONTWRITEBYTECODE=1 /usr/bin/sandbox-exec -p "$POLICY" "$PY" -S \
  scripts/analysis/task_quality_report.py /tmp/tasks_xhy \
  --json-output /tmp/query-writing-baseline-repeat.json \
  --markdown-output /tmp/query-writing-baseline-repeat.md
"$PY" -m pytest -q tests/test_query_writing_report.py tests/test_task_quality_report.py
```

The report reads saved JSON and text and statically parses environment source where existing coverage metrics require it. It never imports or executes task, environment, reference, or reward code. The repeated run denied network access and all writes under the resolved input root. JSON and Markdown outputs were byte-identical across two report runs.

All 134 saved query files also matched their SHA256 entries in the earlier audit's [input manifest](</tmp/envfactoryv2-tasks-xhy-analysis/local-sha256.tsv>). The query-only manifest fingerprint is `890f413bdcfb0702502b2319366588d8e0c29987f52ee779539d29b88c045e3a`.

To reproduce that fingerprint, sort the 134 query paths relative to the input root. For each path, construct `{"path": relative_posix_path, "sha256": sha256(raw_file_bytes).hexdigest()}`. Serialize the resulting list with `json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(',', ':'))`, encode as UTF-8, then compute SHA256. The fingerprint covers query bytes and relative paths, not the whole task snapshot.

The tests cover historical missing labels, supported and invalid labels, plan and committed denominators, phase precedence and construction fallback, merged plan metadata, missing committed text, exact term matching, Unicode apostrophes, list markers, sentence heuristics, and generator vocabulary agreement. Synthetic reward source raises if executed. Real task text and generated reward code are not added to the repository.
