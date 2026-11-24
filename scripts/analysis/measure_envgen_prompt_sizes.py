"""p04 character counts from actual stage builders. No agent or model runs."""
import asyncio
import json
import statistics
from pathlib import Path
from types import SimpleNamespace

from src.gen.env_gen import EnvGen
from src.gen.env_gen.state import render_guidelines

ROOT = Path.cwd()

class Captured(Exception):
    pass

async def capture(stage, config, **fields):
    env = object.__new__(EnvGen)
    env.config = config
    env.revision_only = False
    env.research_agent = SimpleNamespace(name="ResearchAgent", clone=lambda **_: SimpleNamespace(name="ResearchAgent"))
    env.code_agent = SimpleNamespace(name="CodeAgent")
    context = SimpleNamespace(config=config, id="measure", offline_research=False,
                              prepared_source=None, code_path=ROOT / "unused.py", code="", **fields)
    captured = []
    async def run_stage(*args, build_prompt, **kwargs):
        captured.append(build_prompt())
        raise Captured
    env._run_stage = run_stage
    try:
        await getattr(EnvGen, stage).__wrapped__(env, context)
    except Captured:
        pass
    assert len(captured) == 1
    return captured[0]

async def main():
    config = SimpleNamespace(environment_config_path=ROOT / "configs/environment_config.json",
        sketch_folder=ROOT / "envs_new/sketches", environment_guidance=None,
        research_guidance=None, expected_name=None, model_family="Native", model_alias=lambda _: "offline")
    standalone = await capture("research", config)
    config.expected_name = "Example"
    member = await capture("research", config)
    names = sorted(json.loads(config.environment_config_path.read_text()))
    sizes = []
    for name in names:
        judge = json.loads((ROOT / f"envs_new/judges/{name}.json").read_text())
        sketch = judge.get("draft_sketch") or json.loads((ROOT / f"envs_new/sketches/{name}.json").read_text())
        report_path = ROOT / f"envs_new/research/{name}.md"
        prompt = await capture("code", config, sketch=sketch,
            research_report=report_path.read_text() if report_path.exists() else "",
            draft_guidelines=render_guidelines(judge.get("guidelines") or []))
        sizes.append(len(prompt))
    print(json.dumps({"unit": "characters, not tokens or measured cost", "saved_environments": len(names),
        "research_standalone": len(standalone), "research_member_no_extra_guidance": len(member),
        "code": {"median": statistics.median(sizes), "p90": sorted(sizes)[int(.9 * (len(sizes) - 1))],
                 "sum": sum(sizes), "max": max(sizes)}}, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
