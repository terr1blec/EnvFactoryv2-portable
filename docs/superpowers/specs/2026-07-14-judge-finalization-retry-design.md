# Judge Finalization And Retry Design

## Goal

Keep `max_tool_rounds=20` as the AgentJudgeTeacher inspection budget while
guaranteeing a verdict-only final response and preventing retry artifacts from
silently entering the verified SFT split.

## Judge Lifecycle

Only assistant responses that execute one or more tools consume a tool round.
After the final allowed tool response, QueryGen runs exactly one additional
AgentJudgeTeacher finalization inference. The finalizer uses the same teacher
model and session but exposes no tools and requires `<decision>` and `<evidence>`.
Its output is recorded as an assistant step and any tool-like text is not
executed.

## Retry Persistence

The existing retry decorator remains responsible for scheduling another model
attempt after parsing or runtime errors. AgentJudgeTeacher appends the retry
feedback and subsequent steps to the already recorded judge trajectory instead
of replacing it. Each attempt stores the number of retries that actually began
and the errors that caused them. Mutation status is accumulated across retries
so a later clean retry cannot hide an earlier judge-side write.

## SFT Eligibility

Complete retry trajectories remain in `judge_all_*` for debugging and possible
error-recovery training. They are excluded from `judge_verified_*`, even when the
final decision agrees with the Grade Function. For legacy samples without retry
metadata, the exporter detects the framework's `Error attempt: ... Please retry`
user message. Retry count and errors are exposed in SFT metadata and the viewer.

## Testing

Tests cover finalization after exactly the configured tool budget, preservation
of the original task and failed segment across a successful retry, explicit and
legacy retry detection, verified rejection, metadata export, and the existing
Judge/Grade/viewer behavior.
