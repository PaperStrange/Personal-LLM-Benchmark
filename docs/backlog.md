# Product Backlog — LLM Workflow Benchmark Pack

**Owner:** Harry. **GitHub issues:** parent #1 tracks all open stories (#2-#15). Pick up work by self-assigning an issue.

**Maintained:** every sprint planning moves items between
Backlog → Sprint → Done; nothing is planned from scratch twice. Statuses:
`TODO`, `SPRINT`, `BLOCKED`, `DONE`. Updated 2026-12-02. Historical stories retain their original scope; the live evaluation sprint below is the active sprint.

**How to use this file.** Sprint planning = pick the top ready items off this
backlog, move them into that sprint's plan, and write acceptance criteria. When
Sakura asks for "the next iteration," the answer comes from here — not from a
fresh re-read of the world.

---

## Inspect platform reconstruction sprint

Source: [accepted plan](plans/inspect-benchmark-platform.md). Acceptance evidence and environmental limits: [release validation](release-validation.md). A software implementation or mocked contract is not a completed live benchmark campaign.

| ID | Deliverable | Acceptance evidence | Status |
|---|---|---|---|
| I-1 | Python 3.12 dependency lock and installed `llm-bench` | Frozen install, wheel outside checkout, portable legacy suite | DONE |
| I-2 | Versioned contracts, SQLite attempts and shared budget | Identity, stale artifact, cohort, reservation and recovery tests | DONE |
| I-3 | Inspect T1 and exact citations; local and Decisions judges | Gates and provider contract tests; live judge qualification separate | DONE (software; live C-1 pending) |
| I-4 | Pinned academic factories and offline preparation | Frozen selection/cache tests; actual prepared disconnected simulation across all 48 academic cases | DONE (local model qualification pending) |
| I-5 | Three local browser screens and shared service | Browser launch-to-result, cancellation/restart/resume and request protection | DONE |
| I-6 | T2 v2 imports and restricted executable verifier | Arithmetic/persistence/rejection controls; Docker runtime check denied locally, required in CI | DONE (software; live Docker pending) |
| I-7 | Provenance-preserving export/import and Agents attachments | Browser bundle round-trip, provenance and malformed import tests | DONE |
| I-8 | CI, honest docs and release checks | Portable suite, browser acceptance and installed package checks | DONE (remote CI result separate) |

Deferred: live Agents runner and recovery, automated T2 orchestration, T3 installation, charting, browser task editing, automatic calibration and broad legacy conversion. Existing GitHub issue references remain historical tracking links; this file is the updated implementation backlog.

---

## Live evaluation sprint

Source: [plan](plans/live-evaluation-campaign.md), [review record](reviews/review-live-evaluation-campaign-2026-12-02.md), [live probes](../results/live-probes-2026-12-02/README.md). OpenAI spend approved for the sprint: $11 (2026-12-02); probes spent at most $0.0179; spend recorded in the iteration ledger through 2026-12-03: $0.145684.

| ID | Deliverable | Backlog items | Acceptance evidence | Status |
|---|---|---|---|---|
| L-1 | Correctness repairs (truncation, citation parsing, judge layout, timeouts) and the iteration ledger | — | Recorded-log, preflight and ledger tests; live 16,384-token T1 bundle | DONE (browser view of a truncated attempt: `test_browser_shows_a_truncated_answer_as_a_candidate_failure` on the local test model) |
| L-2 | Judge qualification with development, held-out, null and size controls | C-1, C-2 | `qualified` record for `gpt-6-luna-decisions` on `t1` | SPRINT (Decisions passed Q1–Q9 3/3 on the development controls through `grade_output`, judge adapter revision 2, 2026-12-03) |
| L-3 | Calibration tooling, pass@k estimators, cross-judge report | C-3, B-3, F-2, E-1 | Tooling exercised on Campaign 1 outputs | SPRINT (human grades and the further campaign: decision D5) |
| L-4 | Campaign plans, measures, report engine with intervals, charts | E-3, D-2 | Estimator, report and Chromium tests; budget-refusal campaign | SPRINT |
| L-5 | Campaign 1: T1 on `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra` | D-1, D-2 | `results/campaign-1/` bundle, report, transcript review | SPRINT |
| L-6 | Scale pack and campaign; labor and value tooling | E-2, A-7, F-1 | `t1-large-v1` qualification and scale report | SPRINT |
| L-7 | Live Agents runner and PTC comparison | — | Live tests, PTC and harness reports | SPRINT |
| L-8 | Automated T2 orchestration, damage items, planting in the package | B-2 | CI Docker controls; live `t2-run` per adapter on a Docker host | SPRINT (live attempts: decision D8) |
| L-9 | T3 installation pack; Ruflo profile | G-2 | CI T3 tests; live `t3` and Ruflo `gate-probe` evidence | SPRINT (live attempts: decision D8) |
| L-10 | Legacy conversion, archive tags, documentation repairs | — | Conversion and link tests | SPRINT (D9 archive done 2026-12-03: v1 evaluator, legacy drivers, `tests/helpers/` and `dashboard/` removed after commit `587b83e`; the tags exist in the working clone and need pushing by the owner, since this session may not create tags on GitHub; legacy conversion, documentation repairs and the link test remain) |
| L-11 | Mock-free tests, live CI job, release validation | — | CI green; no mock or fake in `src` or `tests` | SPRINT (platform tests mock-free on a local test model, 2026-12-03; the v1 evaluator's `mock_typesafe` leaves with L-10; `live` CI job: decision D3) |

---

## Epic A — Cost as metric (not just guardrail)

| ID | Story | Priority | Status |
|---|---|---|---|
| A-1 | Populate `cost_usd`/`wall_time_s` per scorecard row (manual, honest); add `--model`/`--candidate` to `jev_judge.py` stamped into `--json-out` | P0 | DONE (Sprint 1, 2026-10-14) |
| A-2 | `results/run-log.jsonl`: one line per attempt (date, task, candidate, harness, status, failure_kind); failure rate reported next to pass@k; >10% unusable → not recommended | P0 | DONE (Sprint 1, 2026-10-14) |
| A-3 | Wall-clock discipline per attempt → median latency per (candidate × task) in the report | P0 | DONE (Sprint 1, 2026-10-14) |
| A-4 | Within-tie ordering rule: tie-band candidates ordered by measured `cost_usd`, then latency; quality-per-dollar governs ONLY when budget binds or scores tie in-band | P0 | DONE (Sprint 1, 2026-10-14) |
| A-5 | Persist the $25 campaign cap in methodology/runbook (currently a chat decision only) | P0 | DONE (Sprint 1, 2026-10-14) |
| A-6 | `post_training` lineage field per candidate; test correlation after 2+ campaigns, drop if null | P0 | DONE (Sprint 1, 2026-10-14) |
| A-7 (issue #2) | Per-task price proxies + value-weighted scores (re-run the ranked list under value weights, report flips) | P2 | SPRINT (L-6 tooling; proxies: decision D6) |

## Epic B — Governance

| ID | Story | Priority | Status |
|---|---|---|---|
| B-1 | Senior gate with bootstrap clause: first 6 senior spot-checks exempt and establish the baseline; gate applies thereafter | P0 | DONE (Sprint 1, 2026-10-14) |
| B-2 (issue #3) | T2 negative-weight damage items (no pre-existing tests broken, no unrelated files modified) with clip-at-zero handling; hard gate: diff applies cleanly | P1 | SPRINT (L-8) |
| B-3 (issue #4) | Calibration as convergence loop: on disagreement, fix rubric/judge wording, re-run, bank the resolution | P1 | SPRINT (L-3) |

## Epic C — Provider-independent judge qualification

| ID | Story | Priority | Status |
|---|---|---|---|
| C-1 (issue #5) | Qualify a configured local or Decisions judge against grounded, defective and injected controls; retain provider responses and usage | P0 | SPRINT (live qualification pending) |
| C-2 (issue #6) | Require deterministic gates and provider-independent judge smoke contracts before subjective scores; do not infer confidence from probabilities | P0 | SPRINT |
| C-3 (issue #7) | Close Gate 4: calibrate the qualified judge against independent human grades | P0 | SPRINT (L-3 tooling; human grades: decision D5) |

## Epic D — Campaign 1

| ID | Story | Priority | Status |
|---|---|---|---|
| D-1 (issue #8) | T1 on `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra` (`inspect-v1` raw-model baseline; Agents harness for `gpt-6-luna` in L-7), judged by a qualified judge, with measured cost and latency | P0 | SPRINT (L-5; needs the L-2 qualification record) |
| D-2 (issue #9) | Campaign 1 report: ordering with standard errors and intervals, raw and value orders side by side, ledger and provider reconciliation | P0 | SPRINT (L-5) |

## Epic E — Post-campaign improvements

| ID | Story | Priority | Status |
|---|---|---|---|
| E-1 (issue #10) | pass@4 as headline — needs Sakura's budget sign-off (+33% judge spend) | P1 | SPRINT (L-3 estimators; repeats: decision D10) |
| E-2 (issue #11) | Input-scale stratification: T1 at two fixture sizes; watch for rank crossovers (if crossovers appear, single-ranked-list format is wrong) | P1 | SPRINT (L-6; reversal check needs two ordered candidates: decision D11) |
| E-3 (issue #12) | Automated candidate-side cost/latency logging: `engine.py` records tokens, cost and attempt wall time; L-4 adds provider call duration, sample timing, cache and reasoning tokens | P1 | SPRINT (L-4) |

## Epic F — Deferred (human time or judgment)

| ID | Story | Priority | Status |
|---|---|---|---|
| F-1 (issue #13) | Human labor-time baselines for the value-weighted comparison | P2 | SPRINT (L-6 tooling; baselines: decision D6) |
| F-2 (issue #14) | Second cheap judge on a sample (cross-judge agreement) | P2 | SPRINT (L-3; starts with a second qualified judge) |

## Epic G — Harness candidates

| ID | Story | Priority | Status |
|---|---|---|---|
| G-1 | Ruflo zero-spend dry run (see `docs/knowledge/ruflo-harness-brief.md`): verify tree + license + Mods docs, exercise CLI with no model calls, T2-shaped dry run on synthetic fixture, pass/fail + kill criteria | P1 | DONE (zero-spend scope only; substance criteria → G-2; report: `docs/knowledge/ruflo-dry-run-g1-report.md`, review: `docs/reviews/review-ruflo-g1-2026-10-28.md`) |
| G-2 (issue #15) | Ruflo live evaluation (pairs with candidate models; grading still needs C-1) | P1 | SPRINT (L-9; live attempts: decision D8) |

## Done (reference — the validated past)

- V1 dry run (2026-09-22), V2/V3 open loops (2026-09-30), V4 Gate 4a (2026-10-09),
  V5 gap analysis + 14 iterations (2026-10-13), V6 Gate 4b Decider kill (2026-10-13),
  validation knowledge base (2026-10-13). Details: `docs/knowledge/validation-knowledge-base.md`.
