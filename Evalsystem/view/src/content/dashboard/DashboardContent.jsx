import React, { useEffect, useMemo, useRef, useState } from 'react';
import { DataComponent, DataTable, Dropdown, EvidenceChart, Icon, RichNarrative, Section, useDataApp, useDashboardTabs } from '../../data-app-public.jsx';
import { analyze, availableModes, gradeFailureAnalysis, mergeModels, number, percent, safeSession, validJudgment } from './evaluation-model.mjs';
import './evaluation.css';

const tabs = [{ id: 'overview', label: 'Overview' }, { id: 'tasks', label: 'Task explorer' }, { id: 'setup', label: 'Run setup' }];
function restoredSession(defaults) {
  const saved = document.getElementById('eval-view-session');
  if (saved) { try { return JSON.parse(saved.textContent); } catch { /* Keep the bundled snapshot usable. */ } }
  return { files: defaults, controls: {} };
}
function download(content, name, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement('a'); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const column = (field, label, renderCell) => ({ field, label, ...(renderCell ? { renderCell } : {}) });

function ComparisonTable({ grade, llm, budget, difficulty }) {
  const rows = grade.models.map((m, index) => {
    const l = llm.models[index], status = m.status;
    const planned = status ? status.passed + status.failed + status.unresolved : null;
    return { model: m.label, tasks: m.stats.tasks, plannedTasks: grade.planned, samplesPerTask: m.n,
      meanSuccesses: m.stats.meanSuccesses, meanGradeReward: m.stats.meanReward, meanToolCalls: m.stats.meanToolCalls, meanReferenceCalls: m.stats.meanReferenceCalls,
      gradeGenPass1: m.stats.attemptRate, gradeGenPassN: m.stats.passRate,
      llmPass1: llm.common ? l?.stats.attemptRate ?? null : null, llmPassN: llm.common ? l?.stats.passRate ?? null : null,
      llmTasks: llm.common || null, gradeCoverage: status ? `${planned - status.unresolved} / ${planned}` : difficulty === 'all' ? m.runInfo?.['Valid Grade Judgments'] ?? '—' : '—',
      gradeUnresolved: status?.unresolved ?? (difficulty === 'all' ? m.runInfo?.['Grade Error Records'] : null), color: m.color };
  });
  return <DataComponent id="model-comparison" queryId="evaluation" title="Model comparison" kind="table" variant="plain"
    displayRows={rows} sourceRows={[...grade.sourceRows, ...llm.sourceRows]} description="GradeGen 与 LLM Judge 分别统计；每种判分来源采用各自共同完整判分的任务集合。未完成的 LLM 结果保持空值。">
    <div className="ev-comparison-scroll" role="region" aria-label="Model comparison table" tabIndex={0} data-reviewed-rows>
      <table className="ev-comparison"><thead><tr><th rowSpan={2} className="ev-model-cell">Model</th><th rowSpan={2}>Tasks</th><th rowSpan={2}>Samples<br />/ Task</th><th rowSpan={2}>Mean Tool Calls<br />/ Rollout</th><th rowSpan={2}>Mean Reference Calls<br />/ Task</th>
        <th colSpan={4} className="ev-grader-group">GradeGen</th><th colSpan={2} className="ev-llm-group">LLM Judge</th><th rowSpan={2}>Grade<br />Coverage</th></tr>
        <tr><th>Mean Successes</th><th>Mean Reward</th><th>pass@1</th><th>pass@{budget}</th><th>pass@1</th><th>pass@{budget}</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.model}><th scope="row" className="ev-model-cell"><span className="ev-model-name"><i style={{ background: row.color }} />{row.model}</span></th>
          <td>{row.tasks}<span className="ev-table-sub">{row.plannedTasks == null ? 'common' : `of ${row.plannedTasks}`}</span></td><td>{row.samplesPerTask}</td>
          <td className="ev-primary-value">{number(row.meanToolCalls)}</td>
          <td>{number(row.meanReferenceCalls)}</td>
          <td className="ev-primary-value">{number(row.meanSuccesses)}</td><td>{number(row.meanGradeReward, 4)}</td><td>{percent(row.gradeGenPass1)}</td>
          <td className="ev-primary-value" style={{ color: row.color }}>{percent(row.gradeGenPassN)}</td>
          <td className={row.llmPass1 == null ? 'ev-pending-value' : ''}>{percent(row.llmPass1)}</td><td className={row.llmPassN == null ? 'ev-pending-value' : ''}>{percent(row.llmPassN)}{row.llmTasks != null && <span className="ev-table-sub">{row.llmTasks} tasks</span>}</td>
          <td>{row.gradeCoverage}{row.gradeUnresolved != null && Number(row.gradeUnresolved) > 0 && <span className="ev-table-sub ev-warning">{row.gradeUnresolved} unresolved</span>}</td>
        </tr>)}</tbody></table>
    </div>
    <div className="ev-table-notes"><span>Mean tool calls: 次 / rollout，含成功与失败采样，与 GradeGen 使用同一题集；一轮多次调用分别计数。<br />Mean reference calls: 当前题集参考解的平均调用数，每题计一次；相同题集的模型共享此基准。<br />Mean successes: out of {budget} · Mean reward: 0–1 · GradeGen pass@k uses the original generated grader.</span><span className="ev-llm-note">LLM Judge {llm.common ? `· ${llm.common} common valid tasks` : '· pending · — = unavailable'}</span></div>
  </DataComponent>;
}

function GradeFailureAnalysis({ analysis }) {
  const result = useMemo(() => gradeFailureAnalysis(analysis), [analysis]);
  const metrics = [
    ['Failed Samples', 'failed', value => value],
    ['Mean Tool Calls — Failed Samples', 'meanToolCalls', value => number(value)],
    ['Mean Reward — Failed Samples', 'mean', value => number(value, 4)],
    ['Median Reward — Failed Samples', 'median', value => number(value, 4)],
    ['Partial-Credit Samples (0 < Reward < 1)', 'partial', value => value],
    ['Mean Reward — Partial-Credit Samples', 'partialMean', value => number(value, 4)],
  ];
  const displayRows = result.models.flatMap(model => [
    ...metrics.map(([metric, field]) => ({ model: model.label, metric, value: model[field] })),
    ...model.bins.filter(bin => result.bins.includes(bin.label)).map(bin => ({ model: model.label, rewardRange: bin.label, count: bin.count, shareOfFailures: bin.share })),
  ]);
  const fullRewardFailures = result.models.filter(model => model.bins[4].count > 0);
  const header = label => <thead><tr><th scope="col">{label}</th>{result.models.map(model =>
    <th scope="col" key={model.id}><span className="ev-failure-model"><i style={{ background: model.color }} />{model.label}</span></th>)}</tr></thead>;
  return <DataComponent id="gradegen-failure-analysis" queryId="evaluation" title="GradeGen failure analysis" kind="table" variant="card" className="ev-failures"
    displayRows={displayRows} sourceRows={result.sourceRows}
    description="共同有效题集中剔除严格通过的采样（verdict.success=true）。平均工具调用数与得分统计仅针对各模型失败采样；百分比分母同样为各模型失败采样数。"
    scopeFilters={[{ field: 'grading', label: 'Grading', value: 'grade' }, { field: 'tasks', label: 'Common valid tasks', value: analysis.common }]}>
    {!result.available ? <p className="ev-card-note">需要逐次判分明细；请导入 report.json 或 results.json 查看失败样本的得分分布。</p>
      : <div data-reviewed-rows>
        <p className="ev-failure-scope"><strong>{analysis.common} common tasks · {[...new Set(result.models.map(model => model.samples))].join(' / ')} samples / model</strong><span>剔除严格通过的采样，保留部分得分及未正常结束的失败记录；运行损耗、grader 异常不计入。</span></p>
        <div className="ev-failure-scroll" role="region" aria-label="Failed sample reward summary" tabIndex={0}>
          <table className="ev-failure-table">{header('Metric')}<tbody>{metrics.map(([label, field, format]) =>
            <tr key={field}><th scope="row">{label}</th>{result.models.map(model => <td key={model.id} className={field === 'mean' ? 'ev-failure-emphasis' : ''}>{format(model[field])}</td>)}</tr>)}</tbody></table>
        </div>
        <p className="ev-failure-subtitle">Reward distribution <span>括号内为占各模型失败采样的比例</span></p>
        <div className="ev-failure-scroll" role="region" aria-label="Failed sample reward distribution" tabIndex={0}>
          <table className="ev-failure-table">{header('GradeGen Reward')}<tbody>{result.bins.map((label, index) =>
            <tr key={label}><th scope="row">{label}</th>{result.models.map(model => {
              const bin = model.bins[index];
              return <td key={model.id}><div className="ev-failure-distribution"><span className="ev-failure-bar" aria-hidden="true"><i style={{ width: `${(bin.share ?? 0) * 100}%`, background: model.color }} /></span><span>{bin.count} <span className="ev-muted">({percent(bin.share)})</span></span></div></td>;
            })}</tr>)}<tr className="ev-failure-total"><th scope="row">Total</th>{result.models.map(model => <td key={model.id}>{model.failed}</td>)}</tr></tbody></table>
        </div>
        <div className="ev-failure-notes">
          {fullRewardFailures.length > 0 && <p>{fullRewardFailures.map(model => `${model.label}：${model.bins[4].count} 次 Reward = 1，但严格判定未通过（${[...new Set(model.failures.filter(row => row.reward === 1).map(row => row.terminationReason ?? '结束原因未记录'))].join(' / ')}）`).join('；')}。因此失败不等于 Reward &lt; 1。</p>}
          <p>三模型失败集合不同，条件均分不能直接代表同题能力差距。此处是原始评分统计，不能证明部分得分合理；此前语义复核来自 Qwen，DeepSeek 高分失败轨迹仍待单独复核。</p>
        </div>
      </div>}
  </DataComponent>;
}

function Plot({ id, title, description, spec, rows, analysis, height = 280, ...rest }) {
  return <EvidenceChart id={id} queryId="evaluation" variant="card" className="ev-figure" title={title} description={description}
    rows={rows} sourceRows={analysis.sourceRows} height={height} spec={spec}
    scopeFilters={[{ field: 'grading', label: 'Grading', value: analysis.mode }, { field: 'tasks', label: 'Common valid tasks', value: analysis.common }]}
    {...rest} />;
}

function TaskDetail({ row, models, mode, onClose }) {
  const region = useRef(null);
  useEffect(() => { if (row) region.current?.scrollIntoView({ block: 'start' }); }, [row]);
  if (!row) return null;
  return <div ref={region} className="ev-detail" role="region" aria-label="Task details" tabIndex={-1}>
    <div className="ev-detail-heading"><div><span className="ev-eyebrow">TASK DETAILS</span><h2>{row.task}</h2></div><button className="ev-button" onClick={onClose}>Close</button></div>
    <span className="ev-pill">{row.difficulty}</span><p className="ev-query">{row.query || 'This input does not contain the query.'}</p>
    {models.map(model => {
      const task = model.tasks?.find(t => t.key === row.key);
      return <section key={model.id} className="ev-attempt-section"><h3><i style={{ background: model.color }} />{model.label}</h3>
        <div className="ev-attempt-grid">{Array.from({ length: model.n }, (_, i) => {
          const sample = task?.samples.find(s => s.sample_index === i), judge = sample?.judgments?.[mode];
          const valid = validJudgment(sample, mode);
          const state = !valid ? 'Unresolved' : judge.verdict?.success ? 'Passed' : 'Failed';
          return <details className={`ev-attempt ev-attempt-${state.toLowerCase()}`} key={i}>
            <summary><span>Attempt {i + 1}</span><b>{state}</b><span>Grade {number(sample?.judgments?.grade?.grade_report?.reward, 3)}</span></summary>
            <div className="ev-attempt-body"><p>Termination: {sample?.termination_reason ?? sample?.status ?? 'pending'}</p>
              {(judge?.error || sample?.error) && <pre>{judge?.error || sample?.error}</pre>}
              <p>{sample?.num_tool_calls ?? '—'} tool calls · {sample?.elapsed_seconds ?? '—'} s</p>
              <details><summary>Judgment evidence</summary><pre>{JSON.stringify(judge ?? { status: 'pending' }, null, 2)}</pre></details>
              {sample?.final_reply && <details><summary>Final reply</summary><pre>{sample.final_reply}</pre></details>}
              {sample?.trajectory?.length ? <details><summary>Tool trajectory · {sample.trajectory.length} turns</summary><pre>{JSON.stringify(sample.trajectory, null, 2)}</pre></details>
                : <p className="ev-muted">导入完整 results.json 后可查看逐轮轨迹与最终答复。</p>}
            </div>
          </details>;
        })}</div>
      </section>;
    })}
  </div>;
}

export function DashboardContent() {
  const shell = useDataApp(), { activeTabId } = useDashboardTabs(tabs);
  const defaults = useMemo(() => shell.queries.evaluation.rows.map(row => JSON.parse(row.payload)), [shell.queries.evaluation.rows]);
  const initial = useRef(null); if (!initial.current) initial.current = restoredSession(defaults);
  const [files, setFiles] = useState(initial.current.files), [selected, setSelected] = useState(initial.current.controls.selected ?? []);
  const [mode, setMode] = useState(initial.current.controls.mode ?? 'grade'), [difficulty, setDifficulty] = useState(initial.current.controls.difficulty ?? 'all');
  const [presenting, setPresenting] = useState(initial.current.controls.presenting ?? false), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [selectedTask, setSelectedTask] = useState(null);
  const [dragging, setDragging] = useState(false), input = useRef(null), [append, setAppend] = useState(false);
  const allModels = useMemo(() => mergeModels(files), [files]);
  const models = allModels.filter(m => !selected.length || selected.includes(m.id));
  const modes = availableModes(models), currentMode = modes.includes(mode) ? mode : modes[0] ?? 'grade';
  const analysis = useMemo(() => analyze(models, currentMode, difficulty), [allModels, selected, currentMode, difficulty]);
  const gradeAnalysis = useMemo(() => currentMode === 'grade' ? analysis : analyze(models, 'grade', difficulty), [analysis, currentMode]);
  const llmAnalysis = useMemo(() => currentMode === 'llm' ? analysis : analyze(models, 'llm', difficulty), [analysis, currentMode]);
  const labels = Object.fromEntries(analysis.models.flatMap(m => [[m.field, m.label], [`${m.field}Rate`, m.label]]));
  const colors = Object.fromEntries(analysis.models.flatMap(m => [[m.field, m.color], [`${m.field}Rate`, m.color]]));
  const tab = tabs.some(t => t.id === activeTabId) ? activeTabId : 'overview';
  const restoreTab = useRef(initial.current.controls.tab);
  useEffect(() => {
    const savedTab = restoreTab.current;
    if (!savedTab || !tabs.some(t => t.id === savedTab)) return;
    if (activeTabId === savedTab) { restoreTab.current = null; return; }
    // The shell must finish registering this dashboard's tabs before restoring one.
    shell.exploreDashboard?.(savedTab, { filters: {} });
  }, [activeTabId, shell.exploreDashboard]);
  const fields = analysis.models.map(m => m.field), rateFields = analysis.models.map(m => `${m.field}Rate`);
  const levels = ['all', ...new Set(allModels.flatMap(m => m.kind === 'summary' ? m.groups.map(g => g.difficulty) : m.tasks.map(t => t.difficulty)))];
  const chart = (type, x, y, chartFields) => ({ type, x, y, fields: chartFields, colors, legend: { labels }, stackable: false,
    showLegend: true, showXAxisLabel: false, showYAxisLabel: false, startAtZero: true, yTickCount: 5, markRadius: 2, valueDecimals: 2,
    ...(type === 'line' ? {} : { showValues: true }) });
  const budget = [...new Set(models.map(m => m.n))].join(' / ');
  const difficultyPlotRows = analysis.difficultyRows.map(row => ({ ...row,
    difficultyLabel: `${row.difficulty} (n=${analysis.difficultyTable.find(group => group.difficulty === row.difficulty)?.tasks ?? 0})` }));
  const pairedPlotRows = analysis.paired.map((row, index) => ({ ...row, sourceOutcome: row.outcome,
    outcome: ['Both passed', 'Model 1 only', 'Model 2 only', 'Neither passed'][index] }));
  const nowFiles = files.map(f => f.name).join(' · ');

  async function importFiles(list) {
    const inputs = [...list]; if (!inputs.length) return;
    setBusy(true); setError(''); setNotice('');
    try {
      // Yield so the loading state paints before a large full-results JSON is decoded.
      await new Promise(resolve => setTimeout(resolve, 30));
      const loaded = [];
      for (const file of inputs) {
        const text = await file.text();
        if (/\.md$/i.test(file.name)) loaded.push({ name: file.name, kind: 'markdown', text });
        else {
          const data = JSON.parse(text);
          if (data.format === 'evalsystem-session' && data.version === 1 && Array.isArray(data.files)) loaded.push(...data.files);
          else loaded.push({ name: file.name, kind: 'json', data });
        }
      }
      const next = append ? [...files, ...loaded] : loaded;
      const normalized = mergeModels(next); analyze(normalized);
      setFiles(next); setSelected([]); setDifficulty('all'); setSelectedTask(null);
      setMode(availableModes(normalized)[0] ?? 'grade');
      setNotice(`已载入 ${normalized.length} 个模型 · ${loaded.length} 个文件`);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); if (input.current) input.current.value = ''; }
  }
  function exportHtml() {
    try {
      const payload = safeSession(files, { selected, mode: currentMode, difficulty, presenting, tab });
      const root = document.documentElement.cloneNode(true);
      root.querySelector('#eval-view-session')?.remove();
      // The same compiled app remounts this content from the compact session.
      // Do not duplicate the currently inspected full trajectory in the HTML markup.
      root.querySelector('.ev-page')?.replaceChildren();
      const data = document.createElement('script'); data.id = 'eval-view-session'; data.type = 'application/json';
      data.textContent = JSON.stringify(payload).replaceAll('<', '\\u003c'); root.querySelector('head').appendChild(data);
      download(`<!doctype html>\n${root.outerHTML}`, 'Evalsystem-Results.html', 'text/html;charset=utf-8');
      setNotice('已导出独立 HTML，包含当前筛选、统计与判分；完整轨迹保留在原 results.json。');
    } catch (err) { setError(`导出失败：${err.message}`); }
  }
  function reset() { setFiles(defaults); setSelected([]); setMode('grade'); setDifficulty('all'); setSelectedTask(null); setError(''); setNotice('已恢复已核实的 Qwen / DeepSeek 三模型结果。'); }

  return <article className={`ev-page${presenting ? ' ev-presenting' : ''}`}
    onDragOver={event => { event.preventDefault(); if (!presenting) setDragging(true); }}
    onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
    onDrop={event => { event.preventDefault(); setDragging(false); if (!presenting && !busy) importFiles(event.dataTransfer.files); }}>
    <div className="ev-toolbar">
      <div className="ev-snapshot"><span className="ev-status-dot" /><span>{analysis.summaryOnly ? 'REPORT SNAPSHOT' : 'EVALUATION SNAPSHOT'}</span><span className="ev-file-count">{models.length} models · {budget} samples / task</span></div>
      <div className="ev-toolbar-actions">
        {!presenting && <><label className="ev-append"><input type="checkbox" checked={append} onChange={e => setAppend(e.target.checked)} />Add to comparison</label>
          <button className="ev-button" onClick={reset} disabled={busy}>Reset</button>
          <button className="ev-button ev-button-primary" onClick={() => input.current.click()} disabled={busy}><Icon name="textDocument" />{busy ? 'Loading…' : 'Import results'}</button></>}
        <button className="ev-button" onClick={() => setPresenting(v => !v)}>{presenting ? 'Exit presentation' : 'Present'}</button>
        <button className="ev-button" onClick={exportHtml}><Icon name="download" />Save HTML</button>
      </div>
      <input ref={input} type="file" accept=".json,.md" multiple onChange={e => importFiles(e.target.files)} hidden aria-label="Import evaluation results" />
    </div>
    {dragging && <div className="ev-drop-zone">Drop results.json, report.json or a result Markdown here</div>}
    {busy && <div className="ev-message" role="status">正在读取结果文件，保留原始采样与判分口径…</div>}
    {error && <div className="ev-message ev-error" role="alert">{error}</div>}
    {notice && <div className="ev-message" role="status">{notice}</div>}
    {!presenting && <div className="ev-controls">
      <Dropdown label="Models" showLabel multiple value={selected} choices={allModels.map(m => m.id)} choiceLabels={Object.fromEntries(allModels.map(m => [m.id, m.label]))} onChange={setSelected} />
      {modes.length > 1 && <Dropdown label="Grading" showLabel value={currentMode} choices={modes} choiceLabels={{ grade: 'GradeGen', llm: 'LLM Judge' }} onChange={v => { setMode(v); setSelectedTask(null); }} />}
      <Dropdown label="Difficulty" showLabel value={difficulty} choices={levels} choiceLabels={{ all: 'All difficulties' }} onChange={v => { setDifficulty(v); setSelectedTask(null); }} />
      <span className="ev-local-note">Files stay in this browser · JSON / Markdown</span>
    </div>}
    <div className="ev-scope" data-reviewed-rows>
      <div><strong>{analysis.common}</strong><span>common valid tasks</span>{analysis.planned != null && <span className="ev-muted">of {analysis.planned} planned</span>}</div>
      <span className="ev-pill">{currentMode === 'grade' ? 'GradeGen' : 'LLM Judge'} · {difficulty === 'all' ? 'All difficulties' : difficulty}</span>
      {!!analysis.excluded.length && <details className="ev-exclusions"><summary>{analysis.excluded.length} task{analysis.excluded.length > 1 ? 's' : ''} excluded</summary>
        <div>{analysis.excluded.map(t => <p key={t.key}>{t.id} · {t.reason}</p>)}</div></details>}
      {analysis.summaryOnly && <span className="ev-muted">Markdown 汇总 · 仅展示文中已提供的数据</span>}
    </div>

    {tab === 'overview' && <>
      <ComparisonTable grade={gradeAnalysis} llm={llmAnalysis} budget={budget} difficulty={difficulty} />
      <Section id="sampling-title" title="Success coverage by evaluation source" spacing="content" columns={2}>
        <Plot id="pass-at-k" title="A · GradeGen pass@k" analysis={gradeAnalysis} rows={gradeAnalysis.curve} height={300}
          description="每题同一批 n 次采样中，按成功次数 c 计算 1 − C(n−c,k)/C(n,k)，再对共同有效任务取平均；不是先后前 k 次的实测曲线。"
          spec={chart('line', 'k', rateFields[0], rateFields)}>
          <div className="ev-figure-caption"><span className="ev-caption-label">GradeGen</span><span>Original generated grader · {gradeAnalysis.common} common tasks · k = 1–{budget}</span></div>
        </Plot>
        {llmAnalysis.common > 0 ? <Plot id="llm-pass-at-k" title="B · LLM Judge pass@k" analysis={llmAnalysis} rows={llmAnalysis.curve} height={300}
          description="LLM Judge 独立判分，使用其自身共同完整判分的任务，不继承 GradeGen 结论。" spec={chart('line', 'k', rateFields[0], rateFields)} />
          : <DataComponent id="llm-pending" title="B · LLM Judge pass@k" queryId="evaluation" kind="custom" variant="card" className="ev-figure ev-pending-figure" displayRows={[]} sourceRows={[]}>
            <div className="ev-pending-panel"><span className="ev-pending-kicker">INDEPENDENT EVALUATION</span><strong>—</strong><p>Awaiting LLM Judge results</p><span>结果完成后显示独立的 pass@k 曲线</span></div>
            <div className="ev-figure-caption"><span className="ev-caption-label">LLM Judge</span><span>Pending · no results available</span></div>
          </DataComponent>}
      </Section>
      <Section id="performance-title" title="Stability and difficulty" columns={2}>
        <Plot id="success-distribution" title={`C · ${currentMode === 'grade' ? 'GradeGen' : 'LLM Judge'} success distribution`} analysis={analysis} rows={analysis.histogram}
          description="每题 n 次采样中的严格成功次数；柱高为任务数，0 表示全部未通过。" spec={chart('bar', 'successes', fields[0], fields)} />
        <Plot id="difficulty-comparison" title={`D · ${currentMode === 'grade' ? 'GradeGen' : 'LLM Judge'} pass@${budget} by difficulty`} analysis={analysis} rows={difficultyPlotRows}
          description="沿用构题难度标签；n 是该组共同有效任务数。每组内重新计算覆盖率，精确数值见悬浮提示及下方明细表。" spec={{ ...chart('bar', 'difficultyLabel', rateFields[0], rateFields), showValues: false }} />
      </Section>
      <GradeFailureAnalysis analysis={gradeAnalysis} />
      <Section id="coverage-title" title="Coverage and grading" columns={2}>
        {analysis.paired.length > 0 ? <Plot id="paired-coverage" title="E · Paired task coverage" analysis={analysis} rows={pairedPlotRows}
          description="同一任务在各模型下是否至少成功一次，保留每个模型独有的通过任务。" spec={{ type: 'horizontalBar', x: 'outcome', y: 'tasks', colors: { tasks: '#7b8da2' }, showLegend: false, showValues: true, markRadius: 2 }}>
          <div className="ev-figure-caption">{analysis.models.slice(0, 2).map((model, index) => <span key={model.id}>Model {index + 1} · {model.label}</span>)}</div>
        </Plot>
          : <DataComponent id="coverage-summary" title="Task coverage" queryId="evaluation" kind="table" variant="card" displayRows={analysis.models.map(m => ({ model: m.label, ...m.stats }))} sourceRows={analysis.sourceRows}>
            <DataTable rows={analysis.models.map(m => ({ model: m.label, ...m.stats }))} searchable={false} columns={[column('model', 'Model'), column('solved', 'Passed Tasks'), column('tasks', 'Valid Tasks')]} /></DataComponent>}
        <DataComponent id="grading-status" title="Judgment coverage" queryId="evaluation" kind="custom" variant="card"
          displayRows={analysis.models.map(m => ({ model: m.label, ...m.status }))} sourceRows={analysis.sourceRows}>
          <div className="ev-grading" data-reviewed-rows>{analysis.models.map(m => {
            const status = m.status, total = status ? status.passed + status.failed + status.unresolved : 0;
            return <div key={m.id}><div className="ev-grading-label"><span>{m.label}</span><span>{status ? `${total - status.unresolved} / ${total} judged` : 'Summary only'}</span></div>
              {status && <><div className="ev-status-bar">{['passed', 'failed', 'unresolved'].map(k => <span key={k} className={`ev-status-${k}`} style={{ width: `${total ? status[k] / total * 100 : 0}%` }} title={`${k}: ${status[k]}`} />)}</div>
                <div className="ev-status-counts"><span>{status.passed} passed</span><span>{status.failed} failed</span><span>{status.unresolved} unresolved</span></div></>}
            </div>;
          })}</div>
          <p className="ev-card-note">图表比较采用共同完整判分的任务；此处保留筛选范围内全部采样的判分状态。</p>
        </DataComponent>
      </Section>
      <Section id="difficulty-table-title" title="Detailed breakdown">
        <DataComponent id="difficulty-table" title="Results by difficulty" queryId="evaluation" kind="table" variant="card" displayRows={analysis.difficultyTable} sourceRows={analysis.sourceRows}>
          <DataTable rows={analysis.difficultyTable} searchable={false} columns={[column('difficulty', 'Difficulty'), column('model', 'Model'), column('tasks', 'Tasks'), column('meanToolCalls', 'Mean Tool Calls / Rollout', v => number(v)), column('meanReferenceCalls', 'Mean Reference Calls / Task', v => number(v)), column('meanSuccesses', 'Mean Successes', v => number(v)), column('meanReward', 'Mean Grade Reward', v => number(v, 4)), column('passRate', 'pass@k', percent)]} />
        </DataComponent>
      </Section>
    </>}

    {tab === 'tasks' && <Section id="tasks-title" title="Task explorer" spacing="content">
      {analysis.summaryOnly ? <div className="ev-empty">Markdown 没有逐题记录。导入 report.json 查看采样判分，或导入 results.json 查看完整轨迹。</div> : <>
        <DataComponent id="task-heatmap" title="Strict successes by task" queryId="evaluation" kind="custom" variant="card" displayRows={analysis.taskRows} sourceRows={analysis.sourceRows}>
          <div className="ev-heatmap" data-reviewed-rows>{analysis.taskRows.map(row => <button type="button" className={`ev-heat-cell${row.included ? '' : ' ev-heat-unresolved'}`} key={row.key}
            title={`${row.task} · ${analysis.models.map(m => `${m.label}: ${row[`${m.field}Successes`] ?? 'unresolved'}/${m.n}`).join(' · ')}`}
            aria-label={`Inspect ${row.task}`} onClick={() => setSelectedTask(row)}>
            <span>{row.task.replace('task-', '')}</span><span className="ev-heat-bars">{analysis.models.map(m => <i key={m.id} style={{ background: m.color, opacity: row[`${m.field}Successes`] == null ? 0.12 : 0.15 + row[`${m.field}Successes`] / m.n * 0.85 }} />)}</span>
          </button>)}</div><p className="ev-card-note">每格一道题，每条色带对应一个模型；颜色越深，严格成功次数越多。点击查看 8 次采样。</p>
        </DataComponent>
        <DataComponent id="task-results" title="Per-task results" queryId="evaluation" kind="table" variant="card" displayRows={analysis.taskRows} sourceRows={analysis.sourceRows}>
          <DataTable rows={analysis.taskRows} rowKey="key" onRowSelect={setSelectedTask} rowActionLabel={r => `Inspect ${r.task}`} columns={[column('task', 'Task'), column('difficulty', 'Difficulty'), column('referenceCalls', 'Reference Calls', v => number(v, 0)), ...analysis.models.flatMap(m => [column(`${m.field}Successes`, `${m.label} · Successes`, v => v == null ? 'Unresolved' : `${v}/${m.n}`), column(`${m.field}Reward`, `${m.label} · Grade`, v => number(v, 4)), column(`${m.field}ToolCalls`, `${m.label} · Mean Tool Calls`, v => number(v))])]} />
          <p className="ev-card-note">Reference Calls 是该题参考解的调用数，来自 difficulty.reference_calls；缺失或所选文件记录不一致时显示 —。Mean Tool Calls 为该题全部 {budget} 次 rollout 的平均调用数；缺失或未完成的调用记录显示 —。未纳入共同题集的任务仍可查看已有完整执行记录。</p>
        </DataComponent>
        <TaskDetail row={selectedTask} models={analysis.models} mode={currentMode} onClose={() => setSelectedTask(null)} />
      </>}
    </Section>}

    {tab === 'setup' && <Section id="setup-title" title="Run setup and provenance" spacing="content">
      <DataComponent id="run-settings" title="Evaluation settings" queryId="evaluation" kind="table" variant="card" sourceRows={analysis.sourceRows}
        displayRows={analysis.models.map(m => ({ model: m.label, file: m.sourceFile, samples: m.n, updatedAt: m.updatedAt ?? 'From Markdown', ...m.settings?.runtime }))}>
        <DataTable searchable={false} rows={analysis.models.map(m => ({ model: m.label, file: m.sourceFile, samples: m.n, updatedAt: m.updatedAt ?? 'From Markdown', ...m.settings?.runtime }))}
          columns={[column('model', 'Model'), column('samples', 'Samples / Task'), column('max_interaction_turns', 'Max Turns'), column('rollout_max_context_len', 'Context Tokens'), column('rollout_max_response_len', 'Generation Tokens'), column('updatedAt', 'Source Updated At')]} />
      </DataComponent>
      <div className="ev-methods"><h2>Measurement notes</h2><p>Mean strict successes = 严格成功采样总数 / 共同有效题数。Mean Grade reward = 原始 Grade 分数之和 / 全部计划采样数，包含部分分。</p>
        <p>Mean Tool Calls = 采样的 num_tool_calls 总和 / 采样数（次 / rollout），包括成功和失败采样；失败分析表仅统计失败采样。沿用保存的工具执行事件数，一轮多次调用分别计数，包含工具返回错误；不含未知工具、非法 JSON 或预算终止前跳过的未执行调用，也不叠加 num_rejected_calls。任一应纳入采样缺少计数时显示 —，真实零调用计为 0。</p>
        <p>Reference Calls 来自每题 difficulty.reference_calls，表示数据参考解的工具调用数，不代表最少必要调用数。汇总表对当前共同题集按题取平均，每题计一次；逐题表展示原始整数。参考解长度缺失时不从模型 rollout 推算。</p>
        <p>pass@k = 对每题计算 1 − C(n−c,k) / C(n,k) 后取平均。这里 n 为每题采样数，c 为严格成功次数；k=n 时表示至少成功一次。</p>
        <p>Grade 与 LLM Judge 独立统计；切换到 LLM 后，Mean Grade reward 仍只读取原始 Grade，Grade 不完整时显示空值。过期判分、判分错误和 task issues 不算有效判分。</p>
        <p>共同任务按 source.dataset_id 配对，缺失时使用输入文件名和行号。同 ID 的 query 不一致时单列排除。Markdown 汇总保留其既有分母，不能重新配对任务。</p>
        <p>当前自带快照保留原始评分器，包括 task-0083 的类型错误和已知报告表格解析误判；严格通过率不等同于人工确认的正确率。</p>
        <details><summary>Loaded files</summary><pre>{nowFiles}</pre></details>
        <button className="ev-button" onClick={() => download(JSON.stringify({ format: 'evalsystem-session', version: 1, ...safeSession(files, { selected, mode: currentMode, difficulty }) }), 'evaluation-session.json', 'application/json')}>Export compact session JSON</button>
        {files.filter(f => f.kind === 'markdown').map((f, i) => <details className="ev-report-notes" key={`${f.name}-${i}`}><summary>Report notes · {f.name}</summary><RichNarrative id={`imported-report-${i}`} value={f.text} /></details>)}
      </div>
    </Section>}
    <footer className="ev-footer"><span>Evalsystem / ToolAgent</span><span>{analysis.common} common valid tasks · {currentMode === 'grade' ? 'GradeGen' : 'LLM Judge'} · {analysis.summaryOnly ? 'Document summary' : 'Saved rollout evidence'}</span></footer>
  </article>;
}
