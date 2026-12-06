'use strict';
const csrf = document.querySelector('meta[name="csrf-token"]').content;
const byId = id => document.getElementById(id);
const text = (id, value) => { const element = byId(id); if (element) element.textContent = value ?? '—'; };
async function api(path, body, method = 'POST') {
  const response = await fetch(path, {method, headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, ...(method !== 'GET' ? {body: JSON.stringify(body ?? {})} : {})});
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail || result));
  return result;
}
function notify(id, message, error = false) { text(id, message); byId(id).classList.toggle('error', error); }
function runId(run) { return typeof run === 'string' ? run : run.id || run.run_id; }
function node(tag, content, className) { const el = document.createElement(tag); if (content != null) el.textContent = content; if (className) el.className = className; return el; }
function details(label, content) { const el = node('details'); el.append(node('summary', label), node('pre', typeof content === 'string' ? content : JSON.stringify(content, null, 2))); return el; }
const importFile = byId('import-file');
if (importFile) importFile.addEventListener('change', async () => {
  const file = importFile.files[0]; if (!file) return;
  notify('import-message', 'Checking and importing bundle…');
  try {
    if (file.size > 64 * 1024 * 1024) throw new Error('Bundle exceeds the 64 MiB import limit.');
    const response = await fetch('/api/import', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: file});
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Import failed');
    const id = runId(result);
    location.href = id ? `/runs/${encodeURIComponent(id)}` : '/';
  } catch (error) { notify('import-message', error.message, true); importFile.value = ''; }
});
const form = byId('run-form');
if (form) {
  const config = () => {
    const data = Object.fromEntries(new FormData(form));
    for (const key of ['repeats', 'max_tokens', 'timeout_seconds', 'budget_usd']) data[key] = Number(data[key]);
    data.sample_ids = data.sample_ids.split(/[\n,]/).map(id => id.trim()).filter(Boolean);
    if (!data.judge_profile_id) data.judge_profile_id = null;
    return data;
  };
  let checked = null;
  const invalidate = () => { checked = null; byId('start-run').disabled = true; text('preflight-result', 'Configuration changed. Check readiness again.'); };
  form.addEventListener('input', invalidate);
  form.elements.pack_id.addEventListener('change', () => {
    form.elements.repeats.value = form.elements.pack_id.selectedOptions[0]?.dataset.repeats || 1; invalidate();
  });
  form.elements.repeats.value = form.elements.pack_id.selectedOptions[0]?.dataset.repeats || 1;
  byId('preflight').addEventListener('click', async () => {
    if (!form.reportValidity()) return;
    byId('preflight').disabled = true; byId('start-run').disabled = true; notify('form-message', '');
    const submitted = config();
    try {
      const result = await api('/api/preflight', submitted);
      const target = byId('preflight-result'); target.replaceChildren(node('p', result.ok ? 'Ready to run' : 'Preparation required', result.ok ? 'success' : 'error'));
      const list = node('ul');
      for (const message of [...(result.errors || []), ...(result.warnings || [])]) list.append(node('li', message));
      if (list.childNodes.length) target.append(list);
      if (result.ok && JSON.stringify(submitted) === JSON.stringify(config())) { checked = JSON.stringify(submitted); byId('start-run').disabled = false; }
    } catch (error) { notify('form-message', error.message, true); }
    finally { byId('preflight').disabled = false; }
  });
  form.addEventListener('submit', async event => {
    event.preventDefault(); if (!form.reportValidity()) return;
    const submitted = config(); if (JSON.stringify(submitted) !== checked) { invalidate(); return; }
    byId('start-run').disabled = true; notify('form-message', 'Starting run…');
    try { const result = await api('/api/runs', submitted); location.href = `/runs/${encodeURIComponent(runId(result))}`; }
    catch (error) { notify('form-message', error.message, true); invalidate(); }
  });
}
const runRoot = byId('run-detail');
if (runRoot) {
  const id = runRoot.dataset.runId;
  let timer;
  const pick = (object, keys, fallback = '—') => { for (const key of keys) if (object[key] != null) return object[key]; return fallback; };
  const money = value => value == null ? 'Unknown' : `$${Number(value).toFixed(4)}`;
  function render(run) {
    const summary = run.summary || {}; const budget = run.budget || summary.budget || {}; const attempts = run.attempts || []; const grades = run.grades || [];
    text('run-status', run.status);
    text('metric-progress', `${pick(summary, ['completed', 'completed_rollouts', 'completed_samples'])} / ${pick(summary, ['total', 'expected_rollouts', 'total_rollouts'])}`);
    const gateMetric = summary.metric_kind === 'deterministic_gate';
    text('success-label', gateMetric ? 'Deterministic gates passed' : 'Successful');
    text('success-detail', gateMetric ? 'Format and citation checks only' : 'Recorded native task outcomes');
    text('metric-success', pick(summary, gateMetric ? ['deterministic_passed', 'successes'] : ['successes', 'successful', 'successful_rollouts']));
    text('metric-failure', pick(summary, ['failures']));
    text('failure-detail', `${gateMetric ? `${pick(summary, ['deterministic_failed'], 0)} gate · ` : ''}${pick(summary, ['candidate_failures'], 0)} candidate · ${pick(summary, ['infrastructure_failures'], 0)} infrastructure · ${pick(summary, ['judge_failures'], 0)} judge`);
    text('metric-spend', money(pick(budget, ['spent_usd', 'spent', 'settled_usd'], null)));
    text('budget-detail', `Reserved ${money(pick(budget, ['reserved_usd', 'reserved'], null))} · limit ${money(pick(budget, ['limit_usd', 'budget_usd', 'limit'], null))}`);
    const coverage = byId('coverage-details'); coverage.replaceChildren();
    const line = node('div', null, 'coverage-line');
    for (const [label, keys] of [['Unscored', ['unscored', 'unscored_rollouts']], ['Unique rollouts', ['rollouts', 'unique_rollouts', 'total_rollouts']], ['Coverage', ['coverage']]]) {
      const value = pick(summary, keys); line.append(node('span', `${label}: ${typeof value === 'object' ? JSON.stringify(value) : label === 'Coverage' && typeof value === 'number' ? `${(value * 100).toFixed(1)}%` : value}`));
    }
    coverage.append(line);
    if (summary.metric_kind === 'deterministic_gate') coverage.append(node('p', 'Deterministic gate passes establish format and citation coverage, not correctness or subjective quality.', 'hint'));
    if (summary.subjective_means && Object.keys(summary.subjective_means).length) coverage.append(details('Subjective rubric means', summary.subjective_means));
    if (summary.metrics) coverage.append(details('Native benchmark metrics', summary.metrics));
    const scores = byId('score-details'); scores.replaceChildren();
    if (!grades.length) scores.append(node('p', 'No judge results recorded. Subjective scores are unavailable.', 'subtle'));
    grades.forEach(grade => { const result = grade.result || grade; const el = node('div', null, 'score-item'); el.append(node('strong', `${result.judge_id || 'Judge'} · ${result.status || 'Graded'}`), node('span', result.scores && Object.keys(result.scores).length ? Object.entries(result.scores).map(([key, value]) => `${key}: ${value ?? 'unavailable'}`).join(' · ') : `Score: ${pick(result, ['score', 'composite', 'value'], 'unavailable')}`), details('Grade record', grade)); scores.append(el); });
    const rows = byId('attempt-rows'); rows.replaceChildren(); byId('attempt-empty').hidden = attempts.length > 0;
    attempts.forEach(attempt => {
      const row = node('tr'); row.append(node('td', attempt.sample_id), node('td', Number(attempt.repeat_index || 0) + 1), node('td', attempt.status));
      const usage = node('td', null, 'usage-cell');
      if (attempt.usage && Object.keys(attempt.usage).length) {
        const record = attempt.usage;
        const tokens = value => typeof value === 'number' ? value.toLocaleString() : 'unknown';
        usage.append(node('span', `${tokens(record.input_tokens)} in / ${tokens(record.output_tokens)} out`));
        usage.append(node('small', `${typeof record.wall_time_s === 'number' ? `${record.wall_time_s.toFixed(2)}s` : 'Latency unrecorded'} · API ${money(record.api_cost_usd)}`));
        if (typeof record.list_price_usd === 'number') usage.append(node('small', `Complimentary tokens · list price ${money(record.list_price_usd)}`));
        if (record.compute_cost_usd == null) usage.append(node('small', 'Compute cost unmeasured'));
        usage.append(details('Usage details', record));
      } else usage.append(node('span', 'Unrecorded'));
      row.append(usage);
      const evidence = node('td', null, 'evidence-text'); if (attempt.error) evidence.append(node('p', attempt.error, 'error'));
      if (attempt.output) evidence.append(details('Complete candidate output', attempt.output));
      evidence.append(details('Attempt record', attempt)); row.append(evidence); rows.append(row);
    });
    const artifacts = byId('artifact-details'); artifacts.replaceChildren();
    artifacts.append(node('p', `Evidence class: ${(run.config || {}).evidence_class || run.evidence_class || 'unrecorded'}`));
    if (run.logs?.length) { const list = node('ul', null, 'artifact-list'); run.logs.forEach(log => list.append(node('li', typeof log === 'string' ? log : JSON.stringify(log)))); artifacts.append(list); }
    if (run.read_only) artifacts.append(node('p', 'Imported evidence is a read-only archive. Its recorded provenance and scores are preserved.'));
    if (run.provenance) artifacts.append(details('Imported provenance', run.provenance));
    if (run.viewer_command) artifacts.append(details('Start the local Inspect viewer', run.viewer_command));
    const viewer = byId('viewer-link'); viewer.hidden = true;
    if (run.viewer_url) {
      try { const url = new URL(run.viewer_url, location.href); if (['http:', 'https:'].includes(url.protocol) && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) { viewer.href = url.href; viewer.hidden = false; } } catch (_) { /* No link for invalid URLs. */ }
    }
    const errors = [run.error, ...(run.errors || [])].filter(Boolean); byId('run-errors').hidden = !errors.length; const errorTarget = byId('error-details'); errorTarget.replaceChildren(); errors.forEach(error => errorTarget.append(node('pre', typeof error === 'string' ? error : JSON.stringify(error))));
    const active = ['pending', 'queued', 'running', 'grading', 'cancelling'].includes(run.status);
    byId('cancel-run').disabled = !active; byId('resume-run').disabled = Boolean(run.read_only) || active || ['completed', 'imported', 'archived'].includes(run.status); byId('regrade-run').disabled = Boolean(run.read_only) || active || !attempts.length;
    clearTimeout(timer); if (active) timer = setTimeout(refresh, 1500);
  }
  async function refresh() { try { render(await api(`/api/runs/${encodeURIComponent(id)}`, null, 'GET')); } catch (error) { notify('action-message', error.message, true); } }
  for (const action of ['cancel', 'resume', 'regrade']) byId(`${action}-run`).addEventListener('click', async () => {
    byId(`${action}-run`).disabled = true; notify('action-message', `${action === 'regrade' ? 'Regrading' : action === 'resume' ? 'Resuming' : 'Cancelling'}…`);
    const body = action === 'regrade' ? {judge_profile: byId('regrade-profile').value || null} : {};
    try { await api(`/api/runs/${encodeURIComponent(id)}/${action === 'regrade' ? 'grade' : action}`, body); notify('action-message', 'Request recorded.'); await refresh(); }
    catch (error) { notify('action-message', error.message, true); await refresh(); }
  });
  refresh();
}
