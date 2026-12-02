# Next sprint: a usable, lightweight benchmark platform

## Summary and audit baseline

**Retain the task assets and rebuild execution, scoring, and reporting around Inspect AI.** The repository contains useful evaluation ideas, but its current results cannot reliably support model or harness comparisons.

The agreed release is a **personal local application, delivered by one engineer over two weeks**, with:

- Browser launch, progress, cancellation, results, and export.
- Online APIs and prepared offline inference.
- Custom workflow packs plus MMLU-Pro and GSM8K.
- Automated T1; sandboxed verification of imported T2 work; experimental T3 archives.
- An optional **OpenAI Decisions judge this sprint**; live **Agents API execution next sprint**.
- A default **$25 campaign budget**, shared across candidate and judge calls.

Audit covered checkout `7d530be`, evaluator code, drivers, rubrics, evidence, dashboard, packaging, tests, and current primary-source documentation through December 2, 2026.

**Verified checks:** 104 Python tests ran: 101 passed and three errored. Angular production build passed; lint failed because its configuration is missing. No frontend test files exist. No tracked files were changed and no paid model calls were made.

## Findings driving reconstruction

| Priority | Finding and evidence | Required response |
|---|---|---|
| P0 | Execution paths broke during the source-layout migration. T2 and baseline drivers fail even on `--help`; the open-loop driver invokes nonexistent judge paths. [Driver evidence](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/drivers/qualification/gate2_driver.py:43) | Replace scattered drivers with one installed entry point; verify it outside the checkout. |
| P1 | Regrading the same output creates another UUID and is accepted as another independent rollout. Aggregation also accepts different tasks and models together. [Judge identity](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/judge/jev_judge.py:297), [aggregation](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/judge/aggregate.py:77) | Separate execution, retry, and grading identities; enforce compatible comparison groups. |
| P1 | T2’s normal gate checks keywords rather than executed correctness. A zero correctness score can still yield **81.25/100**, exceeding the passing threshold. [T2 gate](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/judge/t0_checks.py:154) | Make trusted executable tests mandatory for verified correctness; process scores cannot compensate for broken code. |
| P1 | A failed attempt can inherit an old successful judge file. Generation failures can occur before metadata is saved. [Result loading](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/drivers/open-loop/aggregate.py:55) | Persist attempts before execution; use immutable directories and explicit completion records. |
| P1 | Generated T2 code runs on the host with inherited environment variables. Temporary directories do not provide execution isolation. [Execution path](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/drivers/qualification/gate2_driver.py:366) | Execute imported code only inside a restricted verifier container. |
| P1 | The dashboard contains literal results and a hardcoded “100/100” test claim. It has no run service or ingestion pipeline. [Dashboard data](/workspace/Personal-LLM-Benchmark/dashboard/src/app/@core/data/benchmark-data.service.ts:23) | Replace the active dashboard with a small interface reading saved run records. |
| P1 | Customization is fixture-specific. Citation validation recognizes five hardcoded filenames; recall uses substring matching—`config.py:50` incorrectly credits `config.py:5`. | Derive valid files from the task manifest and parse exact citation boundaries. Label anchor hits as citation coverage. |
| P1 | Calibration combines simulated examples without typed provenance. The public repository contradicts its private-fixture claim, and 22 correlated debt checks are treated like task diversity. [Calibration](/workspace/Personal-LLM-Benchmark/src/llm_workflow_eval/judge/calibration.py:89), [methodology](/workspace/Personal-LLM-Benchmark/docs/methodology.md:56) | Separate simulation from real evidence, remove contamination guarantees, and keep pilot conclusions modest. |
| P2 | Three tests reference an old absolute workspace; the advertised CI workflow is absent. Budget and latency accounting remain manual procedures. [Broken test path](/workspace/Personal-LLM-Benchmark/tests/test_t0_ref_requirement.py:14) | Restore portable tests and CI; implement accounting in the execution path. |

Current research reinforces these priorities:

- Agent evaluations should distinguish observed outcomes, grader judgments, and infrastructure failures. Repeated assertions within one fixture are not independent tasks. [Anthropic’s evaluation guidance](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)
- Runtime limits affect measured performance, so record resource settings and classify infrastructure failures separately. [Infrastructure-noise study](https://www.anthropic.com/research/infrastructure-noise)
- Prompt/test consistency needs explicit validation: OpenAI’s July 2026 audit estimated that roughly 30% of SWE-bench Pro tasks had breaking issues. [Benchmark audit](https://openai.com/index/separating-signal-from-noise-coding-evaluations/)

Inspect is the best fit for this Python workflow pack because it already provides local/API providers, custom scorers, logs, recovery, and a viewer. Keep promptfoo, lm-evaluation-harness, and Harbor as possible later integrations rather than adding multiple execution engines now. [Inspect providers](https://inspect.aisi.org.uk/models.html), [evaluation sets](https://inspect.aisi.org.uk/eval-sets.html)

## Implementation design

**Foundation and interfaces**

- Target Python 3.12; pin `inspect-ai==0.3.294`, `inspect-evals==0.30.0`, and `openai==3.26.0`, then resolve and commit the dependency lock. Their declared dependency ranges overlap; installation compatibility still requires verification.
- Use FastAPI, Jinja2, and bundled JavaScript/CSS. Retire Angular from the active application path while preserving historical material.
- Provide one `llm-bench` CLI with preparation, run, resume, grade, import, export, and serve commands. CLI and browser invoke the same application service.
- Introduce versioned `TaskPack`, `RunConfig`, `AttemptRecord`, and `JudgeResult` contracts. Configuration selects prompts, fixture files, cases, rubrics, registered scorers, provider profiles, generation limits, and budgets.
- Store credential references in profiles; resolve secrets server-side from the environment. Browser submissions select registered components rather than arbitrary commands or Python imports.

**Browser and persistence**

Three screens:

| Route | Function |
|---|---|
| `/` | Saved runs, status, task, model, date, metric, and import action |
| `/new` | Pack, provider, online/offline mode, sample selection, repeats, limits, budget, preflight, and Start |
| `/runs/{id}` | Progress, scores, coverage, usage, errors, Cancel, Resume, Regrade, export, and Inspect viewer link |

Use SQLite for job state and the budget ledger; keep Inspect logs and artifacts on disk. Run one job and one model request at a time. Poll progress; reuse Inspect’s transcript viewer.

Bind to loopback by default, validate Host/Origin, protect mutation requests, and serve all assets locally. Shared hosting and accounts remain outside this release.

**Execution and evidence integrity**

- Assign campaign, rollout, attempt, and grading IDs separately. Save configuration and artifact digests before provider execution.
- Fresh runs disable response replay. Resume retains completed samples and creates linked attempts; regrading retains the original rollout identity.
- Disable automatic task/sample retries and preserve failed logs. After a crash, mark unfinished work interrupted; resumption is explicit.
- Comparison groups must match task/dataset revision, fixture, candidate configuration, harness, rubric, judge, and evidence class.
- Display successes, failures, unscored cases, and total coverage. Candidate failures count against task success; infrastructure and judge failures remain separately visible.
- Keep benchmark-native metrics separate. Three T1 repeats and academic smoke subsets receive no automatic “reliable,” superiority, or overall-ranking claim.
- Preserve old results as labeled archives. Do not invent missing provenance or silently reinterpret historical scores.

**Workflow and academic packs**

- **T1:** provide only manifest-listed source files to the candidate. Validate sections and exact citations before judging. Generalize the current fixture-specific checks. Preserve complete output; oversized evidence fails explicitly instead of silently truncating.
- **Judging:** support independent candidate/judge profiles, a local structured-output judge, and the Decisions adapter below. Deterministic-only runs remain useful when no judge is available; subjective scores then remain unavailable.
- **T2 imports:** accept a manifest, matching fixture digest, patch, plan, review, and optional trace. Apply and test the patch only in a non-root Docker verifier with no network, credentials, Docker socket, or broad host mounts. Trusted tests determine functionality; submitted role narratives and traces retain their stated provenance.
- Publish **T2 v2** before strengthening its verifier: invalid percentages and unknown/void invoices raise `ValueError` without mutation; discounts apply to the current stored total, compound on repetition, round half-up to cents, and preserve unrelated fields. Historical v1 evidence remains separate.
- **Academic packs:** use upstream `inspect_evals/mmlu_pro` and `inspect_evals/gsm8k` factories and scorers. Default to frozen smoke subsets: 28 MMLU-Pro cases, two per subject, and 20 GSM8K cases. Offer full pinned splits explicitly. Preserve upstream task parameters and record selected IDs. [Pinned implementations](https://github.com/UKGovernmentBEIS/inspect_evals/tree/v0.30.0/src/inspect_evals)

**OpenAI capabilities**

Implement **Decisions as an optional online judge**, not as a replacement for deterministic gates:

- Map existing boolean-style items to `predicate`, ordered rubric levels to `score`, and categorical items to `choice`.
- Preserve fractional scores, distributions, provider responses, usage, and rubric identity. Predicate probability is not judge confidence.
- Required refusals, missing answers, or invalid values make the composite unavailable. Decisions does not generate rationales; leave that field absent.
- Include its direct SDK calls in the common budget ledger. Disable SDK retries and explicit prompt-cache writes for the initial implementation.
- Test grounded, defective, and instruction-injected controls. Report these as judge smoke checks, with calibration still provisional. [Decisions documentation](https://developers.openai.com/api/docs/guides/decisions)

This sprint accepts **exported Agents session evidence** for inspection and T2 verification. Live integration is the first follow-up runner: separate session/turn identities, remote cancellation and recovery, and explicit harness configuration.

For that follow-up, compare direct versus programmatic tool calling with the same tasks and tools; record delegation, actual models, tool calls, tokens, latency, and outcome quality. Programmatic tool calling is enabled by default in Agents. Its spending control is best-effort, so live Agents cannot inherit a guaranteed hard-cap claim. [Programmatic tool calling](https://developers.openai.com/api/docs/guides/tools-programmatic-tool-calling), [Agents budget semantics](https://developers.openai.com/api/docs/guides/agents-api/sessions/manage#set-a-session-budget)

**Offline operation and budget**

- Add an explicit online preparation step for dependencies, pinned dataset caches, and verifier images. Local model weights are provisioned separately.
- Offline preflight requires all assets and a reachable local model. Disable dataset downloads and cloud fallback; browsing and regrading saved evidence work disconnected.
- Preserve the upstream Hugging Face cache layout: these academic factories load their datasets during construction, before subset selection.
- Enforce the $25 application ledger across candidate calls, judge calls, retries, resume, and regrading. Reserve bounded request cost before dispatch; retain uncertain reservations after ambiguous timeouts.
- Paid profiles require known pricing and bounded request semantics. Unknown costs are never recorded as zero.
- Require Inspect’s budget hook at startup and use its propagating `LimitExceededError`; ordinary hook errors are otherwise warnings. Campaign budget stops must be unscored administrative outcomes. [Inspect hook behavior](https://inspect.aisi.org.uk/extensions-hooks.html)

## Ten-day delivery sequence

| Days | Deliverable |
|---|---|
| 1–2 | Portable test baseline, dependency lock, installed CLI, task contracts, immutable attempts, SQLite lifecycle and budget ledger |
| 3–4 | Inspect T1 integration, exact citation checks, local and Decisions judges, MMLU-Pro/GSM8K registration |
| 5–6 | Three browser screens, preflight, launch/cancel/resume, real result display, Inspect viewer integration |
| 7–8 | T2 v2 contract and container verifier, prepared offline assets, export/import including attached Agents evidence |
| 9–10 | Failure/recovery and disconnected tests, browser acceptance, CI, packaging, documentation and independent review |

Update the existing backlog with these implementation stories and their acceptance evidence. Replace the Jev-specific blocker with provider-independent judge qualification.

Defer live Agents execution, automated T2 orchestration, T3 installation, charting, browser-based benchmark editing, automatic calibration, and broad legacy conversion. The schedule has little contingency; those items must not displace release verification.

## Acceptance and explicit limits

The release passes only when:

1. A clean installation outside the repository can launch the app and execute registered packs.
2. Browser launch, cancellation, restart, and explicit resume preserve completed work and budget history.
3. Regrading cannot increase rollout count; incompatible cohorts and stale artifacts cannot contaminate results.
4. Failed deterministic gates prevent paid judging; incorrect T2 patches fail regardless of subjective scores.
5. Known-good and deliberately defective patches validate the T2 contract, including arithmetic, persistence, rejection, and unchanged unrelated data.
6. Decisions mapping, refusals, fractional scores, missing confidence, and usage accounting pass mocked contract tests.
7. T1 and both academic smoke packs run with external networking unavailable after preparation; missing assets fail before model calls.
8. Budget rejection, ledger failure, timeout, and retry scenarios dispatch no unauthorized extra calls.
9. UI totals derive from saved evidence; exported bundles reopen offline without changing their provenance.
10. CI runs portable evaluator tests, provider-contract tests, and an actual browser launch-to-result flow.

Use three independent T1 repeats and one academic repeat by default. Model IDs remain configurable. Local API charges and unmeasured compute costs are reported separately.

Live API and local-model validation require configured credentials and a provisioned model. Docker verification was unavailable in this audit because socket access was denied. These integrations remain **unverified until exercised**; mocks establish software behavior, not benchmark validity.