# Live probes — 2026-12-03

Two real T1 runs on `gpt-6-luna` made while implementing the L-1 gate and generation-limit repairs of the [live evaluation plan](../../docs/plans/live-evaluation-campaign.md). Both are **[REAL]** execution evidence: T1 revision 3, one repeat, run with the CLI defaults the revision introduces (`max_tokens` 16,384, timeout 1,800 s), profile `gpt-6-luna-192k` (Standard prices read 2026-12-02; cached input $0.01, 30-minute cache write $0.125 per 1M tokens; `max_input_tokens` 196,608).

| File | Run | Outcome | Spend |
|---|---|---|---|
| `t1-gpt-6-luna-prefixed-citations.bundle.json` | `a1068ecf…` | `stop_reason: stop`, 7,120 output tokens, 21,397-byte review. Every citation is written as `fixture/legacy-billing/<file>:<line>`, the directory the T1 prompt names; the gate at that point of development accepted manifest paths only, so the stored gate result is a failure on `citations_valid`. | $0.003976 |
| `t1-gpt-6-luna-16k-run.bundle.json` | `c14cfd35…` | Final revision 3 gate (with `citation_prefixes: ["fixture/legacy-billing/"]`): `stop_reason: stop`, 6,252 output tokens, 18,892-byte review, gate passed, citation coverage 21/22, no invalid citations. | $0.003160 |

`tests/test_platform_gate_limits.py` reads both bundles: the first shows that the revision 3 gate accepts the prompt-root citations and still rejects an invented directory; the second backs the completed path of `attempt_status`. The truncated path uses the 2026-12-02 bundle in [`../live-probes-2026-12-02/`](../live-probes-2026-12-02/README.md).

## Judge adapter revision 2

Real judge calls through the platform's `grade_output` after the L-1 judge repairs (judge adapter revision 2, T1 rubric revision 3), on the six control reviews in [`../live-probes-2026-12-02/judge-controls/`](../live-probes-2026-12-02/judge-controls). `scripts/judge_adapter_controls.py` produced each record with the profile beside it in `scripts/`.

| File | Judge | Calls | Outcome | Spend |
|---|---|---|---|---|
| `decisions-adapter-revision-2.jsonl` | Decisions, `gpt-6-luna` (`scripts/profile-gpt-6-luna-decisions.json`) | 6 controls × 3 repeats | Q1–Q9 pass in 3/3 repeats (`../live-probes-2026-12-02/scripts/evaluate_checks.py`); scores identical across repeats and equal to the 2026-12-02 numbered-layout probe | $0.006082 |
| `decisions-numbered-layout-grounded-rerun.jsonl` | Decisions, 2026-12-02 probe script `decisions_numbered_sources.py` | grounded control × 1 | grounded recall 0.88, as on 2026-12-02 | $0.000860 |
| `local-qwen2.5-7b-structured-per-item.jsonl` | Local structured judge: Qwen2.5-7B-Instruct Q4_K_M on llama-cpp-python 0.3.38 (`--n_ctx 16384 --logits_all False`), `json_object_schema` (`scripts/profile-qwen2.5-7b-structured.json`) | 6 controls × 1, six requests each | every call `completed` and parsed; Q1–Q7 fail (grounded and fabricated both reach composite 0.69, fabricated precision 1.00); the single-request layout of 2026-12-02 failed Q2–Q5 and Q9 | $0 (compute unmeasured; 43–222 s per control on 4 CPU threads) |

The grading instructions name what the candidate reviewed, taken from the rubric's `subject` (T1: "the BillingSvc codebase"). An earlier run of this adapter with instructions that named no subject ("a candidate review of the source files below") scored the grounded control's recall at 0.71 in all three repeats, failing Q6 (≥ 5/6), while Q1–Q5 and Q7–Q9 passed; it cost $0.006774, and its JSONL was not retained. The rerun of the 2026-12-02 probe script on the same day returned 0.88, so the wording, not a change in the model, moved the score. The grounded control's recall sits half a level above the Q6 threshold under the qualified wording; the held-out controls of L-2 test whether it holds on texts the wording was not chosen on.

With the subject in the instructions, the adapter's first request for the grounded control was billed at the cached-input rate, minutes after the probe-script rerun sent the same control: for T1 the adapter's input is the 2026-12-02 numbered layout. `tests/test_platform_judges.py` parses and prices every record in `decisions-adapter-revision-2.jsonl` and checks the stored scores and costs.
