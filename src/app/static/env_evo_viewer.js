"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
  const display = (value) => typeof value === "object" && value !== null ? JSON.stringify(value) : String(value ?? "—");
  const shortHash = (hash) => hash ? String(hash).slice(0, 10) : "Hash not recorded";
  const date = (value, full = false) => {
    if (!value) return "Time not recorded";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? String(value) :
      parsed.toISOString().replace("T", " ").slice(0, full ? 19 : 10) + (full ? " UTC" : "");
  };
  const actions = {repair: "Repair", extend: "Extend", decompose: "Decompose", clarify: "Clarify", request: "Request"};
  const actionMeanings = {
    repair: "Fix incorrect behavior in existing tools while preserving their interfaces and state schema.",
    extend: "Add missing read or write tools over the environment’s existing state.",
    decompose: "Return related record IDs and retrieve their details through separate read tools.",
    clarify: "Correct tool documentation without changing executable behavior.",
    request: "Propose a missing system or institution as a new environment.",
  };
  const actionLabel = (action) => Object.hasOwn(actions, action) ? actions[action] : String(action).replace(/^./, (letter) => letter.toUpperCase());
  const environmentName = (name) => escape(name).replace(/([a-z0-9])([A-Z])/g, "$1<wbr>$2");
  const actionClass = (action) => Object.hasOwn(actions, action) ? action : "unknown";
  const statusText = {passed: "Passed", failed: "Failed", skipped: "Skipped", unknown: "Not recorded"};
  const checkNames = {interface: "Interface", runtime: "Runtime", regression: "Regression", references: "Reference Replays"};
  const badge = (action) => `<span class="badge ${actionClass(action)}">${escape(actionLabel(action))}</span>`;
  const jsonBlock = (value) => `<pre class="raw-json">${escape(JSON.stringify(value, null, 2))}</pre>`;
  const metadata = (items) => `<dl class="metadata">${items.map(([key, value]) =>
    `<dt>${escape(key)}</dt><dd>${escape(display(value))}</dd>`).join("")}</dl>`;
  const array = (value) => Array.isArray(value) ? value : [];
  let data = null, selected = null, step = 0, timer = null, loadId = 0, detailId = 0;
  let projectSources = [], lastProjectSource = null;
  const cache = new Map();
  const imports = new Map();

  function notice(message) {
    $("notice").textContent = message || "";
    $("notice").hidden = !message;
  }
  async function fetchJSON(url, options) {
    const response = await fetch(url, options);
    const result = response.headers.get("content-type")?.includes("application/json")
      ? await response.json() : {};
    if (!response.ok) throw new Error([result.error || `Request failed (HTTP ${response.status})`, ...array(result.warnings)].join("; "));
    return result;
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    const play = $("play");
    if (play) {
      play.textContent = "▶ Play";
      play.setAttribute("aria-pressed", "false");
      play.classList.remove("playing");
    }
  }
  function updateURL(replace = false) {
    const url = new URL(location.href);
    const sourceId = data?.imported ? lastProjectSource : data?.source.id;
    if (sourceId) url.searchParams.set("source", sourceId);
    if (selected) {
      url.searchParams.set("env", selected.name);
      url.searchParams.set("step", step);
    } else {
      url.searchParams.delete("env");
      url.searchParams.delete("step");
    }
    history[replace ? "replaceState" : "pushState"](
      {importId: data?.imported ? data.source.importId : null}, "", url);
  }
  function matches() {
    const query = $("search").value.trim().toLowerCase();
    const selectedActions = new Set([...document.querySelectorAll("#action-filters input:checked")].map((input) => input.value));
    const visible = data.environments.filter((env) =>
      env.revisions.length > 0 &&
      Object.keys(env.actions).some((action) => selectedActions.has(action)) &&
      (!query || env.name.toLowerCase().includes(query) ||
        env.revisions.some((r) => r.reason.toLowerCase().includes(query))));
    if (query) {
      const rank = (env) => env.name.toLowerCase() === query ? 0 : env.name.toLowerCase().includes(query) ? 1 : 2;
      visible.sort((a, b) => rank(a) - rank(b));
    }
    return visible;
  }
  function renderList() {
    const visible = matches();
    $("list-count").textContent = `${visible.length} / ${data.environments.length}`;
    $("environment-list").innerHTML = visible.length ? visible.map((env) =>
      `<button type="button" class="env-button${env.gap_count ? " has-gap" : ""}" data-env="${escape(env.name)}" aria-current="${selected?.name === env.name}">
        <span class="env-name">${environmentName(env.name)}</span>
        <span class="env-meta"><span>${env.revisions.length ? `${env.revisions.length} publication${env.revisions.length === 1 ? "" : "s"}` : "No Evolution History"}${env.gap_count ? ' <span class="history-warning" role="img" aria-label="History gap" title="History gap: adjacent version hashes differ">⚠</span>' : ""}</span>
        <span class="actions" aria-label="${escape(Object.keys(env.actions).join(", "))}">${Object.keys(env.actions).map((a) =>
          `<i class="dot ${actionClass(a)}" title="${escape(a)}" aria-hidden="true"></i>`).join("")}</span></span></button>`).join("")
      : '<p class="list-empty">No Matching Environments. Clear your search or adjust the filters.</p>';
    return visible;
  }
  function renderSummary() {
    const stats = data.stats;
    $("library-summary").innerHTML = `<div class="summary-stats">${[
      ["environments", "Environments"], ["evolved", "With History"], ["revisions", "Publications"],
    ].map(([key, label]) => `<div class="stat"><strong>${stats[key]}</strong><span>${label}</span></div>`).join("")}</div>` +
      `<div class="action-summary" aria-label="Publications by action">${[...new Set([...Object.keys(actions), ...Object.keys(stats.actions)])].map((action, index) => {
        const label = actionLabel(action), count = stats.actions[action] ?? 0;
        const meaning = Object.hasOwn(actionMeanings, action) ? actionMeanings[action] : "Custom action recorded in the imported history.";
        return `<button type="button" class="action-total ${actionClass(action)}" aria-label="${escape(label)}: ${count}" aria-describedby="action-meaning-${index}">
          <span class="action-total-label"><i class="dot ${actionClass(action)}" aria-hidden="true"></i>${escape(label)}</span><strong>${count}</strong>
          <span class="action-tooltip" role="tooltip" id="action-meaning-${index}">${escape(meaning)}</span></button>`;
      }).join("")}</div>`;
    $("source-label").textContent = data.imported ? `Imported Data · ${data.source.files.length} file${data.source.files.length === 1 ? "" : "s"}` : "Registry & History";
    $("source-info").innerHTML = metadata(data.imported ? [["Files", data.source.files.join(", ")]] :
      [["Registry", data.source.registry], ["History", data.source.history_dir]]) +
      data.warnings.map((warning) => `<p>${escape(warning)}</p>`).join("");
  }
  function empty(message, description) {
    ++detailId;
    $("environment-content").innerHTML = `<div class="empty-state"><span class="empty-symbol" aria-hidden="true">↗</span><h2>${escape(message)}</h2><p>${escape(description)}</p></div>`;
  }
  function selectEnvironment(env, targetStep, writeURL = true) {
    stop();
    selected = env;
    step = Number.isInteger(targetStep) ? Math.max(0, Math.min(targetStep, env.revisions.length)) : env.revisions.length;
    renderList();
    renderEnvironment();
    if (writeURL) updateURL();
  }
  function renderEnvironment() {
    const env = selected, count = env.revisions.length;
    const registryLabel = !env.registry ? "History only · No registry" :
      env.current_matches_latest === true ? "Registry = latest publication" :
      env.current_matches_latest === false ? "Registry ≠ latest publication" : "Current registry";
    $("environment-content").innerHTML = `
      <div class="env-heading"><div><h2>${environmentName(env.name)}</h2>
      <p class="env-subtitle">${count} recorded publication${count === 1 ? "" : "s"}${env.registry ? ` · ${escape(env.registry.mode || "Mode not recorded")} / ${escape(env.registry.version || "Version not recorded")}` : ""}</p></div>
      <span class="registry-status ${!env.registry || env.current_matches_latest === false ? "warning" : ""}">${registryLabel}</span></div>
      ${env.gap_count ? `<p class="integrity-notice"><span aria-hidden="true">⚠</span> ${env.gap_count} break${env.gap_count === 1 ? "" : "s"} in the version chain. Adjacent hashes differ.</p>` : ""}
      ${env.current_matches_latest === false ? '<p class="integrity-notice">The registry hash differs from the latest publication. This timeline does not capture the full history of the current source.</p>' : ""}
      ${count ? `<div class="trajectory"><div class="trajectory-heading"><h3>Environment History</h3><div class="walk-controls">
        <button id="previous" type="button" aria-label="Previous step">←</button><span class="position" id="position"></span>
        <button id="play" type="button" aria-pressed="false">▶ Play</button><button id="next" type="button" aria-label="Next step">→</button></div></div>
        <div class="timeline" aria-label="Select a step in publication order"><button class="timeline-node" data-step="0" type="button">
          <span class="node-number">BASELINE</span><span class="node-title">Before First Revision</span><span class="node-date">Creation time unknown</span><span class="node-hash">${escape(shortHash(env.baseline_sha256))}</span></button>
        ${env.revisions.map((r) => `<button class="timeline-node ${r.gap_before ? "gap" : ""}" data-step="${r.step}" type="button">
          <span class="node-number">STEP ${String(r.step).padStart(2, "0")}</span><span class="node-title"><i class="dot ${actionClass(r.action)}" aria-hidden="true"></i>${escape(actionLabel(r.action))}</span>
          <span class="node-date">${escape(date(r.published_at))}</span><span class="node-hash">${escape(shortHash(r.after_sha256))}</span></button>`).join("")}</div></div>` : ""}
      <div id="step-slot"></div>
      <details class="detail-disclosure"><summary>Current Registry</summary>
        ${env.registry ? metadata(Object.entries(env.registry)) :
          '<p class="validation-note">This data source has no registry entry for this environment.</p>'}</details>`;
    renderStep();
  }
  function renderStep() {
    const id = ++detailId;
    const env = selected, revision = env.revisions[step - 1];
    document.querySelectorAll("[data-step]").forEach((node) => {
      if (Number(node.dataset.step) === step) node.setAttribute("aria-current", "step");
      else node.removeAttribute("aria-current");
    });
    const activeNode = document.querySelector(`[data-step="${step}"]`);
    activeNode?.scrollIntoView({block: "nearest", inline: "nearest", behavior: "instant"});
    if ($("position")) {
      $("position").textContent = `${step} / ${env.revisions.length}`;
      $("previous").disabled = step === 0;
      $("next").disabled = step === env.revisions.length;
      $("play").disabled = !env.revisions.length;
    }
    if (!revision) {
      $("step-slot").innerHTML = env.revisions.length ? `<article class="step-detail"><div class="step-top"><div><span class="badge">BASELINE</span><h3>Known Version Before the First Revision</h3></div></div>
        <div class="detail-body"><p class="baseline-note">The first recorded before hash; initial creation and admission are not recorded.</p>
        ${metadata([["Before SHA-256", env.baseline_sha256]])}</div></article>` :
        '<div class="empty-state" style="margin-top:22px"><span class="empty-symbol" aria-hidden="true">○</span><h2>No Evolution History Yet</h2><p>This environment has no recorded revisions. View its current registry below, or import its evolution JSON.</p></div>';
      return;
    }
    $("step-slot").innerHTML = `<article class="step-detail"><div class="step-top"><div><h3>Step ${String(step).padStart(2, "0")}</h3></div>
      <time>${escape(date(revision.published_at, true))}</time></div><div class="detail-body">
      ${revision.gap_before ? '<p class="integrity-notice">This before hash differs from the previous after hash. This step uses its own before version as the baseline.</p>' : ""}
      <div class="revision-overview"><section class="action-block"><h4 class="detail-label">Action</h4>${badge(revision.action)}</section>
      <section class="reason-block"><h4 class="detail-label">Reason</h4><p class="reason">${escape(revision.reason || "No reason was recorded for this revision.")}</p></section></div>
      <h4 class="detail-label">Validation</h4>
      <div class="check-grid">${Object.keys(checkNames).map((key) => [key, revision.checks[key]]).map(([key, value]) =>
        `<div class="check"><span class="check-name">${checkNames[key]}</span><span class="check-value ${value}">${value === "passed" ? "✓ " : value === "failed" ? "× " : value === "skipped" ? "— " : "○ "}${statusText[value]}</span></div>`).join("")}</div>
      <p class="validation-note">Recorded overall result: ${revision.passed === true ? "Passed" : revision.passed === false ? "Failed" : "Not recorded"} · Reference replays: ${escape(revision.reference_replays ?? "Not recorded")}.</p>
      <div id="attachments"><p class="attachment-loading" role="status">Loading changes and validation artifacts for this step…</p></div>
      <details class="detail-disclosure"><summary>Version and Run Details</summary>${metadata([
        ["Before SHA-256", revision.before_sha256], ["After SHA-256", revision.after_sha256],
        ["Trigger Batch", revision.raw.trigger_batch], ["Run ID", revision.raw.run_id],
        ["Edit ID", revision.raw.edit_id], ["Published At", revision.published_at],
        ["Recorded Batch Path", revision.raw.trigger_batch_path],
      ])}</details><details class="detail-disclosure"><summary>Original Revision JSON</summary>${jsonBlock(revision.raw)}</details>
      </div></article>`;
    loadAttachments(revision, id);
  }
  async function loadAttachments(revision, id) {
    if (!revision.artifact_url) {
      if (id === detailId) renderAttachments({warnings: ["Imported history contains publication summaries. The corresponding batch artifacts were not imported."]});
      return;
    }
    try {
      if (!cache.has(revision.artifact_url)) cache.set(revision.artifact_url, fetchJSON(revision.artifact_url));
      const result = await cache.get(revision.artifact_url);
      if (id === detailId) renderAttachments(result);
    } catch (error) {
      cache.delete(revision.artifact_url);
      if (id === detailId && $("attachments")) $("attachments").innerHTML =
        `<p class="notice">${escape(error.message)}</p><button id="retry-artifacts" type="button">Retry Artifacts</button>`;
    }
  }
  function witnessHTML(decision, validation) {
    const regression = validation.regression;
    if (!regression || typeof regression !== "object" || !regression.baseline || !regression.candidate) return "";
    const before = regression.baseline, after = regression.candidate;
    const labels = array(decision.regression?.assertions);
    const observedBefore = array(before.observed), observedAfter = array(after.observed);
    const rows = Math.max(observedBefore.length, observedAfter.length);
    return `<div class="witness"><p class="witness-heading">Regression Witness · Before → After</p>
      <p>Baseline: <strong class="${before.passed === true ? "passed" : before.passed === false ? "failed" : "unknown"}">${before.passed === true ? "Passed" : before.passed === false ? "Failed" : "Not recorded"}</strong>
      → Candidate: <strong class="${after.passed === true ? "passed" : after.passed === false ? "failed" : "unknown"}">${after.passed === true ? "Passed" : after.passed === false ? "Failed" : "Not recorded"}</strong></p>
      ${rows ? `<table><thead><tr><th>Assertion Path</th><th>Before · Observed</th><th>After · Observed</th></tr></thead><tbody>${Array.from({length: rows}, (_, i) =>
        `<tr><td>${escape(display(labels[i]?.path || `Assertion ${i + 1}`))}</td><td>${escape(display(observedBefore[i]))}</td><td>${escape(display(observedAfter[i]))}</td></tr>`).join("")}</tbody></table>` : ""}</div>`;
  }
  function renderAttachments(result) {
    const decision = result.decision || {}, validation = result.validation || {};
    const behaviors = array(decision.required_behavior), preserve = array(decision.preserve);
    const definitions = array(validation.changed_definitions);
    const scope = definitions.length ? definitions : array(decision.regression?.scope);
    const diff = typeof result.diff === "string" ? result.diff : null;
    const lines = diff?.split("\n") || [];
    const additions = lines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length;
    const removals = lines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length;
    $("attachments").innerHTML = `
      ${behaviors.length || preserve.length ? `<div class="behavior-grid"><section><h4>Required Behavior</h4><ul>${behaviors.map((b) => `<li>${escape(display(b))}</li>`).join("") || "<li>Not recorded</li>"}</ul></section>
      <section><h4>Constraints</h4><ul>${preserve.map((p) => `<li>${escape(display(p))}</li>`).join("") || "<li>Not recorded</li>"}</ul></section></div>` : ""}
      ${scope.length ? `<p class="detail-label">${definitions.length ? "Verified Changed Definitions" : "Scope Declared in the Decision"}</p><div class="scope-list">${scope.map((s) => `<code>${escape(display(s))}</code>`).join("")}</div>` : ""}
      ${witnessHTML(decision, validation)}
      ${array(result.warnings).map((w) => `<p class="validation-note">${escape(w)}</p>`).join("")}
      <details class="detail-disclosure"><summary>Code Changes <span class="disclosure-meta">${diff !== null ? `<span class="passed">+${additions}</span> / <span class="failed">−${removals}</span> lines` : "Artifact unavailable"}</span></summary>
        ${diff !== null ? `<pre class="diff" aria-label="Code diff for this revision">${lines.map((line) =>
          `<span class="diff-line ${line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "remove" : ""}">${escape(line)}</span>`).join("")}</pre>` :
          '<p class="validation-note">The diff is unavailable without the batch artifact.</p>'}</details>
      ${array(decision.evidence).length ? `<details class="detail-disclosure evidence"><summary>Trigger Evidence <span class="disclosure-meta">${decision.evidence.length} item${decision.evidence.length === 1 ? "" : "s"}</span></summary>${decision.evidence.map((e) =>
        `<p>${escape(display(e?.detail ?? e))}${e?.path ? `<code>${escape(display(e.path))}</code>` : ""}</p>`).join("")}</details>` : ""}
      ${result.decision ? `<details class="detail-disclosure"><summary>Full Decision JSON</summary>${jsonBlock(result.decision)}</details>` : ""}
      ${result.validation ? `<details class="detail-disclosure"><summary>Full Validation JSON</summary>${jsonBlock(result.validation)}</details>` : ""}
      ${result.result ? `<details class="detail-disclosure"><summary>Publication Result JSON</summary>${jsonBlock(result.result)}</details>` : ""}`;
  }
  function setStep(nextStep, playing = false) {
    const focus = document.activeElement?.id;
    if (!playing) stop();
    step = Math.max(0, Math.min(nextStep, selected.revisions.length));
    renderStep();
    updateURL(playing);
    if (focus) $(focus)?.focus({preventScroll: true});
  }
  async function loadProject(sourceId = lastProjectSource, {push = false, syncURL = true} = {}) {
    const id = ++loadId;
    ++detailId;
    stop();
    notice("Loading project data…");
    $("reload").disabled = true;
    $("environment-content").setAttribute("aria-busy", "true");
    try {
      const url = new URL(document.body.dataset.catalogUrl, location.href);
      if (sourceId) url.searchParams.set("source", sourceId);
      const result = await fetchJSON(url);
      if (id !== loadId) return;
      const switched = data?.imported || result.source.id !== data?.source.id;
      useCatalog(result, {syncURL: false, resetSelection: push && switched});
      if (syncURL) updateURL(!push);
    } catch (error) {
      if (id !== loadId) return;
      notice(error.message);
      if (data) {
        $("project-source").value = data.imported ? "" : lastProjectSource;
        if (selected) renderStep();
      }
      if (!data) empty("Unable to Load Data", "Refresh Project Data to retry, or import environment JSON.");
    } finally {
      if (id === loadId) {
        $("reload").disabled = false;
        $("environment-content").removeAttribute("aria-busy");
      }
    }
  }
  function resetActions() {
    const names = [...new Set([...Object.keys(actions), ...data.environments.flatMap((env) => Object.keys(env.actions))])];
    $("action-filters").innerHTML = names.map((name) => `<label class="action-filter"><input type="checkbox" value="${escape(name)}" checked><span>${escape(actionLabel(name))}</span></label>`).join("");
  }
  function useCatalog(result, {syncURL = true, resetSelection = false} = {}) {
    data = result;
    if (!result.imported) {
      projectSources = result.sources || [{id: "snapshot", label: "Published Snapshot"}];
      lastProjectSource = result.source.id || "snapshot";
    } else {
      lastProjectSource = result.source.projectSource;
    }
    $("project-source").innerHTML = projectSources.map((source) =>
      `<option value="${escape(source.id)}">${escape(source.label)}</option>`).join("") +
      (result.imported ? '<option value="" disabled>Imported Data</option>' : "");
    $("project-source").value = result.imported ? "" : lastProjectSource;
    $("project-source").disabled = false;
    cache.clear();
    $("search").value = "";
    resetActions();
    renderSummary();
    const params = new URLSearchParams(resetSelection ? "" : location.search);
    const visible = matches();
    const env = visible.find((e) => e.name === params.get("env")) || visible[0];
    const target = params.has("step") && /^\d+$/.test(params.get("step")) ? Number(params.get("step")) : undefined;
    if (env) {
      selectEnvironment(env, target, false);
    } else {
      selected = null;
      renderList();
      empty("No Evolution History", "Import evolution history JSON to explore published revisions.");
    }
    if (syncURL) updateURL(true);
    notice(result.warnings.length ? `${result.warnings.length} data notice${result.warnings.length === 1 ? "" : "s"}. Expand the data source for details.` : "");
  }
  async function importFiles(event) {
    const files = [...event.target.files].filter((file) => file.name.toLowerCase().endsWith(".json"));
    event.target.value = "";
    if (!files.length) { notice("No JSON files were selected."); return; }
    stop();
    const id = ++loadId;
    ++detailId;
    $("reload").disabled = false;
    $("environment-content").removeAttribute("aria-busy");
    notice("Loading imported files…");
    try {
      if (files.length > 1000 || files.reduce((total, f) => total + f.size, 0) > 30 * 1024 * 1024)
        throw new Error("Select up to 1,000 JSON files with a total size of no more than 30 MB.");
      const documents = [], warnings = [];
      for (const file of files) {
        try {
          if (file.size > 4 * 1024 * 1024) throw new Error("File exceeds 4 MB");
          documents.push({name: file.webkitRelativePath || file.name, data: JSON.parse((await file.text()).replace(/^\uFEFF/, ""))});
        } catch (error) { warnings.push(`${file.name}: ${error.message}`); }
      }
      if (!documents.length) throw new Error(warnings.join("; ") || "No readable JSON files");
      const result = await fetchJSON(document.body.dataset.importUrl, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({documents}),
      });
      if (id !== loadId) return;
      result.warnings.push(...warnings);
      result.source.importId = id;
      result.source.projectSource = lastProjectSource;
      imports.set(id, result);
      useCatalog(result);
      document.querySelector(".import-menu").open = false;
    } catch (error) {
      if (id === loadId) {
        notice(`Import failed: ${error.message}`);
        if (selected) renderStep();
      }
    }
  }
  function positionActionTooltip(button) {
    const tooltip = button.querySelector(".action-tooltip"), bounds = button.getBoundingClientRect();
    const width = tooltip.offsetWidth;
    const left = Math.max(16 - bounds.left, Math.min((bounds.width - width) / 2, document.documentElement.clientWidth - 16 - bounds.left - width));
    button.style.setProperty("--tooltip-left", `${Math.round(left)}px`);
  }
  for (const type of ["pointerover", "focusin"]) $("library-summary").addEventListener(type, (event) => {
    const button = event.target.closest(".action-total");
    if (!button || (event.relatedTarget instanceof Node && button.contains(event.relatedTarget))) return;
    $("library-summary").querySelectorAll(".action-total").forEach((item) => item.classList.toggle("tooltip-dismissed", item !== button));
    positionActionTooltip(button);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      $("library-summary").querySelectorAll(".action-total").forEach((button) => button.classList.add("tooltip-dismissed"));
    }
  });
  window.addEventListener("resize", () => {
    $("library-summary").querySelectorAll(".action-total").forEach(positionActionTooltip);
  });
  $("reload").addEventListener("click", () => loadProject());
  $("project-source").addEventListener("change", (event) => loadProject(event.target.value, {push: true}));
  for (const input of ["import-files", "import-folder"]) $(input).addEventListener("change", importFiles);
  const applyFilters = () => {
    if (!data) return;
    const visible = renderList();
    if (!visible.some((env) => env.name === selected?.name)) {
      stop();
      if (visible.length) selectEnvironment(visible[0]);
      else { selected = null; empty("No Matching Environments", "Clear your search or adjust the filters to continue."); }
    }
  };
  $("search").addEventListener("input", applyFilters);
  $("action-filters").addEventListener("change", applyFilters);
  $("environment-list").addEventListener("click", (event) => {
    const button = event.target.closest("[data-env]");
    if (button) selectEnvironment(data.environments.find((e) => e.name === button.dataset.env));
  });
  $("environment-content").addEventListener("click", (event) => {
    const node = event.target.closest("[data-step]");
    if (node) { setStep(Number(node.dataset.step)); return; }
    const control = event.target.closest("button");
    if (!control || !selected) return;
    if (control.id === "previous") setStep(step - 1);
    if (control.id === "next") setStep(step + 1);
    if (control.id === "retry-artifacts") renderStep();
    if (control.id === "play") {
      if (timer) { stop(); return; }
      if (step === selected.revisions.length) setStep(0);
      $("play").textContent = "Ⅱ Pause";
      $("play").setAttribute("aria-pressed", "true");
      $("play").classList.add("playing");
      timer = setInterval(() => {
        setStep(step + 1, true);
        if (step >= selected.revisions.length) stop();
      }, 2600);
    }
  });
  window.addEventListener("popstate", (event) => {
    const imported = imports.get(event.state?.importId);
    if (imported) {
      ++loadId;
      $("reload").disabled = false;
      $("environment-content").removeAttribute("aria-busy");
      useCatalog(imported, {syncURL: false});
    } else {
      loadProject(new URLSearchParams(location.search).get("source"), {syncURL: false});
    }
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) stop(); });
  loadProject(new URLSearchParams(location.search).get("source"));
})();
