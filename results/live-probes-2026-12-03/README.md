# Live probes — 2026-12-03

Two real T1 runs on `gpt-6-luna` made while implementing the L-1 gate and generation-limit repairs of the [live evaluation plan](../../docs/plans/live-evaluation-campaign.md). Both are **[REAL]** execution evidence: T1 revision 3, one repeat, run with the CLI defaults the revision introduces (`max_tokens` 16,384, timeout 1,800 s), profile `gpt-6-luna-192k` (Standard prices read 2026-12-02; cached input $0.01, 30-minute cache write $0.125 per 1M tokens; `max_input_tokens` 196,608).

| File | Run | Outcome | Spend |
|---|---|---|---|
| `t1-gpt-6-luna-prefixed-citations.bundle.json` | `a1068ecf…` | `stop_reason: stop`, 7,120 output tokens, 21,397-byte review. Every citation is written as `fixture/legacy-billing/<file>:<line>`, the directory the T1 prompt names; the gate at that point of development accepted manifest paths only, so the stored gate result is a failure on `citations_valid`. | $0.003976 |
| `t1-gpt-6-luna-16k-run.bundle.json` | `c14cfd35…` | Final revision 3 gate (with `citation_prefixes: ["fixture/legacy-billing/"]`): `stop_reason: stop`, 6,252 output tokens, 18,892-byte review, gate passed, citation coverage 21/22, no invalid citations. | $0.003160 |

`tests/test_platform_gate_limits.py` reads both bundles: the first shows that the revision 3 gate accepts the prompt-root citations and still rejects an invented directory; the second backs the completed path of `attempt_status`. The truncated path uses the 2026-12-02 bundle in [`../live-probes-2026-12-02/`](../live-probes-2026-12-02/README.md).
