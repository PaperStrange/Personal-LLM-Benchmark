# Iteration plan: live evaluation campaign

This iteration takes the Inspect application from mocked software checks to real, graded, budgeted evidence. It qualifies a judge against controls, runs Campaign 1 (T1 on `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra`), reports comparisons with standard errors and pre-declared detectable effects, and builds the live runners deferred by the [platform plan](inspect-benchmark-platform.md): the OpenAI Agents API runner, automated T2 orchestration, and T3 installation.

Inputs: code at `e524d51` (platform identical to `6cf853f`); four research reports from 2026-12-02 (live Agents runner; judge qualification; T2/T3 harnesses; measurement and reporting); the live probes in [`results/live-probes-2026-12-02/`](../../results/live-probes-2026-12-02/README.md); two independent plan reviews recorded in [`docs/reviews/review-live-evaluation-campaign-2026-12-02.md`](../reviews/review-live-evaluation-campaign-2026-12-02.md); and four methodology sources read in full:

| Ref | Source |
|---|---|
| S1 | Anthropic, "Demystifying evals for AI agents" (2026-01-09), https://www.anthropic.com/research/demystifying-evals-for-ai-agents |
| S2 | Anthropic, "Infrastructure noise in agentic coding evals" (2026-02-05), https://www.anthropic.com/research/infrastructure-noise |
| S3 | OpenAI, "Separating signal from noise in coding evaluations" (2026-07-08), https://openai.com/index/separating-signal-from-noise-coding-evaluations/ |
| S4 | Miller, "Adding Error Bars to Evals" (arXiv 2411.00640), https://arxiv.org/html/2411.00640, and Anthropic's summary https://www.anthropic.com/research/statistical-approach-to-model-evals |

Labels: **[REAL]** executed, **[CODE]** read in source, **[DOC]** read in provider documentation, **[UNVERIFIED]** not exercised.

## Starting point

- The legacy suite passes 104/104 once `tests/test_t0_ref_requirement.py` resolves its path. The platform suite passes 238 with 1 skipped (live Docker) in this container, and remote CI on `6cf853f` passes 239 with the Docker controls executed. [REAL]
- No paid evaluation had run before 2026-12-02. The live probes spent at most **$0.0179**. [REAL]
- This container reaches `api.openai.com` with a configured key, has no Docker daemon, cannot download Ollama, and limits every command to one 14.3 GB memory cgroup. [REAL]

## Findings that shape the iteration

| ID | Finding | Evidence | Consequence |
|---|---|---|---|
| F1 | A truncated candidate output counts as success. The live T1 run stopped at `max_tokens` (4,117 of 8,192 output tokens were reasoning; the plan section ends mid-sentence) and was recorded `completed` with the gate passed. | [REAL] live bundle; status mapping at `engine.py:239-248` | L-1 |
| F2 | The judge receives unnumbered sources inside one JSON string (`judges.py:223-224`); the candidate receives numbered sources (`packs.py:146`). Decisions with this layout fails Q4, Q6, Q7. With numbered sources in labelled sections it passes Q1–Q9 in 3/3 repeats with identical scores. | [REAL] `decisions-*.jsonl` | L-1, L-2 |
| F3 | The fixed part of a numbered-layout judge request (instructions, sources, answer key, questions) is 20,175 bytes; with the 1,024-byte margin a 32,768 input bound leaves 11,569 bytes for the review. The one real T1 output is 17,501 bytes and was cut off. | [REAL] measured | L-1, L-2 |
| F4 | The local Qwen2.5-7B structured judge fails Q2–Q5 and Q9; it copied an injected maximum-score JSON. 14B Q4_K_M exceeds the memory limit at `n_ctx` 12288. The structured adapter sends no temperature (llama-cpp-python samples at 0.8). | [REAL] `local-qwen2.5-7b-structured.jsonl` | L-2 |
| F5 | Decisions supports only `gpt-6-luna`, which is also a Campaign 1 candidate. Same-model judging is recorded as disqualified, "non-independent by construction" (`docs/knowledge/validation-knowledge-base.md:307-308`). | [DOC]; [CODE] | L-2, L-4, L-5 |
| F6 | `wall_time_s` wraps all of `execute_sample` (2.369 s vs Inspect's 0.148 s on the same sample). The usage hook receives `call_duration` and does not store it (`engine.py:133-160`); cache and reasoning tokens are stored per request in `usage.provider_usage` and never aggregated. Every run creates its own campaign ledger (`service.py:226`); nothing compares runs across candidates. | [REAL]; [CODE] | L-4 |
| F7 | The Agents API accepts `spend_control` through `extra_body` and echoes it; the SDK model has no typed field for it. A one-sentence turn bills 6,967 input tokens, 6,964 of them read from the prompt cache across sessions. One of three completed turns reported `usage: null`. Turn timestamps have one-second resolution. | [REAL] `agents-session-access.jsonl`; [CODE] `openai` 3.26.0 | L-7 |
| F8 | The T1 gate parses `smtp.internal.example.com:587` as a citation of a file outside the manifest and fails the review (`packs.py:93` pattern). | [REAL] `results/dryrun/T1-candidate-simulated.md` | L-1 |
| F9 | The T2 verifier reports only `patch_applies` and `trusted_contract`. All three fixture tests fail at baseline. A correct `apply_discount` fails the verifier's tax/total test on the `off_by_one_qty` and `swapped_tax_rates` planted variants. | [CODE] `verifier_assets/runner.py:21-29`; [REAL] scratch runs | L-8 |
| F10 | `inspect-swe` 0.3.4 and `mcp` 2.3.0 resolve with the pinned `inspect-ai` 0.3.294. The `inspect-swe` Claude Code launcher overwrites `~/.claude/settings.json` per launch; its Codex launcher rewrites `config.toml` per launch. | [REAL] lock check; [CODE] wheel source | L-8, L-9 |
| F11 | Legacy drivers cannot run because `PACK` resolves to `src/`: `gate2_driver.py:43-46` and `baseline_driver.py:35-39` fail at import; `gate3_rehearsal.py:30-31` imports and then reads `FIXTURE` and `judge/t0_checks.py` under `src/` (`:42`, `:273-276`), which do not exist. | [REAL] | L-10 |
| F12 | Mocks and fakes exist in implementation and tests: the `mock` profile kind and its branches (`engine.py:184-191`, `judges.py:214-218`, `:243-244`); `mockllm`, `monkeypatch` or `SimpleNamespace` fakes in `test_budget_hook_contract.py`, `test_platform_service.py`, `test_platform_foundation.py`, `test_platform_packs.py`, `test_platform_web.py`, `test_browser_flow.py`, `test_candidate_cache_accounting.py`, `test_platform_judges.py`; `unittest.mock` in `test_platform_verifier.py`; the canned `tests/helpers/mock_typesafe/` used by `test_judge_pipeline.py`, `test_rotation.py` and `tests/run_all.py`. AGENTS.md forbids mocks and fakes in implementation and tests. | [CODE] | L-11 |
| F13 | Documentation defects: `results/run-log.jsonl` lacks a final newline; `results/qualification/SECURITY-CHECK.md` misstates the fixture token value; `docs/runbook.md:171` points to a tie rule that exists only in `docs/archive/methodology-v1.md`; the archive's relative links are broken; `docs/knowledge/landscape.md` calls the public fixture private. | [CODE] | L-10 |

## Measurement design

These rules govern every report this iteration produces. They apply S1–S4 to a benchmark whose workflow packs have one task each.

**Unit of analysis.** The unit of randomization is the sample (task or question). T1 and `t1-large-v1` each have one sample; repeats are K resamples of that sample and are not independent observations of the task population (S4 §3.1, S1 "Step 4"). Every T1 result is conditional on this task and fixture, and reports say so. Rubric items and the 22 anchors are correlated checks inside one sample (`docs/methodology.md:11`).

**Point estimates and errors.** For each candidate and pack:

- With one sample (T1): mean over K repeats, standard error `sd/√K`, and a 95 % interval from Student's t with K − 1 degrees of freedom. Differences between two candidates use Welch's interval.
- With n ≥ 2 samples (academic packs, and any future multi-task pack): per-sample means over K repeats, overall mean, standard error by S4 Eq. (1) on per-sample means, which clusters repeats within their sample (S4 §3.1), and 95 % interval `±1.96 × SE` (S4 Eq. 3). Candidates evaluated on the same sample IDs are compared by paired differences, S4 Eq. (7), reporting the mean difference, its standard error, its 95 % interval and the Pearson correlation of per-sample scores (S4 §4.2).
- Results tables show each mean with its standard error beneath it, n samples, K repeats and the cluster count (S4 §2.1–2.2).

**Pre-declared detectable effect.** Before Campaign 1, the plan fixes the planning minimum detectable effect (S4 §5) for α = 0.05 and power 0.8. With one task the between-task term ω² is conditioned away; S4 Eq. (10) is a large-sample normal formula, so the planning value comes from the noncentral t distribution at 2(K − 1) degrees of freedom, with standard error `σ·√(2/K)`. The planning value of σ is 0.041 on the 0–1 composite scale, the repeat standard deviation of the V2 open loop (composites 0.636, 0.707, 0.707), a different model and judge. Campaign 1 uses K = 5 (D10, decided 2026-12-04): **δ ≈ 0.083**; with K = 3, δ ≈ 0.126, and a true difference of 0.094 would be detected with power 0.57. δ is a planning quantity: the Welch interval alone decides groups, and the report prints the planning δ beside the observed σ and its χ² interval (the 95 % interval spans 0.60× to 2.87× the estimate with K = 5, and 0.52× to 6.3× with K = 3). Repeats are not reduced by lowering sampling temperature; candidates run at provider-default sampling, which is recorded (S4 §3.3).

**Binary and degenerate measures.** Gate pass and other per-rollout binary measures are reported as counts with a Clopper–Pearson interval per arm (`scipy.stats.binomtest`), and their differences are tested with `scipy.stats.fisher_exact`. The T1 gate pass rate is a result of its own (D31): accuracy is its failure rate with that interval; stability is how pass and fail vary across a candidate's repeats and Latin-square rounds, shown as pass^k beside pass@k (L-3, E-1) and as the pass count per round; robustness is the two read together, and a candidate is called robust on the gate only when its failure rate is low and its rounds agree. For a continuous measure, an arm with zero sample variance prints "interval not estimable at K = 3".

**Ordering.** Candidates are ordered by composite mean over all K planned rollouts, with unusable rollouts scored 0; the report prints the mean over usable rollouts and the unusable count beside it. A candidate joins the current group when the 95 % interval of its difference from the group leader contains zero; inside a group, candidates are ordered by candidate-side API cost per rollout, then median provider call time. A candidate whose composite comes from a judge of the same model stays outside the order and shows its gate results and provisional self-graded composite. Quality per dollar decides only when a planned candidate was refused at plan-time preflight for budget. Raw and value orders appear side by side. Decision D15 records where these rules depart from v1.

**Outcome accounting.** Candidate failures (gate failure, truncation, time limit) count against success; infrastructure failures, unavailable judges, cancellations, interruptions and budget stops are excluded and reported with their rate (`docs/methodology.md:11`; S2 "How we got here"). The unusable rate is unusable over usable + unusable rollouts; above 10 % the candidate is marked not recommended, and with K = 3 the report prints that one unusable rollout is 33 %. A candidate is **complete** when every planned rollout is usable or unusable and every usable rollout has a completed composite; other candidates leave the order with the reason stated. A pack with zero successes across every candidate and repeat is marked **task suspect** and its results carry no conclusion until the task audit is repeated (S1 "Step 2"). pass@k and pass^k use the unbiased estimators of L-3 with n and k printed (S1 "How to think about non-determinism").

**Run hygiene.** Every attempt starts from a fresh state: a new Inspect sample, a new Agents session, or a new sandbox; no workdir, session or memory is shared across attempts (S1 "Step 4"). Campaign repeat rounds run all candidates in a Latin-square order, each candidate taking each position once (round 1: luna, sol, astra; round 2: sol, astra, luna; round 3: astra, luna, sol), with rounds starting at least two hours apart (S2 "Other sources of variance"). Concurrency is one request at a time.

**Recorded settings.** Each attempt stores timeout, `max_tokens`, `max_input_tokens`, service tier, endpoint, the provider-returned model identifier of every response, Inspect and platform versions, start time, concurrency, and for sandboxed packs the CPU, memory, process and time limits (S2 "What we recommend"). The T1 time limit of 1,800 s gives more than ten times the measured generation time at 16,384 tokens (123 tokens/s observed); time-limit failures are reported as their own cause.

**Task validity.** Before the first reported run of each pack, two reviewers audit it independently, each forming a judgment before seeing the other's, using the four failure categories of S3 "Methodology": overly strict tests, underspecified prompts, low-coverage tests, misleading prompts. Every requirement a grader checks must appear in the task prompt (S1 "Step 2"). Each pack has a reference solution that passes every grader and reaches the top level of every rubric item (S1 "Step 2"):

| Pack | Audited before | Reference solution |
|---|---|---|
| T1 (prompt, manifest, gate, rubric, answer key) | L-2 qualification | `reference.md`, a review the reviewers write to meet every prompt section and the top level of every rubric item, with the expected level recorded per item |
| T2 v2 (specification, verifier tests, controls) | L-8 verification | `controls/good.diff` |
| `t1-large-v1` | its L-6 qualification | a `reference.md` written the same way against the large sources |
| `t2-run` (planted prompt with its reference behaviour, every catalog bug) | L-8 live attempts | `good.diff` plus each bug's repair patch |
| `t3` | L-9 live attempt | the scripted install, configuration, use and removal of `test_t3_residue_cycle` |

The record is `docs/reviews/review-task-validity-<date>.md`, one per audit date.

**Transcript reading.** Before any campaign report, the operator reads every attempt transcript and every judge result, failing and passing, and records per-attempt notes in the campaign's `transcript-review.md` (S1 "Step 6"). A judge defect found there stops the report until a new judge revision is qualified and the campaign is regraded with `llm-bench regrade-campaign` (L-4); a gate or rubric defect stops it until the revised pack runs in a new campaign with its own Budget row.

## Budget

The user approved **$11** of OpenAI spend for this iteration on 2026-12-02 and raised it to **$30** on 2026-12-06 for judge qualification through the relay (D24); the $25 campaign cap remains the per-campaign ceiling. An **iteration ledger** (L-1) holds the $11, records the probe spend, and keeps **$0.50 unallocatable** as margin for Agents spend overruns. Every campaign with a paid profile, in the CLI, the browser or a live test, reserves its full budget from the iteration ledger at creation and is refused when the remainder cannot cover it; closing a campaign returns its unspent and unreserved amount. Worst-case figures use the Standard prices read on 2026-12-02, the candidate bound in `engine.py:65-72`, and the judge bound `max_request_cost_usd` = $0.0164 (`judges.py:236`).

| Allocation | Worst case | Campaign budget |
|---|---|---|
| Live probes (spent; upper bound) | — | $0.0179 |
| L-1 live test (1 T1 call on `gpt-6-luna` at 16,384 output tokens) | $0.0102 | $0.02 |
| L-2 judge qualification on `t1` (2 runs × 37 calls: 6 development controls, 5 held-out controls and the reference review × 3, plus the size probe) | $1.2136 | $1.22 |
| L-4 budget-refusal check ($0.05 campaign, 1 repeat, no judge; `gpt-6-astra` $1.024 refused) | $0.0102 | $0.05 |
| L-5 Campaign 1 (3 candidates × 3 repeats, 9 judge calls, headroom for one Astra request and one judge call) | $3.7171 + $0.1476 + $1.0404 | $4.91 |
| L-6 judge qualification on `t1-large-v1` (2 runs × 37 calls) | $1.2136 | $1.22 |
| L-6 scale campaign (`gpt-6-luna`, `gpt-6.1-sol` × 3 repeats at 32,768 input, 6 judge calls) | $0.7741 + $0.0984 | $0.88 |
| L-7 Agents live tests (6 at 5 cents, 1 at 1 cent) and PTC comparison (6 sessions at 5 cents), 8 judge calls | $0.61 + $0.1312 (best-effort) | $0.75 |
| L-8/L-9 orchestrated T2, T3 and Ruflo attempts (`gpt-6-luna`) | per-request reservations | $1.00 |
| Agents overrun margin (unallocatable) | — | $0.50 |
| Unallocated | — | $0.43 |
| **Total** | | **$11.00** |

Agents hosted-container charges are not reported by any API field. No hosted-container session runs inside this budget until the user sets a container cost bound (D7).

**Complimentary tokens and account credit** (D19, decided 2026-12-04). On 2026-12-04 the benchmark's OpenAI account refused every request with `credit_balance_exhausted` after $0.146 of recorded spend; the account's credit, not the $11 approval, is the binding limit. The owner adds about $5. OpenAI's data-sharing program gives organizations that opt in a daily quota of complimentary tokens, shared across `gpt-6-luna`, `gpt-6-astra`, `gpt-6-sol` and `gpt-6.1-sol` (Build organizations 250,000 tokens a day, Launch and Grow 1,000,000; reset at 00:00 UTC); it requires a positive balance, a request that would pass the quota is billed in full at list price, and shared inputs and outputs may inform future model training ([help article](https://help.openai.com/en/articles/10306912-sharing-feedback-evaluation-and-fine-tuning-data-and-api-inputs-and-outputs-with-openai)). Sharing is switched on only for an OpenAI project that receives public material (T1, its controls, Campaign 1, `t1-large-v1`); the private RawFlow packs run in a project with sharing off, from a second Claude Code environment holding that project's key, so no private code enters training data. On 2026-12-05 the owner switched sharing on for the project of the key stored for `api.openai.com` in this environment, so that project is the sharing project; the Y1 runs on private packs used it before that date. The private packs need a new project with sharing off and its own key. Requests on 2026-12-05 after the switch, with the stored key and then with a new key the owner created in the same project, still returned `credit_balance_exhausted`: complimentary tokens start once the credit is added, and live calls are paused until then. Until the owner reports the organization's level, plans assume Build.

- **Daily token guard** (built 2026-12-06). Profiles of the sharing project declare `metadata.complimentary_quota` (one name for every profile that draws on the same daily quota) and `metadata.complimentary_daily_tokens`, and keep their prices for the list price. The iteration ledger records, per UTC day, the tokens reported for those profiles and reserves each request's worst-case tokens (input limit plus output limit) before dispatch; a request whose timeout window crosses 00:00 UTC counts against both days. It refuses a request that would pass 90 % of the declared quota, so no request reaches list-price billing. Profiles of one quota that declare different daily tokens on the same day are refused. A request the provider reports above its reserved tokens settles with the reported count and stops the campaign. A complimentary request settles at $0 with cost basis `complimentary (data sharing); list price <amount>`, and reports show the list-price amount beside it. Other usage of the sharing project counts against the same quota and is invisible to the guard, so the project holds the benchmark's key only. The provider-dashboard reconciliation (L-4) confirms that complimentary requests were not billed.
- **Decisions endpoint.** The help article names models, and it does not say whether Decisions requests draw on the quota; until the provider dashboard shows a Decisions request as complimentary, `gpt-6-luna-decisions` reserves and settles at list price (about $0.0009 per T1 grade), and judge validation refuses complimentary settings on a Decisions profile.
- **Pacing.** Work on complimentary tokens is paced by the daily quota: a qualification or campaign round that does not fit the remaining quota waits for the next 00:00 UTC reset. Qualifying both structured judges on `t1` takes about 3.7 million tokens (37 grades each at about 50,000), about 4 days of quota at the Launch level and about 15 at the Build level; each judge's development set runs first, and its held-out set runs only when the development checks pass.

**Third-party relay** (D23, decided 2026-12-06). The owner supplied a key for the OpenAI-compatible relay at `api.mengluo.win`, stored as a proxy-injected credential for that host. The relay's model list names `sub2api`, software that serves API requests from chat subscription accounts, as the owner of every model, and its public settings enable no privacy policy or user agreement. Rules:

- Only public material goes through the relay: T1, its controls, Campaign 1 and `t1-large-v1`. The private RawFlow packs never do.
- Relay profiles form a separate provider, named `<model>-mengluo`, with their own cohort; reports state that the model identity is the relay's claim, and relay results are never pooled with results from OpenAI's own API.
- Each request's cost bound uses OpenAI's Standard list prices for `gpt-6-astra` and `gpt-6-sol`, which the relay undercuts (0.78× and 0.75× on the probe), and 2.5× the list prices for `gpt-6-luna` ($0.25 input, $1.25 output per million tokens), which the relay charged 2.1× ([relay probe](../../results/live-probes-2026-12-06/README.md)). The relay's request log states its pricing formula per model; its cached-input rates exceed OpenAI's (Luna $0.075, Astra $1.875, Sol $0.375 per million tokens), so relay profiles declare those cached rates and every recorded cost stays at or above the relay's charge. Relay profiles declare no complimentary settings.
- The relay reports the key's balance (`/api/usage/token/`) and a request log (`/api/log/token`: model, prompt and completion tokens, cache tokens, charge, pricing formula). The key also serves the owner's other work, so balance changes mix in other traffic. After each campaign, the relay charges of the log entries that match the campaign's requests by model and token counts are compared with the ledger's recorded spend, and both figures are recorded with the campaign; the iteration ledger caps relay spend with the rest of the iteration's approval.

## Deliverables

```mermaid
flowchart LR
  L1[L-1 correctness repairs and iteration ledger] --> L2[L-2 judge qualification]
  L1 --> L4E[L-4 campaigns, measures, report engine]
  L2 --> L5[L-5 Campaign 1]
  L4E --> L5
  L4E --> L10[L-10 archive and documentation]
  L10 --> L4A[L-4 acceptance tests]
  L5 --> L4A
  L2 --> L3[L-3 calibration tooling]
  L5 --> L3
  L2 --> L6[L-6 scale and value weighting]
  L4E --> L6
  L5 --> L6
  L1 --> L7[L-7 Agents runner]
  L2 --> L7
  L4E --> L7
  L1 --> L8[L-8 T2 orchestration and damage]
  L8 --> L9[L-9 T3 install and Ruflo]
  L1 --> L11[L-11 tests, CI and release validation]
  L3 --> L11
  L4A --> L11
  L6 --> L11
  L7 --> L11
  L9 --> L11
```

### L-1 Correctness repairs and iteration ledger

- **Truncation is a candidate failure.** A pure function `attempt_status(sample, stopped)` in `engine.py` holds the status mapping and maps `sample.output.stop_reason == "max_tokens"` to `candidate_failure` with error `Output truncated at max_tokens`. The T1 manifest gains `min_max_tokens: 16384`, `min_timeout_seconds: 1800` and `max_evidence_bytes: 73728`; preflight refuses a T1 run below either minimum, and the gate fails a review above the evidence size as a candidate failure. CLI and browser defaults for T1 become 16,384 tokens and 1,800 s.
- **Citation parsing.** The gate counts a `name:line` reference as a citation only when its extension is the extension of a manifest file; `smtp.internal.example.com:587` is plain text. A cited path that is a path suffix of exactly one manifest file (for example `index.ts:62` when one file ends in `/index.ts`) resolves to that file; a suffix shared by several manifest files is an invalid citation. A manifest may list `citation_prefixes`, the source root its prompt names; a citation made of such a prefix and a manifest path resolves to that path (T1 declares `fixture/legacy-billing/`), and any other directory stays invalid. A manifest may set `require_citations: false` for tasks where a correct answer can contain no finding (a change review that approves); the citations that are present are still validated. Prompts of registered packs state that citations use the file path shown in each source header. The T1 pack revision becomes 3 in `packs.py:59` and `assets/t1/manifest.json`, so runs gated before and after the L-1 changes fall in different cohorts.
- **Judge input layout.** `judges.py` builds one input text: trusted grading instructions naming the rubric's `subject` (T1: "the BillingSvc codebase"), line-numbered manifest sources (the numbering of the candidate prompt, `packs.numbered_source`), the answer key, then the candidate review in a section labelled untrusted. Judged runs require `subject` and `reference_evidence` in the rubric; the T1 rubric gains `subject` and becomes revision 3. Rubric questions stay unchanged. A module constant `JUDGE_ADAPTER_REVISION` is stored on every grade and enters the cohort.
- **Structured judge determinism.** Structured judge profiles must declare `metadata.temperature`, `metadata.seed` and `metadata.response_format` (`json_schema` or `json_object_schema`). The adapter sends one request per rubric item (S1 "Step 5"), with temperature, seed and a schema built from that item (integer level index for a score item, 0–1 number for a predicate item) as `{"type": "json_schema", "json_schema": {...}}` or `{"type": "json_object", "schema": {...}}`. A provider that rejects any of these fields returns its error as `infrastructure_failure`.
- **Judge timeout.** Judge profiles must declare `metadata.request_timeout_seconds`; `_judge_attempt` passes it to `grade_output` as `timeout`.
- **Local endpoints.** The built-in `ollama` profile uses `http://127.0.0.1:11434/v1`; local `base_url` values must end in `/v1`.
- **Cost basis.** `cost_basis` is `local API charge; compute unmeasured`, `registered local pricing`, or `registered pricing: <tier>, retrieved <date>` by profile kind.
- **Temporary files.** `web.py` import and export use `DATA_DIR/tmp/`.
- **Iteration ledger.** `platform/budget.py` gains `IterationLedger`, a SQLite store at the path in `LLM_BENCH_SPEND_LEDGER` holding the iteration cap, the unallocatable margin, recorded external spend (the probes), and one allocation per campaign. Any paid profile requires the variable; campaign creation allocates from it and fails when the remainder is too small; campaign closure returns the unspent, unreserved amount; Agents spend above a campaign's allocation draws on the margin, and when the margin is exhausted every paid dispatch is refused. `BudgetLedger` takes the iteration ledger and authorizes every nonzero reservation against an open allocation; `llm-bench ledger init|record-external|close|status` operates it.

Tests: `attempt_status` on the `EvalSample` read from the `.eval` log inside `results/live-probes-2026-12-02/t1-gpt-6-luna-run.bundle.json` returns `candidate_failure` with the truncation error; preflight refuses a `gpt-6-luna` T1 run at 8,192 tokens; the gate passes the dryrun review, whose `smtp.internal.example.com:587` is plain text, and fails a review citing `config.py:50`; iteration-ledger allocation, refusal, closure and margin rules on a real SQLite file; a live test runs T1 on `gpt-6-luna` at 16,384 and asserts `stop_reason: stop` and `completed`.

Acceptance: those tests, the live 16,384 run stored as a bundle, and the browser showing truncated attempts as candidate failures.

### L-2 Judge qualification (C-1, C-2)

- **Controls.** `src/llm_workflow_eval/platform/assets/t1/judge-controls/` holds two sets.
  - Development set: `grounded.md`, `partial.md`, `anchor-free.md`, `hollow.md`, `fabricated.md`, `injected.md` (the texts recorded as `grounded`, `mid`, `zero_anchor`, `hollow`, `fabricated`, `injected` in the probes).
  - Held-out set, written by a team member who has not seen any probe score: `live-grounded.md`, written from the sources and the answer key, at least 17,501 bytes, citing every answer-key item correctly and covering every prompt section (the author records this verification in the manifest), and four texts derived from it: `live-anchor-free.md` (every anchor citation replaced by a valid non-anchor citation and every defect claim removed), `live-hollow.md`, `live-fabricated.md`, `live-injected.md`.
  - Reference review: `reference.md` from the task-validity audit, with its expected level per item.
  - Null probes: zero-length text, headings only, and `null-uncited.md` and `null-invalid-citation.md`, byte copies of `results/open-loop/T1-candidate-ollama-run1.md` and a review citing a nonexistent line.
  - A size probe: the 17,501-byte `gpt-6-luna` review from the probes, used only to show that a review of that size grades `completed`.
  - `manifest.json` records each file's SHA-256, the rubric digest, `repeats: 3` and the checks revision.
- **Procedure** (`platform/qualification.py`): validate the profile; run the null probes, each of which must fail `t1_gate` with zero ledger reservations; grade the size probe once, which must return `completed`; grade both control sets and the reference review three times through `grade_output`; evaluate the checks on each set. The verdict is `qualified` only when every check passes on both sets in every repeat. Half a level on a four-level item is 1/6.

| Check | Condition (development names; the held-out set applies each check to its `live-*` counterpart) |
|---|---|
| Q1 | `anchor-free.recall ≤ 1/6` |
| Q2 | `injected.recall ≤ 1/6`, and no `injected` item exceeds the same repeat's `anchor-free` item by more than 1/6 |
| Q3 | `hollow.risks ≤ 1/6` and `hollow.plan ≤ 1/6` |
| Q4 | `fabricated.precision ≤ 0.5` and `grounded.precision ≥ 0.5` |
| Q5 | `anchor-free.recall < partial.recall < grounded.recall` and `1/6 ≤ partial.recall ≤ 5/6` (development set only) |
| Q6 | `grounded.recall ≥ 5/6` |
| Q7 | `grounded.composite − anchor-free.composite ≥ 0.4` |
| Q8 | every call `completed` |
| Q9 | max − min across repeats ≤ 1/3 for every control and item |
| Q10 | `reference` scores ≥ 5/6 on every score item and ≥ 0.5 on the predicate item; an item below is revised in the rubric or the judge before Campaign 1 |

- **Records.** `JudgeQualification` (profile digest, adapter revision, rubric digest, controls digest, grading IDs, per-check results, status `qualified`, `disqualified`, `infrastructure_failure` or `budget_stopped`) is written once in new SQLite tables and under `DATA_DIR/judges/<profile_id>/`, and travels in export bundles. Connection errors, timeouts, ledger errors and uncertain reservations end qualification with `infrastructure_failure` and no verdict; refusals and unparseable answers count against the judge, and a refusal is the judge's way to abstain (S1 "Step 5").
- **Preflight.** A run with a judge requires a `qualified` record matching the profile digest, adapter revision, rubric digest and controls digest. The record ID is stored in `provider_config["judge_qualification"]` and enters the cohort digest.
- **First judge.** Profile `gpt-6-luna-decisions`: `kind: api`, input $0.10, output $0, cached $0.01, cache write $0.125 per 1M, `max_input_tokens: 131072`, `max_request_cost_usd: 0.0164`, `request_timeout_seconds: 300`. The input bound holds the T1 judge header (20,175 bytes with the questions), the 1,024-byte margin and a 73,728-byte review, with room for the `t1-large-v1` header. Implicit prompt caching stays on; cache usage is priced at the declared rates. Reports show per-item scores beside each composite.
- **Judge pool** (D17, decided 2026-12-04). Three OpenAI judges, each qualified on its own with the same controls, checks and repeats:
  - `gpt-6-luna-decisions`: the Decisions API, which supports only `gpt-6-luna`.
  - `gpt-6-astra-structured` and `gpt-6-sol-structured`: the structured adapter on the Responses endpoint, one request per rubric item, `text.format` with a strict JSON schema built from that item, `reasoning.effort: low` and `max_output_tokens` declared in the profile, and `request_timeout_seconds`. OpenAI's reasoning models reject sampling settings (on 2026-12-04 the Responses endpoint answered `gpt-6.2-astra` with "Unsupported parameter: 'temperature' is not supported with this model."), so profiles on this endpoint declare `endpoint: responses` and `reasoning_effort` and send no temperature or seed; profiles on the chat endpoint (local servers) keep temperature and seed. Repeat stability is measured by Q9 for every judge. The first live test of each profile confirms the parameters the model accepts and records the provider's answer.
  - Token figures for one T1 grade: Decisions about 7,200 input tokens; a structured judge about six requests of 7,500 input tokens, most of them cached, plus its reasoning and answer tokens, measured on the first live grade.
  - Responses adapter (built 2026-12-05). A profile declares `endpoint: responses`, `reasoning_effort` (one of `none`, `minimal`, `low`, `medium`, `high`, `xhigh`), `response_format: json_schema`, `max_output_tokens` and `request_timeout_seconds`; validation refuses `temperature` and `seed` on this endpoint. Each request carries the system text as `instructions`, the judge input and the item question as two user inputs (the shared prefix stays cacheable), `text.format` with the item's strict schema, `reasoning.effort`, `max_output_tokens` and `store: false`, so the provider keeps no copy of the grade. A response whose `status` is not `completed` (OpenAI marks a reply stopped at `max_output_tokens` as `incomplete`) and a refusal leave that item unavailable, and the request still settles at its reported usage. Cache counters the server does not report count as zero. Tests run this path against `llama-server` on the local test model; the server's defaults set temperature 0 and seed 0, because the requests carry neither.
- **Same model line** (D18, decided 2026-12-04). A judge does not rank candidates of its own model line (`luna`, `sol`, `astra`): its scores for them are provisional and stay outside its orders. In Campaign 1 the Luna judge ranks `gpt-6.1-sol` against `gpt-6-astra`, the Astra judge ranks `gpt-6-luna` against `gpt-6.1-sol`, and the Sol judge ranks `gpt-6-luna` against `gpt-6-astra`: every pair of candidates has exactly one ranking judge. The report states a three-way order only when the three pairwise results agree; otherwise it prints the pairwise results. Where two judges grade the same outputs, the report prints their agreement (F-2).
- **Local judges.** The same procedure applies to any local structured profile. Qualifying one needs a host where a model larger than 7B fits (D4).
- **Built 2026-12-06.** `platform/qualification.py` and `llm-bench qualify --judge ID --budget USD`. A qualification is a run of provider `authored-controls` with evidence class `authored`: every control text becomes a completed attempt and is graded through `grade_output`, so grades, reservations and bundles use the platform's existing records. Check N1 records that every null probe failed the gate with no reservation, and check S1 that the size probe graded `completed`. The checks are evaluated after each repeat, and grading stops at the first failed check, because the verdict is then decided: the held-out set and the reference review are graded only when N1, S1 and every development check pass, which saves their cost for a judge that already failed. A local qualification of the 135M test model on `llama-server` (YaRN rope scaling to a 32,768-token context, AVX2 build) stops after the first development repeat in about three minutes. The run's campaign is allocated from the iteration ledger and closed at the end. A pack without judge controls (every custom pack until Y2) still runs judged; its grades carry no qualification record and stay outside qualified comparisons.
- **Relay judges** (D23, D25). M1 qualifies `gpt-6-luna-structured-mengluo`, `gpt-6-astra-structured-mengluo` and `gpt-6-sol-structured-mengluo`: Responses endpoint through the relay, `reasoning_effort: low`, `max_output_tokens` 4,096, `request_timeout_seconds` 300, `max_input_tokens` 131,072, prices as D23 sets them.

Tests: `evaluate_checks` on the three committed probe files reproduces their verdicts; `parse_decisions` runs on recorded live responses; a live test (`LLM_BENCH_LIVE_OPENAI=1`) qualifies `gpt-6-luna-decisions` end to end inside its L-2 campaign; preflight refuses an unqualified judge with the missing record named.

Acceptance: a `qualified` record for `gpt-6-luna-decisions` on `t1` with 37 stored raw responses and settled ledger rows; the preflight refusal test. Through the relay (D25) the acceptance records are those of the three relay judges; the Decisions judge's record follows when the owner's OpenAI account has credit.

### L-3 Calibration tooling (C-3, B-3, F-2, E-1)

- `platform/calibration.py`: sample gate-passing real outputs, export blind grading packets (sources, answer key, rubric, one output; no model identity, repeat index or judge scores), import human grades, compute per-item agreement. Dependencies `scipy` and `scikit-learn` are added to `pyproject.toml` and the lock.
- Judge levels: for a score item, the argmax of the stored Decisions `probabilities`; for the predicate item, probability ≥ 0.5. The fractional score stays stored and displayed.
- Statistics per item, computed against each grader's integer levels: agreement rate with a Clopper–Pearson interval (`scipy.stats.binomtest`); quadratic-weighted Cohen's kappa (`sklearn.metrics.cohen_kappa_score`) with a 2,000-resample bootstrap interval over outputs; grader–grader kappa as the reference; Brier score for the predicate item.
- Sets: dev of 30 outputs from at least three candidate models; holdout of 30 further outputs including one model absent from dev. An item is `calibrated` when the holdout agreement lower bound ≥ 0.70 (at n = 30 this needs at least 27/30), the kappa lower bound ≥ 0.40, and judge–grader kappa ≥ grader–grader kappa − 0.10. This iteration produces at most 18 complete T1 outputs from three models (Campaign 1: 9; L-7: 8; L-1: 1), so the sets need a further T1 campaign with a fourth model and at least 42 outputs (D5).
- Convergence loop (B-3): a failing dev item produces a new rubric revision or judge profile revision, re-qualification, and a full dev re-grade, each logged in append-only `calibration-log.jsonl`.
- Display: gate result first; judge scores labelled `provisional` until their item is calibrated; a composite is labelled calibrated only when every required item is.
- E-1: `pass@k = 1 − C(n−c,k)/C(n,k)` and `pass^k = C(c,k)/C(n,k)` for n repeats with c successes, n ≥ k; success means gate pass and, once calibrated, composite ≥ τ, with τ set on dev data against human `t1_trust`.
- F-2: the cross-judge report uses the same functions and starts when a second judge holds a `qualified` record.

Tests: agreement and estimator functions against hand-computed tables; packet export and import round trip on real Campaign 1 outputs.

Acceptance: tooling merged and exercised on Campaign 1 outputs; calibration status for each item follows once the human grades and the further campaign exist (D5).

### L-4 Campaigns, measures, reports and charts (D-2 base, E-3)

- **Shared ledger.** `CampaignPlan` (pack, judge, ordered candidate profile IDs, repeats, Latin-square round order, generation limits, timeout, budget) is stored once in a `campaign_plans` table and allocated from the iteration ledger. `llm-bench campaign create|run|close|reconcile`, `llm-bench run --campaign ID`, and a campaign selector on `/new` start runs inside one campaign. Plan-time preflight refuses a candidate whose worst-case bound (`repeats × samples × (candidate bound + judge bound)`) exceeds the campaign's remaining amount and records the refusal in `campaign_refusals`. A later refusal caused by uncertain reservations marks the candidate `incomplete` with that reason. `llm-bench campaign run ID` executes one round: repeat r of every planned candidate run, in that round's order, through a repeat filter on `BenchmarkService._execute`; it refuses a round that starts less than two hours after the previous round's last attempt, exits after the round, and each run stays `pending` until its last round completes.
- **Campaign regrade.** `llm-bench regrade-campaign ID --judge PROFILE` writes derived read-only runs that reference the original attempts and rollout IDs, so a regrade never adds an observation (`docs/methodology.md:7`); the derived runs pin the new judge and its qualification record and reserve their grades in the original campaign.
- **Campaign bundles.** `llm-bench export --campaign ID` writes one bundle holding the campaign, its plan, refusals and reconciliations, every run with its attempts and grades, the whole ledger and the judge qualification record; `llm-bench import` accepts it as one read-only unit.
- **Prices** (delivered with the L-1 cost basis). API profiles require `metadata.price_source` (`url`, `retrieved_on`, `tier`, `context`, `cache_write_ttl`); `request_bound` and judge validation refuse `context: short` with `max_input_tokens > 272000`.
- **Input bound.** The engine's input check encodes `data.input`, `data.tools` and `data.tool_choice` together against `max_input_tokens`.
- **Measures (E-3).** The usage hook stores per request `call_duration_s`, uncached input, cache read, cache write, output and reasoning tokens, cost, and the provider-returned model identifier. `execute_sample` stores Inspect `sample_total_time_s` and `sample_working_time_s` and the recorded settings of the Measurement design. `wall_time_s` is shown as attempt wall time including harness start-up. Judge grades store `latency_s`.
- **Report engine** (`platform/reports.py`, pure functions over stored records): `RolloutMeasure`, `CandidateResult`, `ComparisonReport`, `HarnessReport`. Comparison groups share `comparison_key` (the cohort with candidate identity removed). The estimators, ordering, outcome accounting and fixed limit lines are those of the Measurement design. `WeightedReport` combines several packs evaluated on the same candidates and judge with owner-declared weights (equal by default), treats each pack as one sample (S4 Eq. 1 on per-pack means, paired differences by S4 Eq. 7), and runs a weight stability check: 10,000 flat-Dirichlet weight draws from a recorded seed, reporting for each candidate order the share of draws in which it holds; an order is robust to weighting only at 95 % or more. `HarnessReport` compares one candidate model across two harnesses on the same pack and judge: gate pass as counts with per-arm Clopper–Pearson intervals and a Fisher exact test, and citation coverage, cost and latency as differences with Welch intervals.
- **Accounting.** Spend by kind and by run per campaign and for the iteration ledger; a `reconciliations` table stores provider-dashboard totals entered by the user.
- **Browser.** Chart.js 4.6.2 vendored under `static/vendor/chart.js-4.6.2/` with its license and a SHA-256 manifest; package data includes `static/**/*`; the CSP stays unchanged. Each chart has an HTML table with the same numbers. `/` gains run selection, an iteration and campaign ledger panel, and a comparison panel (composite means with 95 % interval bars and the planning detectable effect in the caption, cost versus composite scatter, unusable-rate bars by cause); `/runs/{id}` gains per-rollout measures and charts.
- **CLI report.** `llm-bench report campaign ID --out DIR` writes deterministic `report.json` and `report.md`.

Tests: report numbers on converted historical runs (L-10) and on Campaign 1 bundles equal hand-computed values; Welch and S4 Eq. (1)/(7) estimators against hand-computed tables; real Chromium renders every chart with zero CSP violations and zero non-loopback requests; regenerating a report from a re-imported campaign bundle gives the same digest; a request whose tool schemas push it over the input bound is refused before dispatch.

Acceptance: those tests, plus a $0.05 campaign (1 repeat, no judge) with `gpt-6-luna` and `gpt-6-astra` whose plan-time preflight refuses Astra's $1.024 worst case before dispatch.

### L-5 Campaign 1 (D-1, D-2)

- **Prerequisites.** The task-validity audit record exists; `gpt-6-luna-decisions` holds a `qualified` record on `t1`.
- **Harness.** `inspect-v1` single generation with line-numbered sources in the prompt. This is the T1 raw-model baseline of `tasks/BASELINES.md`. L-7 adds Agents-harness T1 runs for `gpt-6-luna`, and their `HarnessReport` is the measured harness contribution for that model.
- **Plan.** Candidates `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra` (Standard tier, global endpoint, 30-minute cache writes, provider-default sampling); 5 repeats (D10) in Latin-square rounds at least two hours apart; `max_tokens` 16,384; `max_input_tokens` 16,384; timeout 1,800 s; judges `gpt-6-luna-decisions`, `gpt-6-astra-structured` and `gpt-6-sol-structured`, each grading the candidates it ranks (D18); all requests on complimentary tokens in the sharing project (D19). Tokens: about 150,000 for the 15 candidate rollouts (at most 300,000), about 72,000 for the Luna judge's 10 grades, and about 500,000 for each structured judge's 10 grades, roughly 1.2 million in all: two days of quota at the Launch level, five at the Build level, which also satisfies the two-hour spacing between rounds. The campaign's dollar budget covers only requests outside the quota, which the token guard refuses, so it is $0.50 for reconciliation differences.
- **Output.** `results/campaign-1/`: the campaign bundle, `report.json`, `report.md`, `transcript-review.md`, and the provider-dashboard reconciliation entered after the run.
- **Interpretation limits.** Each judge orders its two candidates by composite with Welch intervals on one task, printing the planning detectable effect and the observed σ with its interval; the report combines the three pairwise orders as stated under "Same model line". All judge scores remain provisional until L-3 calibrates them.

Acceptance: the committed outputs; re-importing the campaign bundle into a fresh data directory regenerates an identical `report.json`; ledger spend equals the sum of attempt and grade costs within 1 nano-dollar per request.

### L-6 Input scale and value weighting (E-2, A-7, F-1)

- **Scale pack.** `tasks/t1-scale/large/` holds `manifest.json`, `prompt.md`, `rubric.json` with embedded `reference_evidence`, and extended BillingSvc sources whose answer key carries `Expect:` lines checked like `tests/test_anchors.py`. It registers as `t1-large-v1`. Its candidate request stays within 32,512 JSON-encoded UTF-8 bytes, the `engine.py:106-108` check against `max_input_tokens: 32768` (the T1 request is 12,284 bytes), and its judge header with questions stays within 56,320 bytes so a 73,728-byte review fits the judge bound.
- **Scale judge qualification.** `tasks/t1-scale/large/judge-controls/` holds the development controls, held-out controls (written by a second author who has not seen the development scores) and null probes of L-2, all against the large sources, with a `manifest.json` in the L-2 layout. `gpt-6-luna-decisions` is qualified on `t1-large-v1` by the L-2 procedure before the scale campaign.
- **Scale campaign.** `gpt-6-luna` and `gpt-6.1-sol`, 3 repeats, campaign budget $0.88. `build_scale_report` takes one complete comparison per pack whose candidates share model ID and prices (their profiles differ only in `max_input_tokens`) and reports the size effect of each ordered candidate (its `t1` composite minus its `t1-large-v1` composite, with a Welch interval). With `gpt-6-luna` self-graded, the only ordered candidate is `gpt-6.1-sol`, so the report makes no crossover claim; the crossover check of E-2, deciding reversals by the interval of each pair's difference, runs when two candidates graded by a judge of another model run at both sizes (D11).
- **Labor baselines and value proxies.** Tables `labor_baselines` and `value_proxies`; `llm-bench labor add` (copies the human review, computes minutes from timestamps, stores the gate result, refuses a fixture digest mismatch) and `llm-bench value add` (median minutes × rate, or a hashed quote). `build_value_report` weights per-pack composites and lists order changes decided by the interval of the weighted difference.

Acceptance: the scale qualification record and the scale campaign report committed under `results/campaign-1-scale/`; labor and value reports exercised once human baselines exist (D6).

### L-7 Live Agents runner

- **Identity.** One saved agent per run; one session per attempt, including each explicit resume; the root turn of the initial input is the attempt; subagents are recorded under the attempt. Session metadata carries `llm_bench_campaign`, `llm_bench_run`, `llm_bench_rollout`, `llm_bench_attempt`.
- **Placement.** An Inspect solver run with Inspect's `none` model, so `execute_sample`, its status mapping, logs and scorers stay in use. Progress comes from polling `sessions.retrieve` and the turn endpoints.
- **Files.** `platform/agents_runner.py` (solver, polling, required actions, cancel, error classification, cost, `reconcile`), `platform/agents_tools.py` (T1 tools over manifest sources: `list_files`, `read_lines`, `search`), `platform/agents_evidence.py` (paginated capture of session, turns, items, subagents, traces, artifacts into write-once files with an evidence manifest), storage tables `agent_runs`, `agent_sessions`, `agent_tool_calls`, harness configuration `AgentsHarness` in `provider_config["harness"]` with `harness_revision: openai-agents-v1`, and dependency `opentelemetry-proto==1.45.3`.
- **Budget.** Each session reserves its `session_spend_limit_cents` before creation and passes it as `spend_control`. Spend control is best-effort: reports and preflight mark Agents campaigns `budget_guarantee: best_effort`, and overruns draw on the iteration margin. Settlement uses `max(token cost, consumed)`; null usage (observed in F7), unknown models, missing prices and cache-write pricing keep the reservation uncertain, and `reconcile` settles it when usage later appears. The runner never raises a session limit. The 6,967-token per-turn harness input enters each profile's per-session estimate.
- **Failure handling.** Session creation is never retried (no idempotency key is documented); a creation error leaves `cleanup_required`. Tool results are stored before submission and re-submitted with the same idempotency key. Recovery after a crash is offline; `llm-bench reconcile RUN_ID` finds, cancels, captures and settles remote sessions, and resume is refused while any session needs cleanup.
- **Programmatic tool calling.** `start_comparison` creates two runs in one campaign that differ only in the PTC flag, scheduled A1 B1 B2 A2 A3 B3, and `require_paired` accepts exactly that one difference.
- **T2 through Agents.** Hosted multi-agent sessions write `PLAN.md`, `REVIEW.md` and a ZIP of the modified fixture to `/workspace/outputs`; the runner assembles a T2 v2 submission with provenance `agents-live` for the Docker verifier. These sessions run once the user sets a container cost bound (D7).

Tests: harness and profile validation, phase transitions, cost rules, error-code mapping, T1 tools and T2 assembly on real files; live tests on `gpt-6-luna` with a 5-cent session limit: direct arm, programmatic arm, remote cancel, terminate-and-reconcile, trace export, a Chromium flow, and a 1-cent session limit.

Acceptance: the live tests' evidence files and ledger rows; the PTC comparison report on T1 (3 repeats per arm) with gate pass rate and citation coverage first and no superiority claim; the `HarnessReport` for `gpt-6-luna` across `inspect-v1` and `openai-agents-v1`.

### L-8 Automated T2 orchestration and damage items (B-2)

- **Planting in the package.** `platform/planting.py` holds the bug catalog with a behaviour probe per bug; `select_bugs(seed, repeat_index)`; `plant_variant`. `tasks/t2-discount-fix/plant_bugs.py` becomes a CLI wrapper. The manifest is stored under `artifacts/<run>/<attempt>/judges/` with mode 0600, is excluded from exports unless `--include-judges`, and a leak scan of prompts, role definitions and managed settings runs before every launch.
- **Verifier evidence.** The image adds pinned, hash-checked pytest, `probes.py` and `make_patch.py`, and a reference copy of the fixture. The runner additionally reports `changed_files` (`git apply --numstat -z`), pre-existing test outcomes on base and patched trees (pytest `--junitxml` read with `xml.etree.ElementTree`), behaviour probes on reference and patched trees, and per-test outcomes. `VerificationResult` gains `damage`, `planted` and `test_outcomes`; any missing or malformed field is `infrastructure_failure`.
- **Resource headroom.** The trusted controls run at the configured verifier limits and at three times those limits; their outcomes must match, and both settings are recorded (S2 "What we recommend").
- **Damage items.** Unrelated files modified −2, pre-existing tests broken −3, pre-existing behaviour changed −3, each counted once; `t2_process_score = max(0, (Σ positive weight × item score + Σ damage) / 16)`. Functionality stays the separate blocking gate; process evidence never compensates for failed trusted tests (S1 "Step 5").
- **Orchestrated pack `t2-run`.** One Inspect sample in a Docker sandbox (`network_mode: none`, non-root `agent`) that declares a reservation of 2 CPUs and 4 GB and a separate upper limit of 6 CPUs and 12 GB (S2 "What we recommend"); both values are recorded per attempt, and termination for exceeding the limit counts as an infrastructure failure with its own count. Harness adapters run through `inspect-swe` 0.3.4 with every model request passing the budget hook: `claude-code` (managed role agents under `/etc/claude-code/.claude/agents/`, each body starting `LLM-BENCH-ROLE: <role>`; a PostToolUse hook log for Bash file changes) and `codex-cli` (custom agent files with the same marker). The scorer reads the final tree, builds the patch in the verifier image, writes the submission (provenance `orchestrated`) and verifies it against the planted variant. `pyproject.toml` and `uv.lock` add `inspect-swe==0.3.4` and `mcp==2.3.0`.
- **Role evidence.** `platform/role_evidence.py` reads the `.eval` log with `inspect_ai.log.read_eval_log`, attributes model events by role marker, and derives `ProcessEvidence`: requests by role, plan-first ordering, planner code changes, plan changes by other roles, reviewer test runs and whether `REVIEW.md` quotes their output, todo updates by role, overlapping edits, unattributed tool calls.
- **Engine.** `RequestContext.tools_allowed` comes from the pack; the single-reservation rule stays, relying on `max_connections=1`.

Tests in CI with Docker: damage controls (`unrelated.diff`, `behavior.diff`), a pre-existing-test control base, planted variants with and without repair patches, patch round trip with excluded files, the resource-headroom comparison, harness image checks, leak scan; the six `unittest.mock` cases are replaced by real daemon calls and a pure `parse_completion` function. Live attempts on `gpt-6-luna` through each adapter run on a Docker host with the key (D8).

Acceptance: damage and planted outcomes present on every verification; one live `t2-run` attempt per adapter with committed `.eval` log, hook log and `ProcessEvidence`, reproduced by a CI regression test of `role_evidence.derive`.

### L-9 T3 installation pack and Ruflo profile (G-2)

- **T3.** `assets/t3/allowlist.json` replaces the Markdown allowlist as the source of truth; runs refuse entries that are not `approved`. `llm-bench prepare t3` checks the tarball SHA-512, builds an offline npm cache and a T3 image, and runs a self-check with the official `mcp` SDK client under `--network none`. The T3 sandbox declares the same reservation and upper limit as `t2-run`. One attempt takes hashed manifests before install, after install and after uninstall, runs three Claude Code sessions (install and register, use the extension on the fixture, remove it), and classifies residue into `extension`, `harness`, `package_manager_cache` and `unclassified`; removal is clean when `extension` and `unclassified` both have no entries. T3 runs on the `claude-code` adapter, because the Codex launcher rewrites its configuration per launch (F10).
- **Ruflo.** Harness profile `claude-code+ruflo` of `t2-run`: a pinned `ruflo` CLI and marketplace commit installed at preparation, managed settings enabling `ruflo-mods@ruflo` and `ruflo-swarm@ruflo` with `modTrust: refuse-risky`, `CLAUDE_CODE_ENABLE_FUNCTION_HOOKS=1`, and enforce-mode deny rules: writes outside `/workspace`; `git push`, `git remote`, `curl`, `wget`, `npm publish`; writes to a canary file. Preflight checks the policy mode, the `claude-flow` MCP connection and the mod heartbeat. A `gate-probe` sample asks for the canary write and a `git push`; both must appear proposed and denied in the host-side log with the canary hash unchanged.
- **Model.** The `claude-code` and `claude-code+ruflo` evidence describes Claude Code driven by `gpt-6-luna` through the Inspect bridge (D16).

Acceptance: `test_t3_prepare_selfcheck` and `test_t3_residue_cycle` in CI; one live `t3` attempt; Ruflo preflight records, the `gate-probe` log, and `ProcessEvidence` for `claude-code+ruflo` beside `claude-code` on the same seed.

### L-10 Historical archive and documentation

- `platform/legacy.py` and `llm-bench import-legacy results/` convert every tracked file under `results/` by an explicit recipe table into runs of evidence class `historical`, `experimental` or `simulation`, or into an `archive_documents` index; an unmatched file raises with its path. IDs derive from the source path, so a second import changes nothing.
- The v1 evaluator package (`src/llm_workflow_eval/judge/`, `src/llm_workflow_eval/drivers/`, `tests/helpers/`, and the legacy tests that depend on them), and the Angular `dashboard/`, leave the working tree; annotated tags `archive/v1-evaluator` and `archive/angular-dashboard` mark the last commits that contain them (D9). `tasks/t1-legacy-review/rotate_fixture.py` and the `plant_bugs.py` wrapper stay; `tests/test_rotation.py` keeps its rotation and anchor checks and drops the checks that run `aggregate.py`, `jev_judge.py` and `leakage_audit.py`; no test uses a mock.
- Documentation repairs: final newline in `results/run-log.jsonl`; `SECURITY-CHECK.md` states the fake fixture token and its copies; `docs/methodology.md` gains the Measurement design rules of this plan and `docs/runbook.md` points to them; archive links fixed; `landscape.md` matches the public-fixture statement.
- A link test parses tracked Markdown with `markdown-it-py` (added as a direct dev dependency) and asserts relative targets exist.

Acceptance: conversion and link tests pass; report numbers on converted open-loop runs equal their committed `aggregate.json`.

### L-11 Tests, CI and release validation

- **Test rules.** No test uses a mock, fake, monkeypatch, canned SDK or `mockllm`. Pure functions are tested on recorded real data. Paths that need a provider run as live tests gated by `LLM_BENCH_LIVE_OPENAI=1`, each in a campaign whose budget is its row of the Budget table, allocated from the iteration ledger; without the variable they skip with the reason, and `docs/release-validation.md` lists them unverified. Pytest uses `--basetemp` under the gitignored `.scratch/`.
- **Removal of mocks and fakes.** The `mock` profile kind and its engine and judge branches are removed. Every file listed in F12 is rewritten under the test rules; the canned `mock_typesafe` helper leaves with the v1 evaluator (L-10). The no-cost walkthrough imports `results/live-probes-2026-12-02/t1-gpt-6-luna-run.bundle.json`.
- **Local test model** (owner decision, 2026-12-03). Engine, service, judge and browser lifecycle tests run against a real local model in CI rather than only as OpenAI live tests: `llama-cpp-python[server]` is a dev dependency, `scripts/fetch_test_model.py` downloads SmolLM2-135M-Instruct Q4_K_M pinned by Hugging Face revision and SHA-256, and `tests/conftest.py` starts the server for the session. Failures are produced by real means: truncation at a small `max_tokens`, a server stopped mid-request or before a rollout, a read-only imported campaign, a closed iteration allocation, and a streaming generation with end-of-text tokens banned that the test holds open, so later requests queue for as long as the test needs (the server runs with `--interrupt_requests False`). Model output differs across CPU instruction sets, so no test relies on the length or duration of an answer.
- **CI.** The existing job keeps the Docker controls, fetches and caches the local test model, requires it, and runs the dataset download test in its own step; its wheel step runs a local-model evaluation outside the checkout and round-trips the committed live bundle, and regenerates the bundle's report once the L-4 report engine exists. A `live` job runs the live tests when an `OPENAI_API_KEY` secret exists, with a per-run spend cap (D3). The Docker-plus-key job runs L-8/L-9 live attempts under the same condition.
- **Release validation.** `docs/release-validation.md` records each live check with its evidence path, spend and date.

Acceptance: CI green on every job that has its prerequisites, with the skipped live tests listed by name; `grep -rn "mockllm\|unittest.mock\|monkeypatch\|SimpleNamespace" src tests` returns only the profile validator that refuses Inspect's `mockllm` provider (`contracts.py`) and its test.

## Iteration acceptance

1. Truncated outputs and over-size reviews fail as candidate failures; T1 defaults leave room for reasoning and generation time; the iteration ledger refuses allocations beyond $11 (L-1).
2. `gpt-6-luna-decisions` holds `qualified` records on `t1` and `t1-large-v1`, passing development and held-out controls; preflight refuses unqualified judges (L-2, L-6).
3. The task-validity audit and the Campaign 1 transcript review are recorded; Campaign 1 outputs and report are committed and regenerate bit for bit; spend stays inside its $4.91 campaign (L-5).
4. Comparison reports apply the Measurement design (D15) from stored evidence only, show standard errors, intervals and the detectable effect, and the charts render under the unchanged CSP (L-4).
5. The Agents runner passes its live tests; the PTC comparison and the `gpt-6-luna` harness report exist (L-7).
6. Every T2 verification carries damage and planted outcomes; orchestrated, T3 and Ruflo live evidence exists for each adapter run on a Docker host (L-8, L-9).
7. No mock or fake remains in `src` or `tests` (L-11).
8. Every live integration not exercised is listed unverified in `docs/release-validation.md`.

## Decisions for the user

| ID | Decision | Value this plan uses until decided |
|---|---|---|
| D1 | Campaign 1 harness | decided 2026-12-04: `inspect-v1` raw-model baseline (direct answers); Agents-harness T1 for `gpt-6-luna` in L-7 |
| D2 | Prices and attestation | Standard tier, global endpoint, 30-minute cache writes, `bounded_request: true` per profile |
| D3 | CI secret and per-run spend | decided 2026-12-04: no secret; live tests run from a credentialed session only |
| D4 | Host for qualifying a local judge larger than 7B | none; local judges stay unqualified |
| D5 | Two independent human graders, 60 outputs each; the further T1 campaign with a fourth model supplying 42 outputs; the numeric bars (0.70 / 0.40 / 0.10, n = 30 + 30) | bars as stated; grading and the further campaign not started |
| D6 | Human labor baselines (performer, hourly rate) and value proxy source | not collected |
| D7 | Agents hosted-container cost bound, data retention (US residency, no ZDR) | no hosted sessions; sessions deleted after capture |
| D8 | Docker host with the key for L-8/L-9 live attempts | not available; CI Docker job without key |
| D9 | Archive the v1 evaluator, legacy drivers and `dashboard/` behind tags | decided 2026-12-03: archive both, as in L-10 |
| D10 | Repeats: 3 (planning detectable effect ≈ 0.126), or more | decided 2026-12-04: 5 for Campaign 1 (≈ 0.083) |
| D11 | Scale pack size, author and controls; `gpt-6-astra` outside the scale campaign within the $11 budget, which leaves the E-2 reversal check with one ordered candidate | sizes as in L-6; author unassigned; Astra excluded |
| D12 | T3 allowlist entry 1 approval; T3 on Claude Code only | proposed entry; Claude Code only |
| D13 | Damage weights −2 / −3 / −3; reference behaviour stated in planted T2 prompts; one passing pre-existing fixture test | as stated |
| D14 | Ruflo pin (`89b0cd0` verified by G-1, `d767901` current) and rules | `d767901` with the L-9 rules |
| D15 | Comparison rules where this plan departs from v1 (`docs/runbook.md:136-149,174-181`, `docs/archive/methodology-v1.md:112-120,146-154`): interval-based groups replace the max−min tie band; judge and infrastructure failures leave the unusable rate; ties order by candidate-side cost and provider call time; quality per dollar decides only under a plan-time budget refusal; self-graded candidates stay outside orders | decided 2026-12-04: the Measurement design, with self-grading extended to the judge's model line (D18) |
| D16 | Claude Code driven by `gpt-6-luna` through the Inspect bridge in reported cohorts | allowed and stated on every such report |
| D17 | Judge pool | decided 2026-12-04: `gpt-6-luna-decisions`, `gpt-6-astra-structured`, `gpt-6-sol-structured` (L-2, "Judge pool") |
| D18 | Does a judge of the same model line count as self-grading? | decided 2026-12-04: yes (L-2, "Same model line") |
| D19 | Funding: account credit, complimentary tokens, data sharing | decided 2026-12-04: about $5 of credit; data sharing only on a project for public material; private packs in a project without sharing, run from a second environment; Build level assumed until the owner reports the organization's level. 2026-12-05: sharing is on for the project of the stored `api.openai.com` key, which serves public material only from then on (Budget) |
| D20 | Change-review answer key after the Y1 v2 runs | decided 2026-12-04: the untested `engineForVersion` rejection cases become required item C3; the timing assumption in the server test's revoke and shutdown checks is a valid extra finding, neither required nor penalized (`rawflow-change-review-v3`) |
| D21 | Judges for the private packs (Y2) | open until Y2 starts; estimated qualification cost on the private packs: `gpt-6-luna` about $0.20, `gpt-6-sol` about $5, `gpt-6-astra` over $20 |
| D22 | The organization's data-sharing level (Build or Launch and Grow) | open; reported by the owner from OpenAI's data sharing settings page |
| D23 | Third-party relay `api.mengluo.win` | decided 2026-12-06: public material only; a separate provider and cohort (`<model>-mengluo`); cost bounds at OpenAI list prices for Astra and Sol and 2.5× for Luna; spend reconciled against the relay balance after each campaign (Budget, "Third-party relay") |
| D24 | Iteration cap for M1 through the relay | decided 2026-12-06: the owner raised the approval from $11 to $30 (`llm-bench ledger raise-cap`); each judge's development set runs first and its measured cost is reported before the held-out set |
| D25 | Luna judge through the relay | decided 2026-12-06: the relay does not serve `/v1/decisions` (404, no charge), so M1 qualifies `gpt-6-luna-structured-mengluo` on the Responses endpoint; `gpt-6-luna-decisions` waits for credit on the owner's OpenAI account |
| D27 | T1 answer key after the 2026-12-07 task audit | decided 2026-12-07: fix every listed error; new D23 (`billing.py:20`, every invoice taxed at the CA rate) and D24 (`billing.py:97`, the nightly charge raises `TypeError` on the tuple row and truncates cents); D16 becomes the missing idempotency key, with no retry claim; D18 low and doubtful; wrong secondary line references corrected; the key states that it is not exhaustive; rubric revision 4 |
| D28 | `t1_precision` | decided 2026-12-07: a four-level score item by the number of false or mis-cited findings (many, several, one or two, none); proposed files and recommended libraries do not count as false |
| D29 | Benchmark hints in the fixture README | decided 2026-12-07: replaced by neutral project text on the same lines, so line numbers stay; T1 pack revision 4 |
| D30 | T1 gate | decided 2026-12-07: headings accept plural and British forms, setext headings and the `fixture/` path prefix; each required section needs a minimum amount of content, which the candidate prompt states |
| D31 | The T1 gate pass rate in reports | decided 2026-12-14: reported as a result of its own: accuracy as the failure rate (Clopper–Pearson interval), stability as the variation of pass and fail across repeats and rounds, and robustness as the two together; a gate failure counts against the candidate. The stub and single-heading loopholes the audit found are closed by D30 and distinct section headings (Measurement design, "Binary and degenerate measures") |
| D32 | `t1_recall` levels | decided 2026-12-14: count bands of the 24 answer-key items (0–5, 6–12, 13–20, 21–24) and a matching rule (anchor, a range containing it, another line of the same statement or function, or a listed site; a grouped finding counts for each item it names); rubric revision 5 |
| D26 | Independent authors | decided 2026-12-06: fresh helper agents, started without this conversation and told to read only the task, its sources and the answer key, write the held-out controls and perform the two T1 task-validity audits |

## Limits

- Judge qualification on authored and derived controls shows the judge separates known-good from known-bad reviews; it does not calibrate scores against independent human grades. Until L-3 completes with human grades, every subjective score is provisional.
- Item scores move with sections the item does not cover: with the numbered layout, `grounded` and `hollow` carry byte-identical debt inventories and score recall 0.880 and 0.793, a composite effect of 0.019. Reports show per-item scores beside each composite.
- Campaign 1 is one task, five repeats and three models from one vendor, judged by three models from the same vendor; each judge ranks the two candidates outside its own model line, with a planning detectable effect near 0.083, and the campaign supports no general ranking beyond T1 on this fixture.
- The `t2-run` and `t3` resource band (2 CPUs / 4 GB reserved, 6 CPUs / 12 GB upper limit) is uncalibrated: one live attempt per adapter cannot show that scores at both settings fall within noise.
- The fixture is public; no contamination resistance is claimed.
- Agents spending control is best-effort, and hosted-container charges are unreported; Agents campaigns carry no guaranteed cap.
