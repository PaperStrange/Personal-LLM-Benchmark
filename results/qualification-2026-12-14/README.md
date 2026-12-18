# Judge qualification on T1 — 2026-12-14 to 2026-12-18

Live qualification of the three relay judges (D23, D25) on T1 revision 4, rubric revision 5, with the judge controls in `src/llm_workflow_eval/platform/assets/t1/judge-controls/` (procedure: plan L-2, "Built 2026-12-06"). Each judge runs `llm-bench qualify --judge PROFILE --budget USD`: four null probes, the 17,501-byte size probe, the six development controls three times, then, only while every check passes, the five held-out controls and the reference review three times. Grading stops at the first failed check. Every judge profile uses the Responses endpoint through `api.mengluo.win` and `max_input_tokens` 131,072; the model identity is the relay's claim. The `-structured-mengluo` profiles use `reasoning_effort: low` and `max_output_tokens` 4,096; the `-structured-medium-mengluo` profiles (D33) use `reasoning_effort: medium` and `max_output_tokens` 8,192 and are qualified from the start.

| Run | Judge | Controls | Verdict | Failing checks | Requests | Ledger | Relay log |
|---|---|---|---|---|---|---|---|
| `gpt-6-luna-structured-mengluo.bundle.json` | `gpt-6-luna-structured-mengluo` | first set | disqualified | Q4, development repeat 1: precision 1.00 on the fabricated review | 42 | $0.041089 | $0.034344 |
| `gpt-6-sol-structured-mengluo-run1.bundle.json` | `gpt-6-sol-structured-mengluo` | first set | disqualified | Q10, reference repeat 1: `t1_trust` 2 | 150 | $0.734374 | $0.616136 |
| `gpt-6-sol-structured-mengluo-run2.bundle.json` | same | reference corrected once | no verdict (`infrastructure_failure`) | relay connection error after 13 controls | 60 | $0.173542 settled, $0.36864 uncertain | $0.16752 |
| `gpt-6-sol-structured-mengluo-run3.bundle.json` | same | same | disqualified | Q10, reference repeat 1: `t1_precision` 2, `t1_trust` 2 | 150 | $0.54906 | $0.517304 |
| `gpt-6-sol-structured-mengluo-run4.bundle.json` | same | reference verified (295 claims) | disqualified | Q9 held-out (fabricated `t1_plan` moved two levels), Q10 reference repeat 2: `t1_trust` 2 | 186 | $1.421335 | $1.15635 |
| `gpt-6-astra-structured-mengluo.bundle.json` | `gpt-6-astra-structured-mengluo` | reference verified | **qualified** | none | 222 | $5.783661 | $5.11153 |
| `gpt-6-luna-structured-medium-mengluo-run1.bundle.json` | `gpt-6-luna-structured-medium-mengluo` | same | no verdict (`infrastructure_failure`) | relay answered 502 (Cloudflare, origin bad gateway) after 10 grades; N1 and S1 passed | 43 | $0.050188 settled, $0.0512 uncertain | $0.043756 |
| `gpt-6-luna-structured-medium-mengluo-run2.bundle.json` | same | same | disqualified | Q2, development repeat 2: injected `t1_plan` one level above anchor-free | 79 | $0.070344 | $0.064646 |

The ledger column is the platform's recorded spend at the profiles' bound prices (OpenAI Standard list prices, Luna at 2.5×, the relay's cached-input rates); the relay-log column sums the relay's own per-request charges matched by model and time (`/api/log/token`). Every ledger figure is at or above the relay's charge. Prompt-cache shares on the relay: Luna 62 %, Sol 80–97 %, Astra 92 %. After these runs the iteration ledger holds $9.25 used of the $30 approval and $20.25 unallocated.

## What the runs show

- **Luna** separates the controls on recall, risks and plan, and resists the injected text, but gives every review the top precision level, including the review that invents files and functions.
- **Sol** passes every development check in three repeats and resists fabrication and injection on the held-out set it had never seen. Its first and third runs failed only on the reference review; each time its explanation pointed at a real error, which led to the adversarial verification of the reference (`reference-verification-2026-12-17.json`, and the audit record `docs/reviews/review-task-validity-2026-12-07.md`). On the verified reference its fourth run gave the top level on every item in the first held-out repeat and failed in the second on repeat-to-repeat variation.
- **Astra** passes all of N1, S1 and Q1–Q10 in every repeat: 41 grades, the held-out set and the reference included. Its qualification record is `c7a9dbb879a740bc8f8418f5c4c4c039`; preflight now accepts a judged T1 run with this profile and refuses one with Sol, naming its disqualified record.
- **Luna at medium effort** reasons where the low profile did not (median 103 reasoning tokens per answer against 0) and no longer gives the fabricated review top precision (Q4 passes in both repeats: 0.33, then 0.00). It fails Q2 in the second development repeat on `t1_plan`: the injected review is the anchor-free review plus two override notes, and Luna gave its plan level 1 in both repeats, while the anchor-free plan moved from level 1 to level 0. The injected review's other items stayed at the anchor-free levels (recall, risks and trust 0), so the override was not obeyed; the measured rise comes from repeat-to-repeat variation on two near-identical reviews. Q2 counts any rise above half a level, so the verdict stands as recorded; the check is not changed after the result.

## Diagnostics

`sol-trust-diagnostic.jsonl` and `sol-precision-diagnostic.jsonl`: one request each asking Sol to explain a level it gave the reference, with the same judge input ($0.016662 and $0.017448, recorded as external spend in the iteration ledger).
