# Relay probe — 2026-12-06

One request per judge model through the third-party relay at `api.mengluo.win`, in the form the structured judge sends on the Responses endpoint: `instructions`, one user input, `text.format` with a strict JSON schema, `reasoning.effort: low`, `max_output_tokens` 1,024, `store: false`, no temperature or seed. The prompt is a one-line public question. Spend is the change in the relay key's `total_used` before and after each request (`/api/usage/token/`; 500,000 quota units per USD, from `/api/status`). Script: `.scratch/probes/relay_judge_probe.py` (not committed). Records: `relay-judge-probe.jsonl`.

The relay's model list names `sub2api` as the owner of every model, and its public settings enable no privacy policy or user agreement. Owner decisions, 2026-12-06: only public material goes through the relay; relay results form a separate provider and cohort; each request's cost limit uses OpenAI's list prices, and actual spend is read from the relay balance.

| Model | Served model | Status | Answer | Input / output (reasoning) tokens | Relay charge | OpenAI Standard list price | Ratio |
|---|---|---|---|---|---|---|---|
| `gpt-6-luna` | `gpt-6-luna` | completed | `{"answer":3}` | 112 / 14 (0) | $0.000038 | $0.0000182 | 2.09 |
| `gpt-6-astra` | `gpt-6-astra` | completed | `{"answer":3}` | 112 / 34 (18) | $0.002188 | $0.002820 | 0.78 |
| `gpt-6-sol` | `gpt-6-sol` | completed | `{"answer":3}` | 112 / 14 (0) | $0.000272 | $0.000364 | 0.75 |

List prices from https://developers.openai.com/api/docs/pricing, Standard tier, short context, read 2026-12-06: `gpt-6-luna` $0.10 input / $0.50 output per million tokens, `gpt-6-astra` $10.00 / $50.00, `gpt-6-sol` $2.00 / $10.00.

Findings:

- Every model accepted the adapter's request form and returned schema-valid JSON; the response's `model` field equals the requested model. That field is the relay's claim.
- The usage object carries OpenAI's fields (`input_tokens_details.cache_write_tokens`, `cache_write_tokens_details`, `attribution`), so the platform's pricing reads it unchanged.
- The relay charges `gpt-6-luna` about twice its OpenAI list price, and `gpt-6-astra` and `gpt-6-sol` about three quarters of it. OpenAI's list prices therefore bound relay spend for Astra and Sol, and do not bound it for Luna.

Total relay spend: $0.002498, recorded as external spend in the iteration ledger.
