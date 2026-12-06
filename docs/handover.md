# Handover

The current state of the work, for the next session to read first. Each session updates this page as its last step ([usage strategy](claude-usage-strategy.md), rule 2).

## State on 2026-12-06

- **Branch** `live-evaluation` of this repository; private packs, their results and the iteration ledger snapshot on branch `benchmark-packs` of the private repository `PaperStrange/MentalCity`.
- **Milestone M0 done** ([roadmap](roadmap.md)): truncation, citations, judge layout, iteration ledger, mock-free tests on a local model, archive of the v1 evaluator. CI green at `9129382`.
- **Milestone M1, slice 1 done** (2026-12-05): the structured judge adapter on the Responses endpoint, tested against `llama-server` on the local test model (plan L-2, "Judge pool", "Responses adapter"). CI green at `f88325d` ([release validation](release-validation.md)).
- **Milestone M1, slice 2 done** (2026-12-06): the daily token guard for complimentary tokens in the iteration ledger, used by candidate and judge requests, tested on real SQLite files and on both local servers (plan "Budget", "Daily token guard"; README, iteration ledger). CI green at `2a13c8c`.
- **Relay** (D23, 2026-12-06): a key for the OpenAI-compatible relay `api.mengluo.win` is stored as a proxy-injected credential for that host; set the profile's key variable (for example `MENGLUO_API_KEY`) to `proxy-injected`. Public material only; relay profiles are a separate provider named `<model>-mengluo`; cost bounds at OpenAI list prices for Astra and Sol and 2.5× for Luna; spend reconciled against `/api/usage/token/` after each campaign. The relay probe confirmed that `gpt-6-luna`, `gpt-6-astra` and `gpt-6-sol` accept the Responses judge request ([relay probe](../results/live-probes-2026-12-06/README.md)).
- **Customization track:** Y1 done; v3 packs registered for judged runs (Y2), with every rubric's `subject` and the change-review decisions (C3 required, one valid extra finding).
- **Decisions** D1, D3, D9, D10 (5 repeats), D15, D17 (judge pool: `gpt-6-luna-decisions`, `gpt-6-astra-structured`, `gpt-6-sol-structured`), D18 (same model line counts as self-grading), D19 (credit and complimentary tokens), D20 (change-review answer key), D23 (relay) are recorded in the [plan](plans/live-evaluation-campaign.md) table.
- **Spend:** $0.148182 recorded in the iteration ledger (`.bench-data/iteration-ledger.sqlite`, set `LLM_BENCH_SPEND_LEDGER` to it; a copy lives on the private branch under `ledger/`, updated at `4f164de`). The OpenAI account's credit is exhausted: on 2026-12-05 requests with the old key and with the owner's new key both returned `credit_balance_exhausted`. Live calls on OpenAI's own API are paused until the owner adds credit (owner, 2026-12-05); public live work can run through the relay.
- **Data sharing** is on for the OpenAI project of the key stored for `api.openai.com` in this environment; the owner replaced that key on 2026-12-05 with a new key of the same project. That key serves public material only (T1, its controls, Campaign 1, `t1-large-v1`); no private pack runs with it (D19).

## Waiting on the owner

- Push the archive tags `archive/v1-evaluator` and `archive/angular-dashboard` at commit `587b83e` (this session may not create tags on GitHub).
- Add about $5 of credit to the benchmark's OpenAI organization; the complimentary tokens need a positive balance (D19).
- Report the organization's data-sharing level, Build or Launch and Grow (D22).
- Later: judges for the private packs when Y2 starts (D21); before any private run, a project with sharing off, its key, and a second environment holding that key (D19).

## Next slice

M1, in its own session (Sonnet): the qualification procedure and records (L-2), then the held-out controls written in a fresh session that has not seen probe scores.

Live steps on OpenAI's own API wait for the account credit; relay profiles can run public live steps now, and the Decisions endpoint has not been tried through the relay. Profiles of the sharing project declare `complimentary_quota` (one name for the shared quota) and `complimentary_daily_tokens` (250,000 until the owner reports the level, D22); `gpt-6-luna-decisions` stays at list price. Each structured judge's first live grade confirms the request parameters its model accepts and records the provider's answer; the `gpt-6-astra-structured` and `gpt-6-sol-structured` profiles are registered then, with prices read from OpenAI's pricing page on that day. The `incomplete` status and refusal branches of the Responses adapter have no local test, because `llama-server` reports `completed` for a reply stopped at the output limit; the first live grades exercise them.

## Working notes

- The environment's setup script runs `uv sync --locked --python 3.12 --group dev`, `scripts/fetch_test_model.py` and `scripts/build_llama_server.py` (replaced 2026-12-05, the build step saved by the owner; the earlier script changed into the removed `dashboard/` folder). The build adds about 2.5 minutes to a fresh container's start.
- Tests: `uv run python scripts/fetch_test_model.py` and `uv run python scripts/build_llama_server.py`, then `TMPDIR=$PWD/.scratch/tmp uv run pytest tests -q -p no:cacheprovider --basetemp=.scratch/pytest`; Chromium at `/opt/pw-browsers/chromium-1243/chrome-linux64/chrome` via `LLM_BENCH_CHROMIUM`.
- `.bench-data/` (gitignored) holds profiles, registered packs, private pack sources and run records; private material never enters this repository.
- Rules for code and text: the owner's AGENTS.md, attached by the owner at the start of a session; it is not in this repository, so a new session asks for it when it is missing.
