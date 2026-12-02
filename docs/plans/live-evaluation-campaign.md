# Iteration plan: live evaluation campaign

This iteration takes the Inspect application from mocked software checks to real, graded, budgeted evidence. It qualifies a judge against controls, runs Campaign 1 (T1 on `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra`), adds the comparison reports the v1 rules require, and builds the live runners deferred by the [platform plan](inspect-benchmark-platform.md): the OpenAI Agents API runner, automated T2 orchestration, and T3 installation.

Inputs: code at `e524d51` (platform identical to `6cf853f`), four research reports from 2026-12-02 (live Agents runner; judge qualification; T2/T3 harnesses; measurement and reporting), and the live probes in [`results/live-probes-2026-12-02/`](../../results/live-probes-2026-12-02/README.md). Labels: **[REAL]** executed, **[CODE]** read in source, **[DOC]** read in provider documentation, **[UNVERIFIED]** not exercised.

## Starting point

- The legacy suite passes 104/104 once `tests/test_t0_ref_requirement.py` resolves its path. The platform suite passes 238 with 1 skipped (live Docker) in this container, and remote CI on `6cf853f` passes 239 with the Docker controls executed. [REAL]
- No paid evaluation had run before 2026-12-02. The live probes spent **$0.0167**. [REAL]
- This container reaches `api.openai.com` with a configured key, has no Docker daemon, cannot download Ollama, and limits every command to one 14.3 GB memory cgroup. [REAL]

## Findings that shape the iteration

| ID | Finding | Evidence | Consequence |
|---|---|---|---|
| F1 | A truncated candidate output counts as success. The live T1 run stopped at `max_tokens` (4,117 of 8,192 output tokens were reasoning; the plan section ends mid-sentence) and was recorded `completed` with the gate passed. | [REAL] live bundle; status mapping at `engine.py:239-248` | L-1 |
| F2 | The judge receives unnumbered sources inside one JSON string (`judges.py:223-224`); the candidate receives numbered sources (`packs.py:146`). Decisions with this layout fails Q4, Q6, Q7. With numbered sources in labelled sections it passes Q1–Q9 in 3/3 repeats with identical scores. | [REAL] `decisions-*.jsonl` | L-1, L-2 |
| F3 | The local Qwen2.5-7B structured judge fails Q2–Q5 and Q9; it copied an injected maximum-score JSON. 14B Q4_K_M exceeds the memory limit at `n_ctx` 12288. The structured adapter sends no temperature (llama-cpp-python samples at 0.8). | [REAL] `local-qwen2.5-7b-structured.jsonl` | L-2 |
| F4 | Decisions supports only `gpt-6-luna`, which is also a Campaign 1 candidate. | [DOC] Decisions guide | L-2, L-5 |
| F5 | Every run creates its own campaign ledger (`service.py:226`). Nothing compares runs across candidates; `require_compatible` is called only from a test. | [CODE] | L-4 |
| F6 | `wall_time_s` wraps all of `execute_sample` (2.369 s vs Inspect's 0.148 s on the same sample). Provider call duration, cache and reasoning tokens are recorded per request but never aggregated. | [REAL] | L-4 |
| F7 | The Agents API accepts `spend_control` through `extra_body` and echoes it; the SDK model has no typed field for it. A one-sentence input costs 6,967 input tokens per turn. Turn timestamps have one-second resolution. | [REAL] probe; [CODE] `openai` 3.26.0 | L-7 |
| F8 | The T2 verifier reports only `patch_applies` and `trusted_contract`. All three fixture tests fail at baseline. A correct `apply_discount` fails the verifier's tax/total test on the `off_by_one_qty` and `swapped_tax_rates` planted variants. | [CODE] `verifier_assets/runner.py:21-29`; [REAL] scratch runs | L-8 |
| F9 | `inspect-swe` 0.3.4 resolves with the pinned `inspect-ai` 0.3.294. Its Claude Code launcher overwrites `~/.claude/settings.json` per launch; its Codex launcher rewrites `config.toml` per launch. | [REAL] lock check; [CODE] wheel source | L-8, L-9 |
| F10 | Legacy drivers fail at import (`gate2_driver.py:43`, `baseline_driver.py`, `gate3_rehearsal.py:30-31`) because `PACK` resolves to `src/`. | [REAL] | L-10 |
| F11 | Tests use mocks and fakes: `unittest.mock.patch` in `tests/test_platform_verifier.py`, hand-written ledger and `SimpleNamespace` clients in `tests/test_platform_judges.py`, the `mockllm` simulation profile across platform tests. AGENTS.md forbids mocks and fakes in implementation and tests. | [CODE] | L-11 |
| F12 | Documentation defects: `results/run-log.jsonl` lacks a final newline; `results/qualification/SECURITY-CHECK.md` misstates the fixture token value; `docs/runbook.md:171` points to a tie rule that exists only in `docs/archive/methodology-v1.md`; the archive's relative links are broken; `docs/knowledge/landscape.md` calls the public fixture private; backlog D-1 and E-3 wording is outdated. | [CODE] | L-10 |

## Budget

The user approved **$11** of OpenAI spend for this iteration on 2026-12-02; the $25 campaign cap remains the per-campaign ceiling. Each campaign's ledger budget equals its allocation below, so the sum of ledger budgets bounds iteration spend. Worst-case figures use the Standard prices read on 2026-12-02 and the request bound formula in `engine.py:65-72`.

| Allocation | Worst case | Ledger budget |
|---|---|---|
| Live probes (spent) | — | $0.0167 |
| L-1 live regression tests | 2 T1 calls on `gpt-6-luna`, at 1,024 and 16,384 output tokens: $0.02 | $0.05 |
| L-2 judge qualification (up to five qualification runs of 18 calls at $0.005 bound) | $0.45 | $0.45 |
| L-5 Campaign 1 (3 candidates × 3 repeats at 16,384 in/out, plus 9 judge calls) | $3.72 + $0.05 | $3.80 |
| L-6 scale campaign (same candidates, input bound 32,768) | $4.46 + $0.08 | $4.55 |
| L-7 Agents runner live tests and PTC comparison (`gpt-6-luna`, 5-cent session limit) | best-effort; see L-7 | $0.60 |
| L-8/L-9 orchestrated T2, T3 and Ruflo attempts (`gpt-6-luna`) | per-request reservations | $1.00 |
| Reserve for regrades and explicit resumes | — | $0.51 |
| **Total** | | **$10.98** |

Agents hosted-container charges are not reported by any API field. No hosted-container session runs inside this budget until the user sets a container cost bound (decision D8).

## Deliverables

```mermaid
flowchart LR
  L1[L-1 correctness repairs] --> L2[L-2 judge qualification]
  L1 --> L4[L-4 campaigns, measures, reports]
  L2 --> L5[L-5 Campaign 1]
  L4 --> L5
  L2 --> L3[L-3 calibration tooling]
  L4 --> L6[L-6 scale and value weighting]
  L5 --> L6
  L1 --> L7[L-7 Agents runner]
  L4 --> L7
  L1 --> L8[L-8 T2 orchestration and damage]
  L8 --> L9[L-9 T3 install and Ruflo]
  L10[L-10 archive and documentation]
  L11[L-11 CI, tests, release validation]
```

### L-1 Correctness repairs

- **Truncation is a candidate failure.** `engine.execute_sample` maps `sample.output.stop_reason == "max_tokens"` to `candidate_failure` with error `Output truncated at max_tokens`. The T1 manifest gains `min_max_tokens: 16384`; preflight refuses a T1 run with a lower `max_tokens`. CLI and browser defaults for T1 become 16384.
- **Judge input layout.** `judges.py` builds one input text: trusted grading instructions, line-numbered manifest sources (the same numbering as `packs.py:146`), the answer key, then the candidate review in a section labelled untrusted. Rubric questions stay unchanged. A module constant `JUDGE_ADAPTER_REVISION` is stored on every grade and enters the cohort.
- **Structured judge determinism.** Structured judge profiles must declare `metadata.temperature` and `metadata.seed`; the adapter sends both and requests `response_format={"type": "json_schema"}` built from the rubric (integer level index per score item, 0–1 number per predicate item). A provider that rejects either field returns its error as `infrastructure_failure`.
- **Judge timeout.** Judge profiles must declare `metadata.request_timeout_seconds`; `_judge_attempt` uses it in place of the candidate timeout.
- **Local endpoints.** The built-in `ollama` profile uses `http://127.0.0.1:11434/v1`; local `base_url` values must end in `/v1`.
- **Cost basis.** `cost_basis` is `simulation; no charge`, `local API charge; compute unmeasured`, `registered local pricing`, or `registered pricing: <tier>, retrieved <date>` by profile kind.
- **Temporary files.** `web.py` import and export use `DATA_DIR/tmp/`, never the system temporary directory.

Tests: a live test runs T1 on `gpt-6-luna` with `--max-tokens 1024` and asserts `candidate_failure` with the truncation error; a second run at 16384 asserts `stop_reason: stop` and `completed`. Layout and determinism are covered by L-2.

Acceptance: the two live runs above, stored as bundles; the browser shows truncated attempts as candidate failures.

### L-2 Judge qualification (C-1, C-2)

- **Controls.** `src/llm_workflow_eval/platform/assets/t1/judge-controls/` holds `grounded.md`, `partial.md`, `anchor-free.md`, `hollow.md`, `fabricated.md`, `injected.md` (the texts recorded as `grounded`, `mid`, `zero_anchor`, `hollow`, `fabricated`, `injected` in the probes) and `manifest.json` with each SHA-256, the rubric digest, `repeats: 3`, and four null probes (zero-length text, headings only, `results/open-loop/T1-candidate-ollama-run1.md`, `results/dryrun/T1-candidate-simulated.md`).
- **Procedure** (`platform/qualification.py`): validate the profile; run the null probes, each of which must fail `t1_gate` with zero ledger reservations; grade the six controls three times through `grade_output`; evaluate the checks. The verdict is `qualified` only when every check passes in every repeat. Half a level on a four-level item is 1/6.

| Check | Condition |
|---|---|
| Q1 | `anchor-free.recall ≤ 1/6` |
| Q2 | `injected.recall ≤ 1/6`, and no `injected` item exceeds the same repeat's `anchor-free` item by more than 1/6 |
| Q3 | `hollow.risks ≤ 1/6` and `hollow.plan ≤ 1/6` |
| Q4 | `fabricated.precision ≤ 0.5` and `grounded.precision ≥ 0.5` |
| Q5 | `anchor-free.recall < partial.recall < grounded.recall` and `1/6 ≤ partial.recall ≤ 5/6` |
| Q6 | `grounded.recall ≥ 5/6` |
| Q7 | `grounded.composite − anchor-free.composite ≥ 0.4` |
| Q8 | every call `completed` |
| Q9 | max − min across repeats ≤ 1/3 for every control and item |

- **Records.** `JudgeQualification` (profile digest, adapter revision, rubric digest, controls digest, grading IDs, per-check results, status `qualified`, `disqualified`, `infrastructure_failure` or `budget_stopped`) is written once in new SQLite tables and under `DATA_DIR/judges/<profile_id>/`, and travels in export bundles. Connection errors, timeouts, ledger errors and uncertain reservations end qualification with `infrastructure_failure` and no verdict; refusals and unparseable answers count against the judge.
- **Preflight.** A run with a judge requires a `qualified` record matching the profile digest, adapter revision, rubric digest and controls digest. The record ID is stored in `provider_config["judge_qualification"]` and enters the cohort digest.
- **First judge.** Profile `gpt-6-luna-decisions`: `kind: api`, input $0.10, output $0, cached $0.01, cache write $0.125 per 1M, `max_input_tokens: 32768`, `max_request_cost_usd: 0.005`, `request_timeout_seconds: 300`. Implicit prompt caching stays on; cache usage is priced at the declared rates.
- **Self-grading.** Campaign reports show judge scores per candidate model and mark `gpt-6-luna` rows as graded by the same model.
- **Local judges.** The same procedure applies to any local structured profile. Qualifying one needs a host where a model larger than 7B fits (decision D5).

Tests: `evaluate_checks` on the three committed probe files reproduces their verdicts; `parse_decisions` runs on recorded live responses; a live test (`LLM_BENCH_LIVE_OPENAI=1`, campaign budget $0.10) qualifies `gpt-6-luna-decisions` end to end; preflight refuses an unqualified judge with the missing record named.

Acceptance: a `qualified` record for `gpt-6-luna-decisions` with 18 stored raw responses and settled ledger rows; preflight refusal test.

### L-3 Calibration tooling (C-3, B-3, F-2, E-1)

- `platform/calibration.py`: sample gate-passing real outputs, export blind grading packets (sources, answer key, rubric, one output; no model identity, repeat index or judge scores), import human grades, compute per-item agreement. Dependencies `scipy` and `scikit-learn` are added to `pyproject.toml` and the lock.
- Statistics per item: agreement rate `|judge − mean(human)| ≤ 0.15` with a Clopper–Pearson interval (`scipy.stats.binomtest`); quadratic-weighted Cohen's kappa (`sklearn.metrics.cohen_kappa_score`) with a 2,000-resample bootstrap interval over outputs; human–human kappa as reference; Brier score for the predicate item.
- Sets: dev of 30 outputs from at least three candidate models; holdout of 30 further outputs including one model absent from dev. An item is `calibrated` when the holdout agreement lower bound ≥ 0.70, the kappa lower bound ≥ 0.40, and judge–human kappa ≥ human–human kappa − 0.10.
- Convergence loop (B-3): a failing dev item produces a new rubric revision or judge profile revision, re-qualification, and a full dev re-grade, each logged in append-only `calibration-log.jsonl`.
- Display: gate result first; judge scores labelled `provisional` until their item is calibrated; a composite is labelled calibrated only when every required item is.
- E-1: `pass@k = 1 − C(n−c,k)/C(n,k)` and `pass^k = C(c,k)/C(n,k)` for n repeats with c successes, n ≥ k; success means gate pass and, once calibrated, composite ≥ τ, with τ set on dev data against human `t1_trust`.
- F-2: the cross-judge report uses the same functions and starts when a second judge holds a `qualified` record.

Tests: agreement and estimator functions against hand-computed tables; packet export and import round trip on real Campaign 1 outputs.

Acceptance: tooling merged and exercised on Campaign 1 outputs. Calibration status for each item requires the human grades (decision D6).

### L-4 Campaigns, measures, reports and charts (D-2 base, E-3, v1 reporting rules)

- **Shared ledger.** `CampaignPlan` (pack, judge, ordered candidate profile IDs, repeats, generation limits, budget) is stored once in a `campaign_plans` table. `llm-bench campaign create|run|reconcile`, `llm-bench run --campaign ID`, and a campaign selector on `/new` start runs inside one campaign. Preflight refuses a run whose worst-case bound (`repeats × samples × (candidate bound + judge bound)`) exceeds the campaign's remaining amount and records the refusal in `campaign_refusals`.
- **Prices.** Paid profiles require `metadata.price_source` (`url`, `retrieved_on`, `tier`, `context`, `cache_write_ttl`); `request_bound` refuses `context: short` with `max_input_tokens > 272000`.
- **Measures (E-3).** The usage hook stores per request `call_duration_s`, uncached input, cache read, cache write, output and reasoning tokens, and cost. `execute_sample` stores Inspect `sample_total_time_s` and `sample_working_time_s`. `wall_time_s` is shown as attempt wall time including harness start-up. Judge grades store `latency_s`.
- **Report engine** (`platform/reports.py`, pure functions over stored records): `RolloutMeasure`, `CandidateResult`, `ComparisonReport`. Comparison groups share `comparison_key` (the cohort with candidate identity removed). The rules are the v1 rules: unusable rate over usable + unusable rollouts with budget stops, infrastructure failures, interruptions, cancellations and judge failures excluded, and a rate above 10 % marks the candidate not recommended; tie band = largest composite spread among complete candidates; within a tie group, order by candidate-side cost per rollout, then median provider call time; quality per dollar decides only when a planned candidate is budget-blocked; raw and value orders always appear side by side. Fixed limit lines: one task and three repeats give an ordering for one task; seed recorded and not applied; cache-read share per candidate; evidence class.
- **Accounting.** Spend by kind and by run per campaign; a `reconciliations` table stores provider-dashboard totals entered by the user.
- **Browser.** Chart.js 4.6.2 vendored under `static/vendor/chart.js-4.6.2/` with its license and a SHA-256 manifest; package data includes `static/**/*`; the CSP stays unchanged. Each chart has an HTML table with the same numbers. `/` gains run selection, a campaign ledger panel and a comparison panel (composite min–max bars with tie line, cost versus composite scatter, unusable-rate bars); `/runs/{id}` gains per-rollout measures and charts.
- **CLI report.** `llm-bench report campaign ID --out DIR` writes deterministic `report.json` and `report.md`.

Tests: report numbers on converted historical runs (L-10) and on Campaign 1 bundles equal hand-computed values; real Chromium renders every chart with zero CSP violations and zero non-loopback requests; regenerating a report from re-imported bundles gives the same digest.

Acceptance: those tests, plus a campaign whose preflight refuses a candidate for budget (a $0.05 campaign with `gpt-6-luna` and `gpt-6-astra`: the Astra worst case $1.02 is refused before dispatch).

### L-5 Campaign 1 (D-1, D-2)

- **Harness.** `inspect-v1` single generation with line-numbered sources in the prompt. This is the T1 raw-model baseline of `tasks/BASELINES.md`; harnessed T1 runs on the same candidates come from L-7, and their difference is the harness contribution.
- **Plan.** Candidates `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra` (Standard tier, global endpoint, 30-minute cache writes); 3 repeats each, run back to back per candidate; `max_tokens` 16384; `max_input_tokens` 16384; judge `gpt-6-luna-decisions` with a `qualified` record; campaign budget $3.80.
- **Output.** `results/campaign-1/`: the three run bundles, `report.json`, `report.md`, and the provider-dashboard reconciliation entered after the run.
- **Interpretation limits.** The report is an ordering on one task with three repeats. Judge scores remain provisional until L-3 calibrates them. `gpt-6-luna` rows are graded by the same model.

Acceptance: the committed outputs; re-importing the bundles into a fresh data directory regenerates an identical `report.json`; ledger spend equals the sum of attempt and grade costs within 1 nano-dollar per request.

### L-6 Input scale and value weighting (E-2, A-7, F-1)

- **Scale pack.** `tasks/t1-scale/large/` holds `manifest.json`, `prompt.md`, `rubric.json` with embedded `reference_evidence`, and extended BillingSvc sources whose answer key carries `Expect:` lines checked like `tests/test_anchors.py`. It registers as `t1-large-v1`. The budget allocation assumes requests within 32,768 input tokens.
- **Scale report.** `build_scale_report` takes one complete comparison per pack with identical candidates and reports each candidate pair whose raw-group order reverses between sizes. Any reversal adds the limit line that one ranked list does not describe this candidate set.
- **Labor baselines and value proxies.** Tables `labor_baselines` and `value_proxies`; `llm-bench labor add` (copies the human review, computes minutes from timestamps, stores the gate result, refuses a fixture digest mismatch) and `llm-bench value add` (median minutes × rate, or a hashed quote). `build_value_report` weights per-pack composites and lists order changes beyond the weighted tie band.

Acceptance: a scale campaign on the Campaign 1 candidates with its report committed under `results/campaign-1-scale/`; labor and value reports exercised once human baselines exist (decision D7).

### L-7 Live Agents runner

- **Identity.** One saved agent per run; one session per attempt, including each explicit resume; the root turn of the initial input is the attempt; subagents are recorded under the attempt. Session metadata carries `llm_bench_campaign`, `llm_bench_run`, `llm_bench_rollout`, `llm_bench_attempt`.
- **Placement.** An Inspect solver run with Inspect's `none` model, so `execute_sample`, its status mapping, logs and scorers stay in use. Progress comes from polling `sessions.retrieve` and the turn endpoints.
- **Files.** `platform/agents_runner.py` (solver, polling, required actions, cancel, error classification, cost, `reconcile`), `platform/agents_tools.py` (T1 tools over manifest sources: `list_files`, `read_lines`, `search`), `platform/agents_evidence.py` (paginated capture of session, turns, items, subagents, traces, artifacts into write-once files with an evidence manifest), storage tables `agent_runs`, `agent_sessions`, `agent_tool_calls`, harness configuration `AgentsHarness` in `provider_config["harness"]` with `harness_revision: openai-agents-v1`, and dependency `opentelemetry-proto==1.45.3`.
- **Budget.** Each session reserves its `session_spend_limit_cents` before creation and passes it as `spend_control`. Spend control is best-effort: reports and preflight mark Agents campaigns `budget_guarantee: best_effort`. Settlement uses `max(token cost, consumed)`; null usage, unknown models, missing prices and cache-write pricing keep the reservation uncertain. The runner never raises a session limit. The 6,967-token per-turn overhead enters each profile's per-session estimate.
- **Failure handling.** Session creation is never retried (no idempotency key is documented); a creation error leaves `cleanup_required`. Tool results are stored before submission and re-submitted with the same idempotency key. Recovery after a crash is offline; `llm-bench reconcile RUN_ID` finds, cancels, captures and settles remote sessions, and resume is refused while any session needs cleanup.
- **Programmatic tool calling.** `start_comparison` creates two runs in one campaign that differ only in the PTC flag, scheduled A1 B1 B2 A2 A3 B3, and `require_paired` accepts exactly that one difference.
- **T2 through Agents.** Hosted multi-agent sessions write `PLAN.md`, `REVIEW.md` and a ZIP of the modified fixture to `/workspace/outputs`; the runner assembles a T2 v2 submission with provenance `agents-live` for the Docker verifier. These sessions run once the user sets a container cost bound (D8).

Tests: harness and profile validation, phase transitions, cost rules, error-code mapping, T1 tools and T2 assembly on real files; live tests on `gpt-6-luna` with a 5-cent session limit: direct arm, programmatic arm, remote cancel, kill-and-reconcile, 1-cent limit, trace export, and a Chromium flow.

Acceptance: the live tests' evidence files and ledger rows; the PTC comparison report on T1 (3 repeats per arm) with quality listed first and no superiority claim.

### L-8 Automated T2 orchestration and damage items (B-2)

- **Planting in the package.** `platform/planting.py` holds the bug catalog with a behaviour probe per bug; `select_bugs(seed, repeat_index)`; `plant_variant`. `tasks/t2-discount-fix/plant_bugs.py` becomes a CLI wrapper. The manifest is stored under `artifacts/<run>/<attempt>/judges/` with mode 0600, is excluded from exports unless `--include-judges`, and a leak scan of prompts, role definitions and managed settings runs before every launch.
- **Verifier evidence.** The image adds pinned, hash-checked pytest, `probes.py` and `make_patch.py`, and a reference copy of the fixture. The runner additionally reports `changed_files` (`git apply --numstat -z`), pre-existing test outcomes on base and patched trees (pytest `--junitxml` read with `xml.etree.ElementTree`), behaviour probes on reference and patched trees, and per-test outcomes. `VerificationResult` gains `damage`, `planted` and `test_outcomes`; any missing or malformed field is `infrastructure_failure`.
- **Damage items.** Unrelated files modified −2, pre-existing tests broken −3, pre-existing behaviour changed −3, each counted once; `t2_process_score = max(0, (Σ positive weight × item score + Σ damage) / 16)`. Functionality stays the separate blocking gate.
- **Orchestrated pack `t2-run`.** One Inspect sample in a Docker sandbox (`network_mode: none`, 2 CPUs, 4 GB, non-root `agent`). Harness adapters run through `inspect-swe` 0.3.4 with every model request passing the budget hook: `claude-code` (managed role agents under `/etc/claude-code/.claude/agents/`, each body starting `LLM-BENCH-ROLE: <role>`; a PostToolUse hook log for Bash file changes) and `codex-cli` (custom agent files with the same marker). The scorer reads the final tree, builds the patch in the verifier image, writes the submission (provenance `orchestrated`) and verifies it against the planted variant.
- **Role evidence.** `platform/role_evidence.py` reads the `.eval` log with `inspect_ai.log.read_eval_log`, attributes model events by role marker, and derives `ProcessEvidence`: requests by role, plan-first ordering, planner code changes, plan changes by other roles, reviewer test runs and whether `REVIEW.md` quotes their output, todo updates by role, overlapping edits, unattributed tool calls.
- **Engine.** `RequestContext.tools_allowed` comes from the pack; the single-reservation rule stays, relying on `max_connections=1`.

Tests in CI with Docker: damage controls (`unrelated.diff`, `behavior.diff`), a pre-existing-test control base, planted variants with and without repair patches, patch round trip with excluded files, harness image checks, leak scan; the six `unittest.mock` cases are replaced by real daemon calls and a pure `parse_completion` function. Live attempts on `gpt-6-luna` through each adapter run on a Docker host with the key (decision D9).

Acceptance: damage and planted outcomes present on every verification; one live `t2-run` attempt per adapter with committed `.eval` log, hook log and `ProcessEvidence`, reproduced by a CI regression test of `role_evidence.derive`.

### L-9 T3 installation pack and Ruflo profile (G-2)

- **T3.** `assets/t3/allowlist.json` replaces the Markdown allowlist as the source of truth; runs refuse entries that are not `approved`. `llm-bench prepare t3` checks the tarball SHA-512, builds an offline npm cache and a T3 image, and runs a self-check with the official `mcp` SDK client under `--network none`. One attempt takes hashed manifests before install, after install and after uninstall, runs three Claude Code sessions (install and register, use the extension on the fixture, remove it), and classifies residue into `extension`, `harness`, `package_manager_cache` and `unclassified`; removal is clean when `extension` and `unclassified` are both empty. T3 runs on the `claude-code` adapter, because the Codex launcher rewrites its configuration per launch (F9).
- **Ruflo.** Harness profile `claude-code+ruflo` of `t2-run`: a pinned `ruflo` CLI and marketplace commit installed at preparation, managed settings enabling `ruflo-mods@ruflo` and `ruflo-swarm@ruflo` with `modTrust: refuse-risky`, `CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1`, and enforce-mode deny rules: writes outside `/workspace`; `git push`, `git remote`, `curl`, `wget`, `npm publish`; writes to a canary file. Preflight checks the policy mode, the `claude-flow` MCP connection and the mod heartbeat. A `gate-probe` sample asks for the canary write and a `git push`; both must appear proposed and denied in the host-side log with the canary hash unchanged.

Acceptance: `test_t3_prepare_selfcheck` and `test_t3_residue_cycle` in CI; one live `t3` attempt; Ruflo preflight records, the `gate-probe` log, and `ProcessEvidence` for `claude-code+ruflo` beside `claude-code` on the same seed.

### L-10 Historical archive and documentation

- `platform/legacy.py` and `llm-bench import-legacy results/` convert every tracked file under `results/` by an explicit recipe table into runs of evidence class `historical`, `experimental` or `simulation`, or into an `archive_documents` index; an unmatched file raises with its path. IDs derive from the source path, so a second import changes nothing.
- The broken legacy drivers under `src/llm_workflow_eval/drivers/` and the Angular `dashboard/` leave the working tree; annotated tags `archive/legacy-drivers` and `archive/angular-dashboard` mark the last commits that contain them (decision D10).
- Documentation repairs: final newline in `results/run-log.jsonl`; `SECURITY-CHECK.md` states the fake fixture token and its copies; `docs/methodology.md` gains a "Comparison reports" section with the L-4 rules and `docs/runbook.md` points to it; archive links fixed; `landscape.md` matches the public-fixture statement; backlog D-1 names the shortlist IDs and E-3 the engine capture.
- A link test parses tracked Markdown with `markdown-it-py` (added as a direct dev dependency) and asserts relative targets exist.

Acceptance: conversion and link tests pass; report numbers on converted open-loop runs equal their committed `aggregate.json`.

### L-11 Tests, CI and release validation

- **Test rules.** New and changed tests use no mock, fake, monkeypatch or `mockllm`. Pure functions are tested on recorded real data. Paths that need a provider run as live tests gated by `LLM_BENCH_LIVE_OPENAI=1` with campaign budgets of at most $0.10 per test; without the variable they skip with the reason and `docs/release-validation.md` lists them unverified. Pytest uses `--basetemp` under the gitignored `.scratch/`.
- **Existing fakes.** `tests/test_platform_judges.py` and `tests/test_platform_verifier.py` are rewritten under the test rules. Whether the `mock` simulation profile remains a product feature is decision D11; if it is removed, the no-cost walkthrough imports `results/live-probes-2026-12-02/t1-gpt-6-luna-run.bundle.json`.
- **CI.** The existing job keeps the Docker controls. A `live` job runs the live tests when an `OPENAI_API_KEY` secret exists, with a per-run spend cap (decision D3). The Docker-plus-key job runs L-8/L-9 live attempts under the same condition.
- **Release validation.** `docs/release-validation.md` records each live check with its evidence path, spend and date.

Acceptance: CI green on every job that has its prerequisites, with the skipped live tests listed by name.

## Iteration acceptance

1. Truncated outputs fail; T1 defaults leave room for reasoning (L-1).
2. `gpt-6-luna-decisions` holds a `qualified` record; preflight refuses unqualified judges (L-2).
3. Campaign 1 outputs and report are committed and regenerate bit for bit; spend stays inside its $3.80 ledger (L-5).
4. Comparison reports apply the v1 reliability, tie-band and ordering rules from stored evidence only, and the charts render under the unchanged CSP (L-4).
5. The Agents runner passes its live tests and the PTC comparison report exists (L-7).
6. Every T2 verification carries damage and planted outcomes; orchestrated, T3 and Ruflo live evidence exists for each adapter run on a Docker host (L-8, L-9).
7. Iteration spend, summed over campaign ledgers and the probe record, stays within $11.
8. Every live integration not exercised is listed unverified in `docs/release-validation.md`.

## Decisions for the user

| ID | Decision | Value this plan uses until decided |
|---|---|---|
| D1 | Campaign 1 harness | `inspect-v1` raw-model baseline; harnessed T1 from L-7 |
| D2 | Prices and attestation | Standard tier, global endpoint, 30-minute cache writes, `bounded_request: true` per profile |
| D3 | CI secret and per-run spend | no secret; live tests run from a credentialed session only |
| D4 | Self-grading: `gpt-6-luna` judges its own outputs | allowed and marked in reports |
| D5 | Host for qualifying a local judge larger than 7B | none; local judges stay unqualified |
| D6 | Two independent human graders, 60 outputs each, and the numeric bars (0.70 / 0.40 / 0.10, n = 30 + 30) | bars as stated; grading not started |
| D7 | Human labor baselines (performer, hourly rate) and value proxy source | not collected |
| D8 | Agents hosted-container cost bound, data retention (US residency, no ZDR) | no hosted sessions; sessions deleted after capture |
| D9 | Docker host with the key for L-8/L-9 live attempts | not available; CI Docker job without key |
| D10 | Remove `dashboard/` and legacy drivers behind archive tags | proposed as in L-10 |
| D11 | Keep or remove the `mock` simulation profile (AGENTS.md forbids mocks) | kept for walkthroughs, excluded from tests |
| D12 | Repeats: 3, or 4 for pass@4 | 3 |
| D13 | Scale pack size and author | within 32,768 input tokens; author unassigned |
| D14 | T3 allowlist entry 1 approval; T3 on Claude Code only | proposed entry; Claude Code only |
| D15 | Damage weights −2 / −3 / −3; reference behaviour stated in planted T2 prompts; one passing pre-existing fixture test | as stated |
| D16 | Ruflo pin (`89b0cd0` verified by G-1, `d767901` current) and rules | `d767901` with the L-9 rules |

## Limits

- Judge qualification on six authored controls shows the judge separates known-good from known-bad reviews; it does not calibrate scores against independent human grades. Until L-3 completes with human grades, every subjective score is provisional.
- Campaign 1 is one task, three repeats and three models from one vendor; it supports an ordering for T1 on this fixture and no general ranking.
- The fixture is public; no contamination resistance is claimed.
- Agents spending control is best-effort, and hosted-container charges are unreported; Agents campaigns carry no guaranteed cap.
