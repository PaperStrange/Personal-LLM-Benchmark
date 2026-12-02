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
