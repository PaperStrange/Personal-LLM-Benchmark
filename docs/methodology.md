# Benchmark methodology, version 2

The active application uses Inspect AI for generation, upstream academic tasks and logs. Its saved records separate observed execution, deterministic gates, subjective grading and infrastructure outcomes. The implementation plan is [here](plans/inspect-benchmark-platform.md); the former methodology is preserved as a [historical document](archive/methodology-v1.md).

## Evidence and identities

A campaign owns a shared budget. Each selected case and repeat has a rollout identity. An execution or explicit retry has an attempt identity; each grading has its own identity and retains the original rollout. Regrading must never create another independent observation. Configuration and artifact digests are recorded before execution. Completed attempts are immutable, and recovery marks unfinished work interrupted rather than silently rerunning it.

A comparison cohort must agree on task/dataset revision, fixture digest, candidate configuration, harness revision, rubric, judge and evidence class. Simulations, imported claims, real execution and historical archives are distinct evidence. Export/import preserves those distinctions; an import does not certify provenance or make historical scores comparable with current scores.

Reports show coverage and failures alongside scores. Candidate failures count against task success. Infrastructure failures, unavailable judges and administrative budget stops remain visible and unscored. Repeated checks inside one fixture are correlated checks, not independent tasks. Three T1 repeats and small academic smoke subsets do not establish reliability, superiority or an overall ranking. Native MMLU-Pro and GSM8K accuracy remains separate from workflow gates and rubric composites.

## Task contracts

**T1:** candidate context contains only manifest-listed source files. Required sections and exact file/line citations are deterministic gates. `config.py:50` cannot match `config.py:5`. Anchor hits are citation coverage, not proof that the candidate understood the defect. The complete output is retained; oversized evidence fails explicitly. A deterministic gate failure prevents paid judging. Without a qualified judge, subjective scores are unavailable.

**T2 v2:** only imported work is supported in this release. The [v2 contract](../tasks/T2-v2.md) defines arithmetic, persistence and rejection behavior. A trusted executable verifier determines functionality. Process narratives cannot compensate for failing tests and retain their submitted provenance. Patches are applied and executed inside a restricted non-root container. A missing or inaccessible Docker verifier is an infrastructure failure, never a passing verification. The v1 fixture, scores and role traces remain historical.

**Academic tasks:** pinned upstream `inspect_evals` factories and scorers define MMLU-Pro and GSM8K semantics. Prepared smoke selections contain 28 MMLU-Pro cases (two per subject) and 20 GSM8K cases. Full splits are an explicit selection. Preserve IDs, task parameters, dependency versions and cache state when reproducing results.

**T3 and Agents:** T3 material is an experimental archive. Exported Agents evidence can be retained and inspected; live Agents execution, remote cancellation/recovery and tool-calling comparisons are deferred.

## Judges

Candidate and judge profiles are independent. Local structured judges and the optional OpenAI Decisions adapter run only after deterministic gates pass. Boolean rubric items map to Decisions predicates, ordered levels to scores and categories to choices. Preserve fractional values, distributions, raw responses and usage. Predicate probability is not judge confidence; Decisions rationales are absent. Required refusals, missing answers or invalid values make the composite unavailable. Grounded, defective and injected controls are judge smoke checks; calibration remains provisional until validated against independent real judgments.

## Budget and offline preparation

The default campaign cap is $25 shared by candidate and judge calls, explicit retries, resume and regrading. Dispatch requires a bounded reservation; paid profiles require known pricing and bounded request semantics. Unknown cost is never zero. Ambiguous timeouts retain their reservation. The application cap depends on accurate configured prices and supported provider accounting; it is not a guarantee about a provider's invoice. Local API charges and unmeasured compute costs are reported separately.

Preparation is an explicit online operation for dependencies, dataset caches and verifier images. Local weights must be provisioned separately. Offline preflight requires prepared assets and a reachable local endpoint; cloud fallback and dataset downloads are disabled. Upstream dataset cache layout must be retained because task factories load datasets before selection. Browsing and exporting saved evidence require no model endpoint.

## Limits and historical evidence

The synthetic fixture is public. No training-data exclusion or contamination resistance is guaranteed. Identifier rotation is a precaution with unmeasured effectiveness. Historical `results/`, the old drivers and Angular dashboard are preserved for inspection; their simulated records, manually entered accounting and old scoring rules are not automatically upgraded into current measurements.

Mocked provider contracts and browser smoke tests establish software behavior, not benchmark validity. Live API, local-model, disconnected academic and Docker verification must each be reported as verified only after being exercised in the target environment. See [release validation](release-validation.md) for this implementation's checks and remaining integration limits.
