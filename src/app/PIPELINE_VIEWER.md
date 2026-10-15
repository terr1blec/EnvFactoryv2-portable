# Pipeline walkthrough

Run the standalone viewer without the training/data viewer dependencies:

```sh
TASK_ROOT=/path/to/ToolAgent/task python src/app/run_pipeline_ui.py
```

Open http://127.0.0.1:5012/pipeline/. `PORT` selects another port; `HOST` defaults to
loopback. The existing hpc3 service uses `/data/user/mxubh/ToolAgent/task` on port
5012. The unified `viewer.py` app also registers `/pipeline/`.

Filter task folders in the sidebar, select a lifecycle phase, and hover or click
an available node. URLs preserve the root, task, phase, and selected output.
The diagram shows concurrent judges, the grading/probe branch, optional
assessment, and the transition to the next phase. Previous/next output buttons
walk the saved outputs in execution order.

Use **Has component** to list tasks with saved EnvGen, ScenGen, QueryGen,
GradeGen, or EnvEvo outputs. This combines with the folder search and is saved
in the URL (`?component=envevo`). EnvGen means frozen source availability;
EnvEvo includes saved outcomes such as unchanged or rejected, and excludes
disabled runs. The folder filter does not expand component details. Click one of the five overview
cards to show only that component’s agents and outputs; click it again to collapse.
Phase changes preserve this selection. Previous/next output stays within the
selected component. Links preserve the selected card using `?stage=querygen`;
existing `node=querygen.propose` links also open the matching component.

The sidebar keeps filters and artifact settings visible while the task list scrolls.
Folder names, dated run suffixes, run outcomes, and phase counts have separate
visual treatments. Folder search highlights matching text; Clear search and
Reset filters restore the list without changing the artifact root.

Open the single **Agent panel** button beside the sidebar filters to browse the
pipeline reference. Choose a component from the segmented tabs, then an agent or host step from the
custom picker. Component colors, agent kinds, and a checked selection aid scanning.
Both controls support arrow keys; the agent picker also supports typing a name
prefix, Home/End, and Escape. The panel
works without a selected task or any saved output, and its selectors never change
the task, phase, component diagram, or output selection underneath. It remembers
the last browsed agent per component and the active guide tab. Escape, the close
button, or the backdrop returns to the same UI. Guide content is fetched once, on
first open, from `static/pipeline_agent_guide.json`; it summarizes current source
rather than claiming to reproduce each historical run’s exact implementation.

Execute's saved public trajectory has three views: readable call/response cards,
a compact call sequence, and formatted JSON. Arguments and returned values are
separate; large nested values and responses expand on demand. Propose uses the
same presentation for its proposed calls, without inventing execution results.

The guide’s **Output fields** tab documents field names, types, presence rules,
allowed values, save locations, and an illustrative JSON/report shape for each
agent or host step. It distinguishes authored responses, persisted host records,
and viewer aliases. Examples use placeholders and are not selected-run evidence;
contract notes cover conditional, error, and historical compatibility branches.

The first request loads a compact diagram summary; selecting a node loads only
that node's output. Bookmarked tasks load independently of the folder catalog.
Small catalog headers and output details have bounded caches checked against
file signatures, and Refresh revalidates the saved artifacts. JSON responses
support compression and conditional requests in the standalone viewer as well
as the unified app.

The viewer reads saved JSON, requests, reward-file metadata, and environment
source signatures. It does not execute environment/reward code or parse agent
transcripts. Frozen environments are reused inputs; their presence does not
establish that EnvGen agents ran in the selected lifecycle. Missing outputs
remain disabled. A saved interrupted candidate is labeled as an uncommitted
attempt. Task validity, grader qualification, and whole-run status are separate.

Regression checks:

```sh
python -m pytest -q tests/test_pipeline_viewer.py
```
