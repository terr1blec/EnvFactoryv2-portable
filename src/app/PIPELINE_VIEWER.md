# Phase synthesis workflow

```sh
python src/app/run_pipeline_ui.py
```

Open http://127.0.0.1:5012/pipeline/. `HOST` and `PORT` override the listener. The unified viewer uses the same blueprint.

The task-independent diagram describes the current pipeline as of Oct 19, 2026. It never scans task folders or invokes generation models. Blocks are typed Agent, Host or Data; the inspector shows Role, IN and OUT as key/value lists.

## Phase sequence

- **Initial:** library preparation (ecosystem + EnvGen admission) → ScenGen Plan + Seed → task → grader → reference final state.
- **Intermediate:** previous reference final state → Advance → task → grader → final state.
- **Final:** the same phase construction, then EnvGen environment evolution over the finished batch.

Environment development is a prerequisite reused across production lifecycles, not a system build launched by Plan. ScenGen stays at the top, with Plan and Seed only in the initial diagram. Later diagrams show Advance; it moves clocks and makes recorded local edits. When a phase unlocks a new system, the boundary also seeds only that new system. No fresh Plan is made at the boundary. Environment ready stays aligned with Grader qualified.

## Review and task evolution

Design → Propose → fresh reference execution → parallel Review / Backward / Forward. Pass and Fail share the reviewer column. No-op labels reject an already-satisfied subgoal. Goal/check findings return to Design; request, grounding and execution findings return to Propose. Design takes priority for mixed owners. Repairs are bounded and infrastructure failures retain their classification.

Difficulty is structural, not a solver probe: work scores 0 for ≤5 calls or ≤6 substantive write values, otherwise 2 for ≥21 write values or 1. Three or more checks add one point. Scores ≤1 are easy, 2 medium and 3 hard.

Easy and medium tasks may evolve before GradeGen (`max_task_evolve`, default 1; 0 disables; `task_evolve_levels`, default easy/medium). Hard tasks continue directly. Evolution uses the same opening world:

1. Design proposes depth (a new check using prior work) or breadth (widen a named check).
2. The host builds the child through the same Propose, Execute and three reviews, using the parent plan as a starting point.
3. W3 requires more writes, more substantive write values, or at least two additional reference calls. One extra read alone does not pass. W2 replays the parent calls under the child request and uses one Backward verdict: unnamed checks pass and at least one named check fails. A disagreement retains the parent.
4. A passing child becomes the next round's parent. A kept parent ends evolution. No supported change, insufficient call headroom, failed construction, failed witness or error retains the reviewed parent.
5. GradeGen runs once on the final selection. A structural label is not measured learner difficulty; the reverse child-against-parent contract witness remains planned.

There is no independent solver or `verify_trials` stage in generation. The main walkthrough demonstrates one successful easy → child path; it is an illustration, not a trace or a claim that every task evolves. Clicking Hard or Parent kept shows the bypass routes. The child-to-difficulty arrow represents additional configured rounds; manual Next completes the illustrated round instead of looping forever.

## Grading and commit

Contrast → Implement → Audit → Validate. Qualification checks the executable contract, labeled reference/alternative/near-miss/no-op evidence, per-check agreement and negative coverage. Cases are structured JSON. Disagreements permit bounded implementation repair.

Qualification failure is separate from task validity. QueryGen still commits a reviewed reference and its grader status, and may advance from that reference state. The Unqualified → Commit route is diagnostic; it does not make an unqualified task a qualified training export.

## Environment evolution inside EnvGen

After each finished lifecycle, including failed batches, EnvGen critiques saved evidence against matching frozen sources. Production runs serialize publication across concurrent batches.

- Production enables **Repair**, **Extend**, and **Decompose**. Failure evidence permits repair or extend.
- A completed batch with every grader qualified permits decompose; recorded tool refusals can still permit repair or extend. Two rejected decompositions for the same frozen source in a run exhaust that action.
- **Clarify** and **Request** remain explicit offline opt-ins and are marked that way in the diagram. Requested systems are built and integrated separately via `run_envgen --requests`.
- **Unchanged** remains an explicit outcome.

Repair and extend require fail-before/pass-after regression evidence. Clarify is docstring-only. Extend may add read/write tools over existing state while preserving protected definitions. Decompose replaces embedded read data with related IDs and a resolver; every declared split must reconstruct the original records and fields exactly, including type, order, duplicates and ordered related-ID lists. Empty splits do not count as a demonstrated change. Read probes must preserve state.

Validation reuses EnvGen admission, scope/interface checks and saved-reference replay. Only a valid, non-stale candidate in publish mode changes code and metadata transactionally. Frozen tasks stay unchanged; future batches load the shared update. Proposed, would-publish, rejected, requested and unchanged outcomes remain distinct. Reconstruction does not prove semantic information necessity or learner benefit; broader bypass/preservation work in the Oct 17 plan is not represented as implemented.

## Interaction and hosting

The node/edge model is `static/pipeline_agent_guide.json`, served at `/pipeline/api/pipeline`. Phase tabs, node URLs, keyboard navigation and numbered steps are preserved. Connectors use rounded orthogonal paths; less common fallback/budget arrows appear when their endpoint is selected. Narrow screens keep the diagram horizontally scrollable.

Play/Pause traverses one accepted path at 3.6 seconds per step (1×) or 1.8 seconds (2×), continues through all three phases, then offers Replay. Manual navigation, Escape or hiding the tab pauses it. Playback preserves keyboard focus and replaces URL history entries. Reduced-motion preferences suppress scrolling and highlight animation.

```sh
python -m pytest -q tests/test_pipeline_viewer.py
node --check src/app/static/pipeline_viewer.js
```

The hosted static copy lives in `sites/pipeline-ui/`, a separate git repository ignored by this repository. Preserve its `.openai/hosting.json` project ID and audience. Regenerate before publishing through Sites:

```sh
python src/app/export_pipeline_ui.py sites/pipeline-ui/dist
```

The export preserves `/pipeline/` and phase/node URLs and replaces the model API with a static asset. Only the template, styles, script and curated model enter `dist/`; task artifacts and runtime code are excluded.
