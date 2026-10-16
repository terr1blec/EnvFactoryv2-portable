# Phase synthesis workflow

```sh
python src/app/run_pipeline_ui.py
```

Open http://127.0.0.1:5012/pipeline/. `HOST` and `PORT` override the listener. The unified viewer uses the same blueprint.

Three tabs show the requested workflow:

- **Initial:** ecosystem and environment generation → Seed → task → grader → final state.
- **Intermediate:** previous final state → Advance → task → grader → final state.
- **Final:** previous final state → Advance → task → grader → final state → environment evolution.

ScenGen groups Plan and Seed side by side only in the initial phase. Intermediate and final phases show Advance alone in ScenGen, receiving the previous final state; Plan and Seed are absent from their diagrams and walkthroughs. Environment ready sits at the bottom of its lane, aligned with Grader qualified; its output feeds Seed. Seed and later Advance feed task construction directly, without an Opening world block.

A rejected Review or Backward verdict routes by defect owner: goal/check defects return to Design; wording, grounding or execution defects return to Propose. Forward rejection returns to Propose. Design has priority when both owners appear. Proposal repairs are bounded; exhaustion returns to Design, while infrastructure failures stop construction. Pass and Fail sit directly under the three reviewers in the QueryGen column. Pass leads to difficulty; Fail returns to Design or Propose. Clicking Fail shows its two owner choices. Reviewer inspection shows the applicable routes.

After the three QueryGen reviews, difficulty routes easy and medium candidates back through task evolution to Design. Hard candidates continue to acceptance and GradeGen. A numbered timeline and previous/next controls make the order explicit. Clicking an easy/medium branch and then Next follows the redesign path. Next phase opens the following phase view. Phase tabs support arrow keys, Home and End; URLs preserve phase and node, for example `/pipeline/?phase=intermediate#scengen/advance`.

This is the requested **workflow design**, not a claim that the current runtime implements this exact routing. Runtime generation code is unchanged. The current implementation assesses difficulty through the optional evolution path, rather than directly after the three reviews.

The node/edge model is `static/pipeline_agent_guide.json`, served at `/pipeline/api/pipeline`. There are no task-folder scans or model calls. Every block is labeled Agent, Host or Data with a consistent color. Execute and Validate are Host blocks; world states and admitted artifacts are Data. Click a block for Role, IN and OUT, with key/value lists explaining each input and output. Source details are omitted. Narrow screens retain a scrollable diagram.

```sh
python -m pytest -q tests/test_pipeline_viewer.py
node --check src/app/static/pipeline_viewer.js
```

Connectors use rounded orthogonal segments, shared review junctions and consistent arrowheads. Handoffs and repair paths use separate tracks; labels remain horizontal.

## Sites hosting

The hosted static copy lives in `sites/pipeline-ui/`, its own git repository (this repository ignores `sites/`), with its Sites identity in `.openai/hosting.json`. Keep that project ID when updating the deployment.

Regenerate the export from the repository root before publishing a new version through Sites:

```sh
python src/app/export_pipeline_ui.py sites/pipeline-ui/dist
```

The export preserves the `/pipeline/` path and phase/node URLs. It serves the model as a static JSON asset, so the hosted copy needs no Flask server. `dist/` contains only the viewer template, styles, script and curated pipeline model. Task artifacts and generation runtime code are excluded.


The Play/Pause control runs the main walkthrough at 3.6 seconds per step (1×) or 1.8 seconds (2×). Playback continues through Initial, Intermediate and Final phases, stops at the end, and offers Replay. Manual navigation, Escape, or hiding the tab pauses it. Autoplay replaces URL history entries, preserves keyboard focus, and uses smooth scrolling, panel fades and a moving connector highlight. Reduced-motion preferences suppress these animations.
