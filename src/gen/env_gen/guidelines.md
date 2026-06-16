# EnvGen

## Research and Draft Stage
- Research: This stage analyzes current tool-use environments and conduct deep research for next new environment. It supports two modes: Faithful and Complex
    * Faithful Mode prioritizes to reproduce real APIs. In this mode, the agent will firstly propose one to three research directions based on current environments and domains. Then, it shall search for authentic APIs sources, such as official documentations and APIs, and example usages. The goal of this mode is to have a faithful reproduction of the most suitable environment.
    * Complex Mode prioritizes to design environments with reasonable constraints and rules. In this mode, the agent will firstly search for various complex benchmarks or environments, including specific repo, puzzles, and examples. With these reference, the agent may still search for real APIs, then try to design environment with new constraints and rules. The designed constraints and rules can be difficult and complex, but should still be reasonable.
    - The research agent is expected to generate a comprehensive research report, including the analysis of existing environments, proposed research directions, authentic and valuable documentations, and insights and designs for new environment.
    - The `user_guidence` is a optional argument for the research agent. If the `user_guidence` existed, then the research should be based on this guidence for research directions.
- Draft: This stage reads the research report and write a structured sketch.
    * Sketch: The sketch should be a JSON including the following: 1) Environment name; 2) Environment description; 3) Domain name; 4) Entities; 5) Tools; 6) Design Guidelines.
    * Rubric: This are the requirements that the implemented code should strictly follow. If the `user_guidence` is provided, both the design guidelines and the requirements should include the related guidence (based on the research report). If the mode is complex, the requirments and guidelines should includes designed constraints and rules accordingly.

## Todo
1. Modify the modes to be only two modes, the guided mode is not need. It should be automatically enabled if user_guidence is not None
2. The prompts for the research agent should include: RESEARCH_AGENT_PROMPT_FAITHFUL, RESEARCH_AGENT_PROMPT_COMPLEX, RESEARCH_AGENT_USER_PROMPT this time.
3. The prompts for the draft agent should include: DRAFT_AGENT_PROMPT_FAITHFUL, DRAFT_AGENT_PROMPT_COMPLEX, DRAFT_AGENT_USER_PROMPT this time.
4. For the rubrics, the rubrics.py is not needed. The rubrics can be as simple as a markdown or pure text instead.