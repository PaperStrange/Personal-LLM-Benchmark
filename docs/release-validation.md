# Inspect platform release validation

Validated on Python 3.12 in the managed Linux workspace on 2026-12-02. No paid model calls were made. Software checks, simulated executions and live provider validation are distinct evidence.

## Verified software behavior

- The exact Inspect AI, Inspect Evals and OpenAI SDK pins resolve together. `uv.lock` contains the complete resolved environment; `uv lock --check` passes.
- All 104 legacy evaluator tests pass after replacing an obsolete absolute test path.
- The complete current test suite includes contracts, exact citations, provider adapters, budgets, lifecycle, import/export, web protections and actual Chromium flows. Final result: **238 passed, 1 skipped (live Docker), 123 subtests passed**. One third-party Pydantic deprecation warning remains; there were no test failures.
- Chromium launches a simulation evaluation, follows progress, reloads saved results, exports a bundle and reopens it in a separate offline archive. Browser JavaScript reports no errors or external asset requests.
- A second Chromium flow cancels after the first completed rollout, restarts the server and explicitly resumes. The original completed attempt stays unchanged; three rollout identities, the campaign and ledger history are retained.
- A freshly built wheel installs into an isolated environment and runs from outside the checkout. Installed CLI, task assets, Jinja templates and an actual Inspect simulation evaluation work. Distribution contents exclude bytecode.
- The Inspect viewer starts on loopback, returns HTTP 200 and terminates when its owning service closes. The browser links to it when started by `serve`.
- Actual Inspect mock-provider dispatch tests confirm exhausted budgets, reservation failures and dispatch-marker failures send no model request. Ambiguous timeout sends exactly one request, remains unscored and retains its reservation. Missing/disabled budget hooks fail preflight; retry/replay attempts propagate the required stop exception.
- Grading identities do not add rollouts. Tests reject incompatible configurations, changed grading configuration, stale artifacts, archive path traversal, contradictory import identities and edits to read-only imported ledgers. Crash recovery reconciles durable completion records before explicit resume.
- Decisions contract tests cover predicate/score/choice mapping, fractional values, distributions, missing confidence, refusal/missing/invalid answers, usage accounting, no automatic SDK retries and untrusted-evidence controls. These are mocked judge smoke checks, not live calibration.

## Prepared offline execution

The pinned upstream factories were prepared using the actual datasets: 12,032 MMLU-Pro test cases and 1,319 GSM8K test cases, plus GSM8K's required training examples. Their pinned revision IDs, upstream parameters and frozen smoke IDs are stored with the packs.

The complete Hugging Face cache layout is preserved. For a `datasets` 5.2 offline configuration lookup issue, preparation additionally saves native dataset snapshots keyed by the exact pinned factory request. Offline factory construction reads those snapshots while retaining upstream prompts, selection and scorers. Inspect also writes its own derived dataset cache; that cache is not immutable source evidence.

An actual service run with both `socket.socket.connect` and `socket.create_connection` blocked completed T1 (one case), MMLU-Pro (28 cases, two per subject) and GSM8K (20 cases). All 49 attempts were scored, with zero connection attempts and zero API charges. The candidate was the explicit mock provider; its deliberately non-answer outputs scored zero. This verifies disconnected execution plumbing, not model capability or a provisioned local endpoint.

## Remaining live integration limits

- Docker socket access is denied in this workspace. The live container control test is skipped locally. The verifier's good, deliberately defective and early-exit controls are packaged; CI explicitly builds the trusted image and requires these controls to run. This document does not claim that remote CI has passed until its result is observed.
- No configured live API credential or provisioned local inference model was used. Real candidate inference and local/Decisions judge validity remain unverified.
- Decisions paid dispatch requires verified bounded semantics and configured applicable pricing. Unknown costs retain reservations; the application ledger is not an unconditional guarantee about provider billing.
- T2 submission directories enter through `llm-bench import DIR --t2`; their verification records, patch, plan, review and optional Agents trace are visible/exportable through the browser. Browser file import accepts portable evidence bundles.
- Live Agents execution, automated T2 orchestration, T3 installation, automatic calibration and broad historical conversion remain deferred as specified in the plan.

These limits prevent a claim that every live release acceptance criterion is met. The implementation and automated software checks are delivered; live qualification requires the corresponding model/provider/container environment.

## Mock-free test suite — 2026-12-03

The `mock` profile kind and the simulated Inspect outputs are removed; a profile naming Inspect's `mockllm` provider is refused. The platform's tests use no mock, fake or monkeypatch. Pure functions run on recorded provider responses and usage from `results/`; engine, service, judge and browser lifecycle tests run against SmolLM2-135M-Instruct served by `llama-cpp-python` 0.3.38 (`scripts/fetch_test_model.py`, `tests/conftest.py`). Real conditions replace the former fakes: truncation at 8 output tokens, a server stopped mid-request or after the first rollout and restarted on the same port, a read-only imported campaign, a closed iteration allocation, a priced local judge whose bound exceeds the campaign budget, and a streaming generation with end-of-text tokens banned that a test holds open so that later requests queue (a background regrade, a cancellation in the browser, a request lost mid-flight). No test relies on the length or duration of an answer: the first CI run showed that the model's output differs between this workspace and the CI runner. The three Chromium flows (launch to saved result, cancel-restart-resume, a truncated answer shown as `candidate_failure`) run against the same model.

Result in this workspace with Chromium and the local model required, before the v1 evaluator was archived: **271 passed, 11 skipped**; after the archive removed its legacy tests: **198 passed, 11 skipped**.

CI at commit `9129382` (GitHub Actions job 144474034871, 2026-12-03) passed every step: the suite with Chromium, the local model and Docker required, **203 passed, 6 skipped** (the three OpenAI live tests, the two Qwen judge tests and the dataset download test, which then ran in its own network step and passed); the wheel installed outside the checkout ran a local-model evaluation and round-tripped the committed live bundle. The skipped tests are five Docker verifier tests (no Docker daemon here; CI runs them), three OpenAI live tests and two tests that need the Qwen2.5-7B judge server (all five passed in this workspace on 2026-12-03 with their environment, see below), and the dataset download test, which passed here with `LLM_BENCH_NETWORK_TESTS=1`. The earlier sections of this document describe the 2026-12-02 release, whose checks used the simulation provider.

## Responses endpoint judge — 2026-12-05

The structured judge adapter on the Responses endpoint runs in tests against `llama-server`, built by `scripts/build_llama_server.py` from the llama.cpp source inside the locked `llama-cpp-python` 0.3.38 source distribution, serving the same SmolLM2-135M-Instruct model with temperature 0 and seed 0 as server defaults. The tests grade a two-item rubric with one request per item, settle a priced profile at the server's reported usage including cached input tokens, record a reply stopped at 4 output tokens as an unavailable grade with settled reservations, and complete a judged run through the service with the candidate on `llama-cpp-python` and the judge on `llama-server`. `llama-server` reports `completed` for a reply stopped at the output limit, so the adapter's `incomplete` and refusal branches wait for the first live OpenAI grades.

Result in this workspace with Chromium, the local model and `llama-server` required: **209 passed, 11 skipped** (the five Docker verifier tests, three OpenAI live tests, two Qwen judge tests and the dataset download test). CI at commit `f88325d` (GitHub Actions job 145579702865) passed every step, **214 passed, 6 skipped**; its uncached `llama-server` build took 4.5 minutes, and later runs restore it from the cache.

## Daily token guard — 2026-12-06

The iteration ledger's token guard runs in tests on real SQLite files (holds, settlement, release, uncertain requests, a request whose window crosses 00:00 UTC, conflicting daily quotas, a report above the held tokens) and on both local servers: a complimentary candidate run through the service on `llama-cpp-python` and a complimentary judge grade on `llama-server`, each settled at $0 with the reported tokens and its list price, and a judge request larger than the day's remaining quota refused before any request. An existing iteration ledger file opens with the new table and keeps its records. Result in this workspace with Chromium, the local model and `llama-server` required: **224 passed, 11 skipped**. CI at commit `2a13c8c` (GitHub Actions job 145939409213) passed every step, **229 passed, 6 skipped**.

## Live checks of the live evaluation iteration

Real provider calls made while delivering the [live evaluation plan](plans/live-evaluation-campaign.md); each row names its evidence. Spend is settled in the application ledger unless stated otherwise.

| Date | Check | Evidence | Spend (USD) |
|---|---|---|---|
| 2026-12-03 | T1 on `gpt-6-luna` at 16,384 output tokens and 1,800 s: `stop_reason: stop`, attempt `completed`, gate passed (L-1) | `results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json` | 0.003160 |
| 2026-12-03 | Decisions judge through `grade_output`, judge adapter revision 2: six controls × 3 repeats, Q1–Q9 pass in every repeat (L-1) | `results/live-probes-2026-12-03/decisions-adapter-revision-2.jsonl` | 0.006082 |
| 2026-12-03 | Local structured judge (Qwen2.5-7B-Instruct Q4_K_M, llama-cpp-python 0.3.38): one schema-constrained request per rubric item, six controls × 1, every call `completed`; Q1–Q7 fail, so the judge stays unqualified (L-1, D4) | `results/live-probes-2026-12-03/local-qwen2.5-7b-structured-per-item.jsonl` | 0 (compute unmeasured) |
| 2026-12-06 | Relay `api.mengluo.win`: one Responses judge request each to `gpt-6-luna`, `gpt-6-astra` and `gpt-6-sol` with the strict `text.format` schema, all answered; `/v1/decisions` answers 404 (D23, D25) | `results/live-probes-2026-12-06/README.md` | 0.002498 (external entry) |
| 2026-12-14 to 2026-12-18 | T1 judge qualification through the relay, nine runs of five profiles (L-2, D33): `gpt-6-astra-structured-mengluo` **qualified**, Q1–Q10 in every repeat (record `c7a9dbb879a740bc8f8418f5c4c4c039`); Luna and Sol disqualified at low and at medium reasoning effort; two runs ended on relay errors without a verdict | `results/qualification-2026-12-14/README.md` | 9.770932, of which 0.41984 uncertain (relay log: 8.144756) |
| 2026-12-14, 2026-12-17 | Two diagnostic requests asking `gpt-6-sol` to explain a level it gave the T1 reference review | `results/qualification-2026-12-14/sol-trust-diagnostic.jsonl`, `sol-precision-diagnostic.jsonl` | 0.03411 (external entries) |

Live tests skip without their environment, and CI does not provide it. Each was run in this workspace on the date shown:

| Test | Needs | Last run | Spend (USD) |
|---|---|---|---|
| `tests/test_platform_judges.py::test_live_decisions_judge_grades_grounded_control` | `LLM_BENCH_LIVE_OPENAI=1`, an OpenAI credential | 2026-12-03, passed | 0.000166 |
| `tests/test_platform_judges.py::test_live_local_structured_judge_sends_one_request_per_item` | `LLM_BENCH_LOCAL_JUDGE_URL`, a loopback OpenAI-compatible server with `qwen2.5-7b-instruct-q4_k_m` | 2026-12-03, passed | 0 |
| `tests/test_platform_judges.py::test_live_local_judge_timeout_keeps_reservation_uncertain` | as above | 2026-12-03, passed | 0 |
| `tests/test_platform_live.py::test_live_campaign_beyond_the_iteration_ledger_is_refused_before_any_run` | `LLM_BENCH_LIVE_OPENAI=1`, an OpenAI credential, `LLM_BENCH_SPEND_LEDGER` | 2026-12-03, passed | 0 |
| `tests/test_platform_live.py::test_live_t1_run_completes_at_16k_inside_its_allocation` | as above | 2026-12-03, passed: `stop_reason: stop`, $0.05 allocated, $0.046058 returned at closure | 0.003942 |

The iteration ledger for the $11 approved on 2026-12-02 was created on 2026-12-03 with a $0.50 margin. It records $0.141742 of earlier spend as external entries, one per evidence file.

The local server ran with `--logits_all False`: llama-cpp-python's server keeps logits for every prompt token by default, which for Qwen's 152,064-token vocabulary is about 0.6 MB per token, and the default ran out of memory on the 21.7 KB T1 judge input in a 15 GB workspace.

## Commands

```bash
uv sync --locked --group dev
LLM_BENCH_REQUIRE_BROWSER=1 uv run pytest tests -q
uv build
# On a Docker-capable computer:
uv run llm-bench --data-dir .bench-data prepare t2 --verifier
LLM_BENCH_DOCKER_TESTS=1 uv run pytest tests/test_platform_verifier.py -q
```

CI also installs the wheel outside the source tree and exercises the installed application. Browser acceptance requires Chromium (`uv run playwright install chromium`, or an installed `chromium` executable).
