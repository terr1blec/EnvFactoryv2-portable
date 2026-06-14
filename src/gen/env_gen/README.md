# Gen

## EnvGen
### Pipeline
This pipeline automatically constructs new tool-use environments based on authentic online sources and robust coding and testing stages.
- Research: Analyze current environments and conduct deep research for reliable and authentic sources. Generate a comprehensive research report. Support three different modes:
    - Manual: The user should provide `research_direction` to guide the agent
    - General: The agent should ground the research report fully based on real APIs
    - Complex: The agent uses the real APIs and documents as a reference and propose multiple rules & constraints to increase the complexity
- Draft: Based on the research report, generate a sketch for code implementation.

- DB_Code
- DB_Test

- Code
- Test

## QueryGen