# Examples

`t1-sample-candidate.md` is a sample T1 review. The active T1 gate is `t1_gate` in `src/llm_workflow_eval/platform/packs.py`; it checks sections, citations and evidence size against the pack manifest.

The T0 gate script that these examples first used belongs to the v1 evaluator, archived at tag `archive/v1-evaluator` (commit `587b83e`):

```bash
git show 587b83e:src/llm_workflow_eval/judge/t0_checks.py > t0_checks.py
```

## Run the test suite

```bash
uv run python scripts/fetch_test_model.py
uv run pytest tests -q
```
