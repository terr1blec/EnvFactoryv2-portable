// The viewer consumes saved judgments only; it never runs a model or a grader.
export const COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)'];
export const percent = value => value == null ? '—' : `${(value * 100).toFixed(2)}%`;
export const number = (value, digits = 2) => value == null ? '—' : Number(value).toFixed(digits);
const clean = value => String(value ?? '').replace(/\*\*/g, '').replace(/`/g, '').trim();
const basename = value => String(value ?? '').split(/[\\/]/).pop();
const sum = values => values.reduce((a, b) => a + b, 0);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const toolCalls = sample => sample?.status === 'complete' && Number.isInteger(sample.num_tool_calls) && sample.num_tool_calls >= 0 ? sample.num_tool_calls : null;

export function passAtK(n, c, k) {
  if (!Number.isInteger(n) || !Number.isInteger(c) || k < 1 || k > n || c < 0 || c > n) return null;
  if (n - c < k) return 1;
  let failure = 1;
  for (let i = 0; i < k; i++) failure *= (n - c - i) / (n - i);
  return 1 - failure;
}

function taskKey(task) {
  const source = task.source ?? {};
  return source.dataset_id ?? (source.rl_jsonl != null && source.row != null
    ? `${basename(source.rl_jsonl)}:${source.row}` : task.id);
}

export function compactResults(data) {
  if (!Array.isArray(data.tasks) || !Array.isArray(data.settings?.solvers)) throw new Error('请选择 ToolAgent Evaluation 的 results.json 或 report.json。');
  return { format: 'evalsystem-report', version: 1, updated_at: data.updated_at,
    task_count: data.task_count, planned_rollouts: data.planned_rollouts,
    settings: Object.fromEntries(['solvers', 'runtime', 'judge_modes'].filter(k => data.settings[k] != null).map(k => [k, data.settings[k]])),
    tasks: data.tasks.map(task => ({ ...Object.fromEntries(['id', 'source', 'query', 'envs', 'difficulty'].map(k => [k, task[k]])),
      samples: (task.samples ?? []).map(sample => Object.fromEntries(['solver', 'sample_index', 'status', 'termination_reason', 'usage',
        'num_tool_calls', 'num_rejected_calls', 'elapsed_seconds', 'error', 'judgments'].filter(k => sample[k] != null).map(k => [k, sample[k]]))) })) };
}

export function normalizeFile(file) {
  if (file.kind === 'markdown') return parseMarkdown(file.text, file.name);
  const data = file.data;
  if (!Array.isArray(data?.tasks) || !Array.isArray(data.settings?.solvers)) throw new Error(`${file.name}：不是受支持的 ToolAgent Evaluation 结果文件。`);
  if (data.format === 'evalsystem-report' && data.version !== 1) throw new Error(`${file.name}：不支持 report.json version ${data.version}。`);
  return data.settings.solvers.map(solver => {
    const n = solver.n_samples ?? data.settings.sampling?.n_samples ?? Math.max(1, ...data.tasks.map(t => (t.samples ?? []).filter(s => s.solver === solver.name).length));
    if (!Number.isInteger(n) || n < 1) throw new Error(`${file.name}：采样次数无效。`);
    const tasks = data.tasks.map(task => ({ key: taskKey(task), id: task.id, query: task.query ?? '', envs: task.envs ?? [], source: task.source,
      referenceCalls: Number.isInteger(task.difficulty?.reference_calls) && task.difficulty.reference_calls >= 0 ? task.difficulty.reference_calls : null,
      difficulty: task.difficulty?.level ?? 'unknown', n, samples: (task.samples ?? []).filter(s => s.solver === solver.name) }));
    if (new Set(tasks.map(t => t.key)).size !== tasks.length) throw new Error(`${file.name}：存在重复任务来源 ID，无法配对比较。`);
    return { id: solver.name, label: basename(solver.model) || solver.name, n, tasks,
      sourceFile: file.name, updatedAt: data.updated_at, settings: data.settings, kind: 'tasks' };
  });
}

export function validJudgment(sample, mode) {
  const judge = sample?.judgments?.[mode];
  return sample?.status === 'complete' && judge?.status === 'complete' && judge.applies_to_current_attempt !== false
    && judge.verdict && typeof judge.verdict.success === 'boolean' && !(judge.verdict.task_issues?.length)
    && !judge.error && !judge.grade_report?.error;
}

export function taskStats(task, mode) {
  const samples = new Map(task.samples.map(s => [s.sample_index, s]));
  let valid = 0, successes = 0, rewardCount = 0, rewardSum = 0, toolCallCount = 0, toolCallSum = 0;
  const status = { passed: 0, failed: 0, unresolved: 0 };
  for (let i = 0; i < task.n; i++) {
    const sample = samples.get(i);
    if (validJudgment(sample, mode)) { valid++; if (sample.judgments[mode].verdict.success) { successes++; status.passed++; } else status.failed++; }
    else status.unresolved++;
    const reward = sample?.judgments?.grade?.grade_report?.reward;
    if (validJudgment(sample, 'grade') && finite(reward)) { rewardCount++; rewardSum += reward; }
    const calls = toolCalls(sample);
    if (calls != null) { toolCallCount++; toolCallSum += calls; }
  }
  return { ...task, valid, successes, rewardCount, rewardSum, meanReward: rewardCount === task.n ? rewardSum / task.n : null,
    toolCallCount, toolCallSum, meanToolCalls: toolCallCount === task.n ? toolCallSum / task.n : null,
    complete: valid === task.n, status };
}

function metrics(rows) {
  const count = rows.length, samples = sum(rows.map(r => r.n)), successes = sum(rows.map(r => r.successes));
  return { tasks: count, samples, successes, meanSuccesses: count ? successes / count : null,
    meanReward: count && rows.every(r => r.rewardCount === r.n) ? sum(rows.map(r => r.rewardSum)) / samples : null,
    meanToolCalls: count && rows.every(r => r.toolCallCount === r.n) ? sum(rows.map(r => r.toolCallSum)) / samples : null,
    meanReferenceCalls: count && rows.every(r => r.referenceCalls != null) ? sum(rows.map(r => r.referenceCalls)) / count : null,
    attemptRate: samples ? successes / samples : null, solved: rows.filter(r => r.successes > 0).length,
    passRate: count ? rows.filter(r => r.successes > 0).length / count : null };
}

// Use the same common tasks and planned sample indices as the GradeGen comparison.
// A full reward can still be a strict failure (for example, max_turns).
export function gradeFailureAnalysis(analysis) {
  if (analysis.summaryOnly) return { available: false, models: [], sourceRows: [], bins: [] };
  const bins = ['0', '0 < Reward < 0.50', '0.50 ≤ Reward < 0.75', '0.75 ≤ Reward < 1', '1', 'Reward unavailable'];
  const models = analysis.models.map(model => {
    const failures = model.rows.flatMap(task => {
      const samples = new Map(task.samples.map(sample => [sample.sample_index, sample]));
      return Array.from({ length: task.n }, (_, index) => {
        const sample = samples.get(index);
        if (!validJudgment(sample, 'grade') || sample.judgments.grade.verdict.success) return null;
        const raw = sample.judgments.grade.grade_report?.reward;
        const reward = finite(raw) && raw >= 0 && raw <= 1 ? raw : null;
        const bucket = reward == null ? 5 : reward === 0 ? 0 : reward < 0.5 ? 1 : reward < 0.75 ? 2 : reward < 1 ? 3 : 4;
        return { model: model.label, sourceFile: model.sourceFile, task: task.id, taskKey: task.key,
          difficulty: task.difficulty, sampleIndex: index, grading: 'grade', success: false,
          reward, toolCalls: toolCalls(sample), bucket: bins[bucket], terminationReason: sample.termination_reason ?? null };
      }).filter(Boolean);
    });
    const rewards = failures.map(row => row.reward).filter(finite).sort((a, b) => a - b);
    const partial = rewards.filter(reward => reward > 0 && reward < 1), count = failures.length;
    const complete = rewards.length === count, middle = Math.floor(count / 2);
    return { id: model.id, label: model.label, color: model.color, samples: model.stats.samples, failures,
      failed: count, mean: count && complete ? sum(rewards) / count : null,
      meanToolCalls: count && failures.every(row => row.toolCalls != null) ? sum(failures.map(row => row.toolCalls)) / count : null,
      median: count && complete ? (count % 2 ? rewards[middle] : (rewards[middle - 1] + rewards[middle]) / 2) : null,
      partial: partial.length, partialMean: partial.length ? sum(partial) / partial.length : null,
      bins: bins.map(label => {
        const amount = failures.filter(row => row.bucket === label).length;
        return { label, count: amount, share: count ? amount / count : null };
      }) };
  });
  return { available: true, models, sourceRows: models.flatMap(model => model.failures),
    bins: bins.filter((_, index) => index < 5 || models.some(model => model.bins[index].count)) };
}

export function availableModes(models) {
  return ['grade', 'llm'].filter(mode => models.some(m => m.kind === 'summary' ? mode === 'grade'
    : m.tasks.some(t => t.samples.some(s => s.judgments?.[mode]))));
}

export function analyze(models, mode = 'grade', difficulty = 'all') {
  if (models.some(m => m.kind === 'summary')) return analyzeSummaries(models, mode, difficulty);
  const maps = models.map(m => new Map(m.tasks.map(t => [t.key, taskStats(t, mode)])));
  const union = [...new Set(maps.flatMap(map => [...map.keys()]))];
  const candidates = union.filter(key => difficulty === 'all' || maps.find(map => map.has(key))?.get(key).difficulty === difficulty);
  const common = [], excluded = [];
  for (const key of candidates) {
    const rows = maps.map(map => map.get(key));
    const queries = new Set(rows.map(r => r?.query).filter(Boolean));
    const reason = rows.some(r => !r) ? 'Missing task' : queries.size > 1 ? 'Query mismatch' : rows.some(r => !r.complete) ? 'Incomplete judgments' : null;
    if (reason) excluded.push({ key, id: rows.find(Boolean)?.id, reason }); else common.push(key);
  }
  const compared = models.map((model, index) => {
    const rows = common.map(key => maps[index].get(key));
    const scoped = candidates.map(key => maps[index].get(key)).filter(Boolean);
    const status = { passed: sum(scoped.map(r => r.status.passed)), failed: sum(scoped.map(r => r.status.failed)), unresolved: sum(scoped.map(r => r.status.unresolved)) };
    return { ...model, rows, scoped, stats: metrics(rows), status, color: model.color ?? COLORS[index % COLORS.length], field: `m${index}` };
  });
  const sourceRows = compared.flatMap(model => model.scoped.map(row => ({ task: row.id, taskKey: row.key, model: model.label,
    sourceFile: model.sourceFile, difficulty: row.difficulty, planned: row.n, valid: row.valid, successes: row.successes,
    meanGradeReward: row.meanReward, meanToolCalls: row.meanToolCalls, referenceCalls: row.referenceCalls, toolCallSamples: row.toolCallCount, toolCallSum: row.toolCallSum,
    includedInComparison: common.includes(row.key), grading: mode })));
  const maxK = compared.length && common.length ? Math.min(...compared.flatMap(m => m.rows.map(r => r.n))) : 0;
  const curve = Array.from({ length: maxK }, (_, i) => Object.fromEntries([['k', i + 1], ...compared.map(m => [`${m.field}Rate`, sum(m.rows.map(r => passAtK(r.n, r.successes, i + 1))) / m.rows.length])]));
  const maxN = Math.max(0, ...compared.map(m => m.n));
  const histogram = Array.from({ length: maxN + 1 }, (_, i) => Object.fromEntries([['successes', String(i)], ...compared.map(m => [m.field, m.rows.filter(r => r.successes === i).length])]));
  const levels = ['easy', 'medium', 'hard', 'unknown'].filter(level => compared.some(m => m.rows.some(r => r.difficulty === level)));
  const difficultyRows = levels.map(level => Object.fromEntries([['difficulty', level], ...compared.map(m => [`${m.field}Rate`, metrics(m.rows.filter(r => r.difficulty === level)).passRate])]));
  const difficultyTable = levels.flatMap(level => compared.map(m => ({ difficulty: level, model: m.label, ...metrics(m.rows.filter(r => r.difficulty === level)) })));
  const taskRows = candidates.map(key => {
    const first = maps.find(map => map.has(key)).get(key);
    const references = maps.map(map => map.get(key)).filter(Boolean).map(row => row.referenceCalls);
    const referenceCalls = references[0] != null && references.every(value => value === references[0]) ? references[0] : null;
    return Object.fromEntries([['task', first.id], ['key', key], ['query', first.query], ['difficulty', first.difficulty], ['referenceCalls', referenceCalls],
      ['included', common.includes(key)], ...compared.flatMap((m, i) => { const r = maps[i].get(key); return [[`${m.field}Successes`, r?.complete ? r.successes : null], [`${m.field}Reward`, r?.meanReward ?? null], [`${m.field}ToolCalls`, r?.meanToolCalls ?? null]]; })]);
  });
  const paired = compared.length === 2 ? [
    ['Both models passed', common.filter(key => maps[0].get(key).successes > 0 && maps[1].get(key).successes > 0).length],
    [`Only ${compared[0].label}`, common.filter(key => maps[0].get(key).successes > 0 && maps[1].get(key).successes === 0).length],
    [`Only ${compared[1].label}`, common.filter(key => maps[0].get(key).successes === 0 && maps[1].get(key).successes > 0).length],
    ['Neither model passed', common.filter(key => maps[0].get(key).successes === 0 && maps[1].get(key).successes === 0).length],
  ].map(([outcome, tasks]) => ({ outcome, tasks })) : [];
  return { models: compared, common: common.length, planned: candidates.length, excluded, curve, histogram, difficultyRows, difficultyTable, sourceRows, taskRows, paired, mode, summaryOnly: false };
}

function markdownTables(text) {
  const tables = []; let current = [];
  for (const line of `${text}\n`.split(/\r?\n/)) {
    if (/^\s*\|/.test(line)) current.push(line.trim().replace(/^\||\|$/g, '').split('|').map(clean));
    else if (current.length) { if (current.length > 2) tables.push([current[0], ...current.slice(2)]); current = []; }
  }
  return tables;
}

export function parseMarkdown(text, name) {
  const tables = markdownTables(text), main = tables.find(t => t[0][0] === 'Metric' && t.some(r => /^pass@8$/i.test(r[0])));
  if (!main) throw new Error(`${name}：未找到约定的 Main Results 表格（Metric / Model / pass@8）。`);
  const hist = tables.find(t => /^Strict Successes/.test(t[0][0]));
  const diff = tables.find(t => t[0][0] === 'Difficulty' && t[0].includes('Model'));
  const paired = tables.find(t => t[0][0] === 'Task Outcome');
  const run = tables.find(t => t[0][0] === 'Item');
  const passRow = main.find(r => r[0] === 'pass@8'), meanRow = main.find(r => /^Mean Strict Success Count/.test(r[0]));
  const rewardRow = main.find(r => /^Mean Grade Reward/.test(r[0])), rateRow = main.find(r => /^Strict Attempt Success Rate/.test(r[0]));
  const toolCallsRow = main.find(r => /^Mean Tool Calls(?:\b|$)/i.test(r[0]));
  const toolCallsColumn = diff?.[0].findIndex(label => /^Mean Tool Calls(?:\b|$)/i.test(label)) ?? -1;
  const referenceRow = main.find(r => /^Mean Reference Calls(?:\b|$)/i.test(r[0]));
  const referenceColumn = diff?.[0].findIndex(label => /^Mean Reference Calls(?:\b|$)/i.test(label)) ?? -1;
  const optionalNumber = value => { const parsed = Number.parseFloat(value); return finite(parsed) ? parsed : null; };
  const n = Number(meanRow?.[0].match(/(?:out of|\/)\s*(\d+)/i)?.[1] ?? 8);
  const headers = main[0].slice(1).filter(x => !/^Delta/i.test(x));
  return headers.map((label, i) => {
    const col = i + 1, fraction = passRow[col]?.match(/(\d+)\s*\/\s*([\d,]+)/), tasks = fraction ? Number(fraction[2].replaceAll(',', '')) : null;
    const histogram = hist ? Object.fromEntries(hist.slice(1).filter(r => /^\d+$/.test(r[0])).map(r => [Number(r[0]), Number(r[col])])) : null;
    const count = tasks ?? (histogram ? sum(Object.values(histogram)) : null);
    if (!count) throw new Error(`${name}：缺少可确认的任务分母。`);
    const successes = histogram ? sum(Object.entries(histogram).map(([c, amount]) => Number(c) * amount)) : Number(rateRow?.[col]?.match(/\(([\d,]+)\s*\//)?.[1]?.replaceAll(',', '') ?? NaN);
    const solved = fraction ? Number(fraction[1]) : count * Number.parseFloat(passRow[col]) / 100;
    const stats = { tasks: count, samples: count * n, successes: Number.isFinite(successes) ? successes : null,
      meanSuccesses: histogram ? successes / count : Number.parseFloat(meanRow?.[col]), meanReward: Number.parseFloat(rewardRow?.[col]),
      meanToolCalls: optionalNumber(toolCallsRow?.[col]),
      meanReferenceCalls: optionalNumber(referenceRow?.[col]),
      passRate: solved / count, solved, attemptRate: Number.isFinite(successes) ? successes / (count * n) : null };
    const groups = diff ? diff.slice(1).filter(r => label === r[2] || label.endsWith(r[2]) || label.includes(r[2])).map(r => ({ difficulty: r[0], tasks: Number(r[1]), meanSuccesses: Number(r[3]), meanReward: Number(r[4]), passRate: Number.parseFloat(r[5]) / 100, meanToolCalls: toolCallsColumn >= 0 ? optionalNumber(r[toolCallsColumn]) : null, meanReferenceCalls: referenceColumn >= 0 ? optionalNumber(r[referenceColumn]) : null })) : [];
    const deltaColumn = main[0].findIndex(x => /^Delta/i.test(x));
    const reportedDeltas = headers.length === 2 && deltaColumn > 0 ? {
      meanSuccesses: Number.parseFloat(meanRow?.[deltaColumn]), meanReward: Number.parseFloat(rewardRow?.[deltaColumn]),
      passRate: Number.parseFloat(passRow[deltaColumn]) / 100,
    } : null;
    const runInfo = run ? Object.fromEntries(run.slice(1).map(r => [r[0], r[col]])) : {};
    return { id: `markdown:${label}`, label, n, kind: 'summary', sourceFile: name, stats, histogram, groups, reportedDeltas, runInfo,
      paired: headers.length === 2 ? paired?.slice(1).filter(r => r[0] !== 'Total').map(r => ({ outcome: r[0], tasks: Number(r[1]) })) ?? [] : [],
      note: 'Markdown 表格汇总；缺少逐题明细，无法重新配对或查看轨迹。' };
  });
}

function analyzeSummaries(models, mode, difficulty) {
  if (models.some(m => m.kind !== 'summary')) throw new Error('Markdown 汇总与逐题 JSON 请分别查看；两者的数据粒度不同。');
  if (new Set(models.map(m => m.sourceFile)).size > 1) throw new Error('无法从不同 Markdown 汇总确认共同任务；请选择同一份对比报告。');
  if (mode !== 'grade') return { models: models.map((m, i) => ({ ...m, stats: { tasks: 0, passRate: null, attemptRate: null }, field: `m${i}` })),
    common: 0, planned: null, sourceRows: [], curve: [], taskRows: [], excluded: [], mode, summaryOnly: true };
  const compared = models.map((m, index) => {
    const group = difficulty === 'all' ? null : m.groups.find(g => g.difficulty === difficulty);
    const stats = difficulty === 'all' ? m.stats : group ? { ...group, samples: group.tasks * m.n, solved: Math.round(group.tasks * group.passRate) } : { tasks: 0 };
    return { ...m, stats, color: m.color ?? COLORS[index % COLORS.length], field: `m${index}`, rows: [], scoped: [] };
  });
  const canCurve = difficulty === 'all' && compared.every(m => m.histogram);
  const maxN = Math.min(...compared.map(m => m.n));
  const curve = canCurve ? Array.from({ length: maxN }, (_, i) => Object.fromEntries([['k', i + 1], ...compared.map(m => [`${m.field}Rate`, sum(Object.entries(m.histogram).map(([c, count]) => passAtK(m.n, Number(c), i + 1) * count)) / m.stats.tasks])])) : [];
  const histogram = canCurve ? Array.from({ length: maxN + 1 }, (_, i) => Object.fromEntries([['successes', String(i)], ...compared.map(m => [m.field, m.histogram[i] ?? 0])])) : [];
  const levels = [...new Set(compared.flatMap(m => m.groups.map(g => g.difficulty)))].filter(level => difficulty === 'all' || difficulty === level);
  const difficultyRows = levels.map(level => Object.fromEntries([['difficulty', level], ...compared.map(m => [`${m.field}Rate`, m.groups.find(g => g.difficulty === level)?.passRate ?? null]) ]));
  const difficultyTable = compared.flatMap(m => m.groups.filter(g => levels.includes(g.difficulty)).map(g => ({ ...g, model: m.label })));
  const sourceRows = compared.map(m => ({ model: m.label, sourceFile: m.sourceFile, ...m.stats }));
  return { models: compared, common: Math.min(...compared.map(m => m.stats.tasks)), planned: null, excluded: [], curve, histogram, difficultyRows, difficultyTable,
    sourceRows, taskRows: [], paired: difficulty === 'all' && compared.length === 2 ? models[0].paired : [],
    reportedDeltas: difficulty === 'all' && compared.length === 2 ? models[0].reportedDeltas : null, mode, summaryOnly: true };
}

export function mergeModels(files) {
  const values = new Map();
  // When a narrative accompanies JSON, calculations come from the granular JSON.
  const inputs = files.some(file => file.kind === 'json') ? files.filter(file => file.kind === 'json') : files;
  for (const file of inputs) for (const model of normalizeFile(file)) values.set(model.id, model);
  return [...values.values()].map((m, i) => ({ ...m, color: COLORS[i % COLORS.length] }));
}

export function safeSession(files, controls) {
  return { files: files.map(file => file.kind === 'markdown' ? file : { ...file, data: compactResults(file.data) }), controls };
}
