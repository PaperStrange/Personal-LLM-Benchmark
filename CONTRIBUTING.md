# Contributing

## Ground rules

1. **Every claim carries an evidence label.** `[REAL]` = genuinely executed,
   `[SIM]` = fabricated input through real plumbing, `[OPEN]` = unvalidated
   gap. Never present a mock as a real result.
2. **Zero-spend first.** Validate methodology on synthetic fixtures before
   any live or costly run.
3. **Suite stays green.** `uv run pytest tests -q` (after
   `uv run python scripts/fetch_test_model.py`) must pass before any commit.
   Add a regression test for every bug you fix. Tests use no mock, fake or
   monkeypatch: recorded provider data for pure functions, the local test
   model for lifecycle paths.
4. **Plural independent review.** No methodology change lands without
   adversarial + executability review.

## Adding a task

1. Write a pack manifest, prompt, rubric and source files as described in
   [custom packs](docs/custom-packs.md); the manifest's sections, anchors and
   citation settings define the deterministic gate.
2. Register it with `llm-bench prepare --manifest`.
3. Add regression tests under `tests/`.
4. Document the methodology in `docs/`.

## Layout

- `src/llm_workflow_eval/platform/` — the application (service, engine, gates, judges, ledgers, browser)
- The v1 evaluator (`src/llm_workflow_eval/judge/`, `src/llm_workflow_eval/drivers/`) and the Angular
  dashboard are archived at tags `archive/v1-evaluator` and `archive/angular-dashboard` (commit `587b83e`)
- `tasks/`, `rubrics/`, `fixture/` — the benchmark definition
- `docs/` — methodology and runbooks
- `tests/` — the pack's own regression suite ("eval the evals")
- `results/` — curated qualification evidence (not run noise)
- `examples/` — runnable examples
