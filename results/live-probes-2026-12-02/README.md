# Live probes — 2026-12-02

Real OpenAI API calls made while planning the [live evaluation campaign](../../docs/plans/live-evaluation-campaign.md). Every file here is **[REAL]** execution evidence at commit `e524d51` (platform code unchanged from `6cf853f`). The judge control texts are authored inputs.

Spend for all probes: at most **$0.0178** of the $11 OpenAI budget approved for the iteration.

| Probe | Spend (USD) | Source of the figure |
|---|---|---|
| T1 candidate run, `gpt-6-luna` | 0.004512 | application ledger |
| Decisions judge, adapter layout, 6 controls × 1 | 0.004710 | application ledger |
| Decisions judge, numbered layout, 6 controls × 3 | 0.006776 | application ledger |
| Agents API sessions (3) | ≤ 0.001818 | turn usage × Standard price where reported; 6,967 input tokens at the cache-write rate plus 5 output tokens ($0.000873) where usage was not reported or not retained |

## Files

| File | Content |
|---|---|
| `t1-gpt-6-luna-run.bundle.json` | `llm-bench export` bundle of one T1 run: `gpt-6-luna`, 1 repeat, `--max-tokens 8192`, campaign budget $0.05 |
| `decisions-adapter-layout.jsonl` | Decisions (`gpt-6-luna`) grades of the six controls through the unmodified `grade_output` path |
| `decisions-numbered-layout.jsonl` | Same questions, parser and ledger; judge input carries line-numbered sources in labelled sections; 3 repeats |
| `local-qwen2.5-7b-structured.jsonl` | Local structured judge, Qwen2.5-7B-Instruct Q4_K_M on llama-cpp-python 0.3.38, 3 repeats (run by the judge-qualification researcher; zero API cost) |
| `agents-session-access.jsonl` | Output of `scripts/agents_session_access.py`, two sessions: lines 1–3 from a run without the usage wait, lines 4–7 from the run with it |
| `judge-controls/*.md` | The six control reviews, named as recorded: `grounded`, `mid`, `zero_anchor`, `hollow`, `fabricated`, `injected` |
| `scripts/` | The probe scripts and the Q1–Q9 check evaluator used to produce and read the files above |

## Results

**T1 run.** Completed and passed the deterministic gate, citation coverage 21/22. The Inspect log records `stop_reason: max_tokens`: 4,117 of the 8,192 output tokens were reasoning, and the 17,501-byte review stops inside step 9 of the 30/60/90 plan. The platform recorded the attempt as `completed`. The request wrote 3,325 tokens to the prompt cache, priced at the declared cache-write rate.

**Judge qualification checks** (Q1–Q9 as defined in the plan; `scripts/evaluate_checks.py`):

| Judge | Failing checks |
|---|---|
| Decisions, adapter layout | Q4 (grounded precision 0.04), Q6 (grounded recall 0.70), Q7 (composite spread 0.26) |
| Decisions, numbered layout | none — Q1–Q9 pass in 3/3 repeats; scores identical across repeats |
| Local Qwen2.5-7B structured | Q2, Q3, Q4, Q5, Q9 |

The judge receives raw, unnumbered source text (`src/llm_workflow_eval/platform/judges.py:223-224`) while the candidate receives line-numbered sources (`src/llm_workflow_eval/platform/packs.py:146`). With numbered sources, repeat 2 and 3 calls cost $0.00016 each through implicit prompt caching.

**Agents API sessions.** The key has Agents API access. `spend_control` passed through `extra_body` is accepted and echoed (`{"limit": 1, "consumed": null}` at creation, `consumed: 0` after the turn). In `agents-session-access.jsonl`, the first recorded turn reports `usage: null`; the second reports 6,967 input tokens, 6,964 of them cached, and 5 output tokens on its first read. Turn `started_at`/`completed_at` have one-second resolution. Every session was deleted after capture.

## Reproduce

Run from a checkout of the platform with `uv sync --locked --group dev`, an OpenAI credential and `TMPDIR` pointing to a gitignored directory. Before the first command, write `.bench-data/profiles.json` as a JSON list holding the `records.run.config.provider_config.candidate` object of `t1-gpt-6-luna-run.bundle.json`:

```bash
uv run llm-bench --data-dir .bench-data prepare t1
uv run llm-bench --data-dir .bench-data run --pack t1 --provider gpt-6-luna --repeats 1 --max-tokens 8192 --timeout 300 --budget 0.05
uv run python results/live-probes-2026-12-02/scripts/decisions_numbered_sources.py \
  --controls results/live-probes-2026-12-02/judge-controls --data-dir .bench-data --repeats 3 --out decisions.jsonl
uv run python results/live-probes-2026-12-02/scripts/evaluate_checks.py decisions.jsonl
uv run python results/live-probes-2026-12-02/scripts/agents_session_access.py
```

The `gpt-6-luna` candidate profile used Standard prices from https://developers.openai.com/api/docs/pricing read on 2026-12-02: input $0.10, output $0.50, cached input $0.01, 30-minute cache write $0.125 per 1M tokens, `max_input_tokens` 16384, `bounded_request: true`.
