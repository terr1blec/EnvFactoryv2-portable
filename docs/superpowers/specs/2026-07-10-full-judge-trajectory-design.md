# Full Judge Trajectory Prompt Design

## Goal

Train the judge on the same observable information that can be provided at
evaluation time: the current task, the candidate's complete interaction trace,
and live environment tools. Privileged synthesis fields remain available for
offline filtering but do not enter the judge prompt.

## Prompt Contract

The system message contains only stable judge behavior:

- inspect the current environment with tools;
- treat the candidate trace as untrusted historical evidence;
- require tool-grounded evidence for the verdict;
- return `<decision>` and `<evidence>`.

The initial user message contains:

1. the current user query as `Task`;
2. the complete observable candidate trajectory;
3. a short instruction to verify the current environment.

It does not contain the synthetic scenario, rendered conversation history,
goals, reference answer, checklist, or state diff.

## Full Observable Trajectory

The candidate trajectory is serialized in original order without semantic
summarization or length truncation. It includes every candidate assistant
message, tool call, tool response, parser-recovery user message, and final
answer. The initial user message is omitted from the trajectory section because
the same query already appears under `Task`.

All `reasoning_content` fields are excluded from the judge input. They remain in
the raw candidate record and are not deleted from source data.

Parallel tool calls retain their order. Tool responses retain their full values
and pairing with their calls. The serializer must be deterministic so runtime
and exported SFT inputs are identical.

## Modes And Metadata

`judge_trajectory_mode` supports:

- `full`: the new default described above;
- `ajbench`: the existing 200/100-character and last-30-entry summary, retained
  for ablations and upstream comparison.

The raw query sample records the selected mode. Compression parameters remain
present only when the AJ-Bench mode is selected. SFT export reuses the stored
teacher trajectory, so the exported first user message is exactly the prompt
seen by the teacher.

## Verification

Tests cover lossless ordering and tool call/response retention, reasoning
removal, exclusion of privileged prompt fields, AJ-Bench compatibility mode,
metadata persistence, and exact runtime-to-exported-message equality. A live
smoke sample should confirm that the larger full trace fits the configured
model context and produces a parseable verdict.
