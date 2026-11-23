import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { analyze, gradeFailureAnalysis, mergeModels, normalizeFile, parseMarkdown, passAtK, safeSession } from './evaluation-model.mjs';

const snapshot = JSON.parse(readFileSync(new URL('../../data.json', import.meta.url)));
const files = snapshot.queries.evaluation.rows.map(row => JSON.parse(row.payload));
const allModels = mergeModels(files);
const models = allModels.filter(model => model.id !== 'ds4_flash');
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test('real Grade inputs reproduce report, complete distributions, and paired coverage', () => {
  const a = analyze(models);
  assert.equal(a.common, 127); assert.equal(a.planned, 128);
  assert.deepEqual(a.excluded.map(t => t.id), ['task-0083']);
  close(a.models[0].stats.meanSuccesses, 476 / 127); close(a.models[1].stats.meanSuccesses, 378 / 127);
  close(a.models[0].stats.meanReward, 0.6397309711286089); close(a.models[1].stats.meanReward, 0.5536745406824147);
  close(a.curve[0].m0Rate, 476 / 1016); close(a.curve[7].m0Rate, 84 / 127); close(a.curve[7].m1Rate, 78 / 127);
  assert.deepEqual(a.histogram.map(r => r.m0), [43, 7, 9, 4, 6, 6, 9, 13, 30]);
  assert.deepEqual(a.paired.map(r => r.tasks), [70, 14, 8, 35]);
  assert.deepEqual(a.models.map(m => m.status.unresolved), [7, 4]);
});

test('three-model snapshot uses 119 shared tasks and preserves the 23 DeepSeek losses', () => {
  const a = analyze(allModels);
  assert.equal(a.models.length, 3); assert.equal(a.common, 119); assert.equal(a.planned, 128);
  assert.equal(a.excluded.length, 9);
  assert.ok(a.excluded.every(row => row.reason === 'Incomplete judgments'));
  const ds = a.models.find(model => model.id === 'ds4_flash');
  close(ds.stats.meanSuccesses, 574 / 119); close(ds.stats.meanReward, 717.2333333333333 / 952);
  close(ds.stats.passRate, 98 / 119); assert.equal(ds.status.unresolved, 23);
  assert.deepEqual(a.models.map(m => m.stats.successes), [466, 373, 574]);
  assert.deepEqual(a.histogram.map(row => row.m2), [21, 11, 9, 5, 4, 5, 5, 13, 46]);
});

test('tool-call means use all 952 common samples and remain aligned across tables and sources', () => {
  const a = analyze(allModels), totals = [15861, 17461, 18788];
  a.models.forEach((model, index) => {
    close(model.stats.meanToolCalls, totals[index] / 952);
    const sources = a.sourceRows.filter(row => row.model === model.label && row.includedInComparison);
    assert.equal(sources.reduce((sum, row) => sum + row.toolCallSamples, 0), 952);
    assert.equal(sources.reduce((sum, row) => sum + row.toolCallSum, 0), totals[index]);
    const groups = a.difficultyTable.filter(row => row.model === model.label);
    close(groups.reduce((sum, row) => sum + row.meanToolCalls * row.samples, 0), totals[index]);
    close(a.taskRows.find(row => row.key === model.rows[0].key)[`${model.field}ToolCalls`], model.rows[0].samples.reduce((sum, sample) => sum + sample.num_tool_calls, 0) / 8);
  });
  const medium = analyze(allModels, 'grade', 'medium');
  medium.models.forEach(model => close(model.stats.meanToolCalls, a.difficultyTable.find(row => row.model === model.label && row.difficulty === 'medium').meanToolCalls));
  const failed = gradeFailureAnalysis(a);
  failed.models.forEach((model, index) => close(model.meanToolCalls, [8576 / 486, 11565 / 579, 7571 / 378][index]));
});

test('zero tool calls count, missing counts stay unavailable, and rejected counts are not added', () => {
  const file = structuredClone(files[0]); file.data.tasks = file.data.tasks.slice(0, 1);
  for (const sample of file.data.tasks[0].samples) { sample.num_tool_calls = 0; sample.num_rejected_calls = 99; sample.judgments.grade.verdict.success = true; }
  let a = analyze(normalizeFile(file));
  assert.equal(a.models[0].stats.meanToolCalls, 0);
  file.data.tasks[0].samples[0].num_tool_calls = 8;
  file.data.tasks[0].samples[0].judgments.grade.verdict.success = false;
  a = analyze(normalizeFile(file));
  assert.equal(a.models[0].stats.meanToolCalls, 1);
  assert.equal(gradeFailureAnalysis(a).models[0].meanToolCalls, 8);
  delete file.data.tasks[0].samples[0].num_tool_calls;
  a = analyze(normalizeFile(file));
  assert.equal(a.common, 1); assert.equal(a.models[0].stats.meanToolCalls, null);
  assert.equal(a.taskRows[0].m0ToolCalls, null);
  assert.equal(gradeFailureAnalysis(a).models[0].meanToolCalls, null);
});

test('reference calls share the 119-task cohort across summary, difficulty, and per-task tables', () => {
  const a = analyze(allModels);
  for (const model of a.models) {
    close(model.stats.meanReferenceCalls, 998 / 119);
    close(analyze(allModels, 'grade', 'medium').models.find(m => m.id === model.id).stats.meanReferenceCalls, 148 / 17);
    const groups = a.difficultyTable.filter(row => row.model === model.label);
    close(groups.reduce((sum, row) => sum + row.meanReferenceCalls * row.tasks, 0), 998);
    assert.equal(a.sourceRows.filter(row => row.model === model.label && row.includedInComparison).reduce((sum, row) => sum + row.referenceCalls, 0), 998);
  }
  assert.equal(a.taskRows.find(row => row.task === 'task-0000').referenceCalls, 6);
  assert.equal(a.taskRows.filter(row => row.included).reduce((sum, row) => sum + row.referenceCalls, 0), 998);
});

test('reference metadata preserves zero and leaves missing or conflicting values unavailable', () => {
  const file = structuredClone(files[0]); file.data.tasks = file.data.tasks.slice(0, 1);
  file.data.tasks[0].difficulty.reference_calls = 0;
  assert.equal(analyze(normalizeFile(file)).models[0].stats.meanReferenceCalls, 0);
  delete file.data.tasks[0].difficulty.reference_calls;
  const missing = analyze(normalizeFile(file));
  assert.equal(missing.models[0].stats.meanReferenceCalls, null); assert.equal(missing.taskRows[0].referenceCalls, null);
  const changed = structuredClone(files);
  changed[1].data.tasks[0].difficulty.reference_calls = 7;
  assert.equal(analyze(mergeModels(changed)).taskRows.find(row => row.task === 'task-0000').referenceCalls, null);
});

test('difficulty filters use the same population in metrics, curves, sources and details', () => {
  const a = analyze(models, 'grade', 'medium');
  assert.equal(a.common, 18); assert.equal(a.taskRows.length, 18);
  assert.ok(a.sourceRows.every(r => r.difficulty === 'medium'));
  close(a.models[0].stats.passRate, 7 / 18); close(a.models[1].stats.passRate, 8 / 18);
  close(a.curve[7].m1Rate, a.models[1].stats.passRate);
});

test('failure analysis reproduces all three models and retains the full-reward max_turns failure', () => {
  const a = analyze(allModels), f = gradeFailureAnalysis(a);
  assert.equal(f.available, true);
  assert.deepEqual(f.models.map(m => m.samples), [952, 952, 952]);
  assert.deepEqual(f.models.map(m => m.failed), [486, 579, 378]);
  assert.deepEqual(f.models.map(m => m.mean.toFixed(4)), ['0.3215', '0.2934', '0.3789']);
  assert.deepEqual(f.models.map(m => m.median.toFixed(4)), ['0.3333', '0.2500', '0.5000']);
  assert.deepEqual(f.models.map(m => m.partial), [268, 300, 241]);
  assert.deepEqual(f.models.map(m => m.partialMean.toFixed(4)), ['0.5831', '0.5630', '0.5943']);
  assert.deepEqual(f.models.map(m => m.bins.map(b => b.count)), [[218, 53, 142, 73, 0, 0], [278, 64, 167, 69, 1, 0], [137, 37, 141, 63, 0, 0]]);
  for (const model of f.models) {
    close(model.bins.reduce((total, bin) => total + bin.share, 0), 1);
    assert.equal(model.failed, model.samples - a.models.find(m => m.id === model.id).stats.successes);
  }
  assert.equal(f.sourceRows.length, 1443);
  assert.ok(f.sourceRows.every(row => row.success === false && !a.excluded.some(task => task.key === row.taskKey)));
  const fullReward = f.sourceRows.filter(row => row.reward === 1);
  assert.equal(fullReward.length, 1); assert.equal(fullReward[0].model, 'Qwen3.5-4B');
  assert.equal(fullReward[0].terminationReason, 'max_turns');
});

test('failure analysis follows the filtered cohort and keeps empty means unavailable', () => {
  const a = analyze(allModels, 'grade', 'medium'), f = gradeFailureAnalysis(a);
  assert.ok(f.sourceRows.every(row => row.difficulty === 'medium'));
  for (const model of f.models) {
    const source = a.models.find(m => m.id === model.id);
    assert.equal(model.samples, a.common * 8);
    assert.equal(model.failed, source.stats.samples - source.stats.successes);
  }
  const file = structuredClone(files[0]); file.data.tasks = file.data.tasks.slice(0, 1);
  for (const sample of file.data.tasks[0].samples) sample.judgments.grade.verdict.success = true;
  const successful = gradeFailureAnalysis(analyze(normalizeFile(file))).models[0];
  assert.equal(successful.failed, 0); assert.equal(successful.mean, null); assert.equal(successful.median, null);
  assert.equal(successful.partialMean, null); assert.ok(successful.bins.every(bin => bin.share === null));
  file.data.tasks[0].samples[0].judgments.grade.verdict.success = false;
  delete file.data.tasks[0].samples[0].judgments.grade.grade_report.reward;
  const missing = gradeFailureAnalysis(analyze(normalizeFile(file))).models[0];
  assert.equal(missing.failed, 1); assert.equal(missing.mean, null); assert.equal(missing.bins[5].count, 1);
});

test('stale, missing and task-issue judgments stay unresolved rather than becoming failures', () => {
  const f = structuredClone(files[0]);
  f.data.tasks = f.data.tasks.slice(0, 1);
  f.data.tasks[0].samples[0].judgments.grade.applies_to_current_attempt = false;
  assert.equal(analyze(normalizeFile(f)).common, 0);
  assert.equal(analyze(normalizeFile(f)).models[0].status.unresolved, 1);
  delete f.data.tasks[0].samples[1].judgments.grade;
  f.data.tasks[0].samples[2].judgments.grade.verdict.task_issues = ['invalid task'];
  assert.equal(analyze(normalizeFile(f)).models[0].status.unresolved, 3);
});

test('matching uses source IDs and excludes conflicting queries; grading modes are independent', () => {
  const a = structuredClone(files[0]), b = structuredClone(files[1]);
  a.data.tasks = a.data.tasks.slice(0, 1); b.data.tasks = b.data.tasks.slice(0, 1);
  b.data.tasks[0].id = 'different-display-id';
  assert.equal(analyze(mergeModels([a, b])).common, 1);
  b.data.tasks[0].query = 'A different task';
  assert.equal(analyze(mergeModels([a, b])).excluded[0].reason, 'Query mismatch');
  for (const sample of a.data.tasks[0].samples) sample.judgments.llm = { status: 'complete', applies_to_current_attempt: true, verdict: { success: false, task_issues: [] } };
  assert.equal(analyze(mergeModels([a]), 'llm').models[0].stats.passRate, 0);
  assert.equal(analyze(mergeModels([a]), 'grade').models[0].stats.passRate, 1);
});

test('summary-only Markdown supports charts without inventing per-task samples', () => {
  const text = `| Metric | Qwen3.5-35B-A3B | Qwen3.5-4B | DeepSeek-V4-Flash |
| --- | --- | --- | --- |
| Mean Strict Success Count (out of 8) | 4 | 2 | 8 |
| Mean Grade Reward | 0.5 | 0.25 | 1 |
| pass@8 | 50% (1/2) | 50% (1/2) | 100% (2/2) |

| Strict Successes (out of 8) | Tasks: 35B-A3B | Tasks: 4B | Tasks: DeepSeek-V4-Flash |
| --- | --- | --- | --- |
| 0 | 1 | 1 | 0 |
| 4 | 0 | 1 | 0 |
| 8 | 1 | 0 | 2 |

| Difficulty | Tasks | Model | Mean Strict Success Count (out of 8) | Mean Grade Reward | pass@8 |
| --- | --- | --- | --- | --- | --- |
| easy | 1 | Qwen3.5-35B-A3B | 0 | 0 | 0% |
| easy | 1 | Qwen3.5-4B | 0 | 0 | 0% |
| easy | 1 | DeepSeek-V4-Flash | 8 | 1 | 100% |
| medium | 1 | Qwen3.5-35B-A3B | 8 | 1 | 100% |
| medium | 1 | Qwen3.5-4B | 4 | 0.5 | 100% |
| medium | 1 | DeepSeek-V4-Flash | 8 | 1 | 100% |
`;
  const a = analyze(parseMarkdown(text, 'report.md'));
  assert.equal(a.common, 2); assert.equal(a.taskRows.length, 0); assert.equal(a.summaryOnly, true);
  assert.equal(gradeFailureAnalysis(a).available, false);
  assert.ok(a.models.every(model => model.stats.meanToolCalls === null));
  assert.ok(a.difficultyTable.every(row => row.meanToolCalls === null));
  assert.ok(a.models.every(model => model.stats.meanReferenceCalls === null));
  assert.ok(a.difficultyTable.every(row => row.meanReferenceCalls === null));
  close(a.models[0].stats.meanSuccesses, 4); close(a.curve[7].m1Rate, 0.5);
  close(a.models[2].stats.meanSuccesses, 8); close(a.curve[7].m2Rate, 1);
  assert.equal(a.difficultyRows.length, 2); assert.equal(a.paired.length, 0);
  const medium = analyze(parseMarkdown(text, 'report.md'), 'grade', 'medium');
  assert.equal(medium.common, 1); assert.equal(medium.curve.length, 0);
  const mixed = mergeModels([...files, { name: 'report.md', kind: 'markdown', text }]);
  assert.equal(mixed.length, 3); assert.equal(analyze(mixed).summaryOnly, false);
  close(analyze(mixed).models[0].stats.meanReward, 0.6536414565826331);
  assert.equal(a.reportedDeltas, null);
  const pendingLlm = analyze(parseMarkdown(text, 'report.md'), 'llm');
  assert.equal(pendingLlm.common, 0); assert.equal(pendingLlm.curve.length, 0);
  assert.ok(pendingLlm.models.every(m => m.stats.passRate === null));
});

test('Markdown imports display tool-call means only when explicitly present', () => {
  const text = `| Metric | Example |
| --- | --- |
| Mean Strict Success Count (out of 8) | 4 |
| Mean Tool Calls / Rollout | 16.25 |
| Mean Reference Calls / Task | 8 |
| Mean Grade Reward | 0.6 |
| pass@8 | 100% (2/2) |

| Difficulty | Tasks | Model | Mean Strict Success Count (out of 8) | Mean Grade Reward | pass@8 | Mean Tool Calls / Rollout | Mean Reference Calls / Task |
| --- | --- | --- | --- | --- | --- | --- | --- |
| medium | 1 | Example | 4 | 0.6 | 100% | 9.5 | 10 |
`;
  const parsed = parseMarkdown(text, 'tool-calls.md');
  assert.equal(analyze(parsed).models[0].stats.meanToolCalls, 16.25);
  assert.equal(analyze(parsed, 'grade', 'medium').models[0].stats.meanToolCalls, 9.5);
  assert.equal(analyze(parsed).models[0].stats.meanReferenceCalls, 8);
  assert.equal(analyze(parsed, 'grade', 'medium').models[0].stats.meanReferenceCalls, 10);
});

test('session projection keeps judging evidence and drops raw states and trajectories', () => {
  const a = structuredClone(files[0]);
  a.data.tasks[0].initial_state = { private: 'large state' };
  a.data.tasks[0].samples[0].trajectory = [{ turn: 1 }];
  const session = safeSession([a], { difficulty: 'hard' });
  assert.equal(session.controls.difficulty, 'hard');
  assert.equal(session.files[0].data.tasks[0].initial_state, undefined);
  assert.equal(session.files[0].data.tasks[0].samples[0].trajectory, undefined);
  assert.deepEqual(analyze(mergeModels(session.files)).models[0].stats, analyze(mergeModels([a])).models[0].stats);
});

test('pass@k boundary cases preserve zero, certainty and invalid budgets', () => {
  assert.equal(passAtK(8, 0, 8), 0); assert.equal(passAtK(8, 1, 8), 1);
  assert.equal(passAtK(8, 8, 1), 1); close(passAtK(8, 3, 1), 3 / 8);
  assert.equal(passAtK(8, 3, 9), null);
});

test('absent LLM judgments remain unavailable, never inherit GradeGen results', () => {
  const llm = analyze(models, 'llm');
  assert.equal(llm.common, 0); assert.deepEqual(llm.curve, []);
  assert.ok(llm.models.every(m => m.stats.passRate === null && m.stats.attemptRate === null));
});
