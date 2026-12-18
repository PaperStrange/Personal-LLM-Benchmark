# Handover

The current state of the work, for the next session to read first. Each session updates this page as its last step ([usage strategy](claude-usage-strategy.md), rule 2).

## State on 2026-12-18

- **Branch** `live-evaluation` of this repository; private packs, their results and the iteration ledger snapshot on branch `benchmark-packs` of the private repository `PaperStrange/MentalCity`.
- **Milestone M0 done** ([roadmap](roadmap.md)): truncation, citations, judge layout, iteration ledger, mock-free tests on a local model, archive of the v1 evaluator. CI green at `9129382`.
- **Milestone M1, slice 1 done** (2026-12-05): the structured judge adapter on the Responses endpoint, tested against `llama-server` on the local test model (plan L-2, "Judge pool", "Responses adapter"). CI green at `f88325d` ([release validation](release-validation.md)).
- **Milestone M1, slice 2 done** (2026-12-06): the daily token guard for complimentary tokens in the iteration ledger, used by candidate and judge requests, tested on real SQLite files and on both local servers (plan "Budget", "Daily token guard"; README, iteration ledger). CI green at `2a13c8c`.
- **Relay** (D23, 2026-12-06): a key for the OpenAI-compatible relay `api.mengluo.win` is stored as a proxy-injected credential for that host; set the profile's key variable (for example `MENGLUO_API_KEY`) to `proxy-injected`. Public material only; relay profiles are a separate provider named `<model>-mengluo`; cost bounds at OpenAI list prices for Astra and Sol and 2.5× for Luna; spend reconciled against `/api/usage/token/` after each campaign. The relay probe confirmed that `gpt-6-luna`, `gpt-6-astra` and `gpt-6-sol` accept the Responses judge request ([relay probe](../results/live-probes-2026-12-06/README.md)).
- **Customization track:** Y1 done; v3 packs registered for judged runs (Y2), with every rubric's `subject` and the change-review decisions (C3 required, one valid extra finding).
- **Decisions** D1, D3, D9, D10 (5 repeats), D15, D17 (judge pool: `gpt-6-luna-decisions`, `gpt-6-astra-structured`, `gpt-6-sol-structured`), D18 (same model line counts as self-grading), D19 (credit and complimentary tokens), D20 (change-review answer key), D23 (relay) are recorded in the [plan](plans/live-evaluation-campaign.md) table.
- **Spend:** $9.95 recorded in the iteration ledger of the $30 approval (D24), $19.55 available (`.bench-data/iteration-ledger.sqlite`, set `LLM_BENCH_SPEND_LEDGER` to it; a copy lives on the private branch under `ledger/`, updated at `feeb320`). The OpenAI account's credit is exhausted: on 2026-12-05 requests with the old key and with the owner's new key both returned `credit_balance_exhausted`. Live calls on OpenAI's own API are paused until the owner adds credit (owner, 2026-12-05); public live work can run through the relay.
- **Data sharing** is on for the OpenAI project of the key stored for `api.openai.com` in this environment; the owner replaced that key on 2026-12-05 with a new key of the same project. That key serves public material only (T1, its controls, Campaign 1, `t1-large-v1`); no private pack runs with it (D19).

## Waiting on the owner

- Push the archive tags `archive/v1-evaluator` and `archive/angular-dashboard` at commit `587b83e` (this session may not create tags on GitHub).
- Add about $5 of credit to the benchmark's OpenAI organization; the complimentary tokens need a positive balance (D19).
- Report the organization's data-sharing level, Build or Launch and Grow (D22).
- Later: judges for the private packs when Y2 starts (D21); before any private run, a project with sharing off, its key, and a second environment holding that key (D19).

## Next slice

M1 is in progress (owner's choice, 2026-12-06; D24–D32). Done: the cap raised to $30 in the iteration ledger; `platform/qualification.py`, records, preflight and `llm-bench qualify`, stopping at the first failed check; the T1 task-validity audit (`docs/reviews/review-task-validity-2026-12-07.md`) and T1 revision 4 with rubric revision 5 (D27–D32); the complete T1 controls folder with its manifest (development set, held-out set, reference review with expected levels, null probes, size probe); three relay judge profiles in `.bench-data/profiles.json` (`gpt-6-{luna,astra,sol}-structured-mengluo`, cached rates from the relay's pricing formula). Remaining:

Qualification so far (`results/qualification-2026-12-14/`; relay judges, D23 and D25):

- `gpt-6-luna-structured-mengluo`: **disqualified** (Q4: precision 1.00 on the fabricated review, first development repeat). Final for this profile.
- `gpt-6-sol-structured-mengluo`: run 1 passed the development set (3 repeats) and the first held-out repeat, then failed Q10 (reference `t1_trust` 2); its diagnostic named a false sentence in the reference, corrected. Run 2 ended on a relay connection error (no verdict). Run 3 passed the same checks and failed Q10 again (reference `t1_precision` 2 and `t1_trust` 2); its diagnostic named an overstated claim about emailing invoices.
- 2026-12-17: every factual claim in the reference was verified adversarially against the fixture (295 claims, 28 confirmed corrections, then three fix-and-check rounds until none remained; audit record, "Adversarial verification of the reference"). The manifest is rebuilt. Sol's fourth run, on the settled controls, rated the reference at the top level on every item in the first held-out repeat, then failed Q9 (held-out fabricated `t1_plan` moved two levels) and Q10 (reference `t1_trust` 2) in the second: **disqualified** on repeat-to-repeat variation. `gpt-6-astra-structured-mengluo` **qualified** on 2026-12-17 (record `c7a9dbb879a740bc8f8418f5c4c4c039`, $5.78; `results/qualification-2026-12-14/README.md`). D33 (2026-12-18): revised profiles `gpt-6-luna-structured-medium-mengluo` and `gpt-6-sol-structured-medium-mengluo` (`reasoning_effort: medium`, `max_output_tokens` 8,192, registered by `.scratch/probes/register_relay_judges.py medium 8192 gpt-6-luna gpt-6-sol`) were qualified from the start on 2026-12-18. Luna's first run ended on a relay 502 (no verdict); its second run is **disqualified** (Q2, development repeat 2: injected `t1_plan` one level above the anchor-free review, whose plan level moved between repeats). Sol is **disqualified** (Q3 and Q9: the hollow review's empty risk register at level 0, then level 2). The iteration ledger holds $9.95 used and $19.55 available; the private copy is at `benchmark-packs` `feeb320`.

Remaining, in order:

1. The M1 closing decision is with the owner: the pool holds one qualified judge (Astra), which ranks only the `gpt-6-luna` and `gpt-6.1-sol` pair of Campaign 1 (D18).
2. M1 closes once that decision is recorded in the plan and the roadmap, with CI green.

Probes for reading a run: `.scratch/probes/control_scores.py DATA_DIR RUN_ID` (every control's item levels), `.scratch/probes/reasoning_tokens.py DATA_DIR` (reasoning tokens per qualification run), `.scratch/probes/sum_relay_log.py LOG_JSONL` (totals of a relay log).

Live steps on OpenAI's own API wait for the account credit; relay profiles can run public live steps now. The relay answers `/v1/decisions` with 404 (D25), and it lists no Claude model for this key (2026-12-07). Profiles of the sharing project declare `complimentary_quota` (one name for the shared quota) and `complimentary_daily_tokens` (250,000 until the owner reports the level, D22); `gpt-6-luna-decisions` stays at list price. Each structured judge's first live grade confirms the request parameters its model accepts and records the provider's answer; the `gpt-6-astra-structured` and `gpt-6-sol-structured` profiles are registered then, with prices read from OpenAI's pricing page on that day. The `incomplete` status and refusal branches of the Responses adapter have no local test, because `llama-server` reports `completed` for a reply stopped at the output limit; the first live grades exercise them.

## Working notes

- The environment's setup script runs `uv sync --locked --python 3.12 --group dev`, `scripts/fetch_test_model.py` and `scripts/build_llama_server.py` (replaced 2026-12-05, the build step saved by the owner; the earlier script changed into the removed `dashboard/` folder). The build adds about 2.5 minutes to a fresh container's start.
- Tests: `uv run python scripts/fetch_test_model.py` and `uv run python scripts/build_llama_server.py`, then `TMPDIR=$PWD/.scratch/tmp uv run pytest tests -q -p no:cacheprovider --basetemp=.scratch/pytest`; Chromium at `/opt/pw-browsers/chromium-1243/chrome-linux64/chrome` via `LLM_BENCH_CHROMIUM`.
- `.bench-data/` (gitignored) holds profiles, registered packs, private pack sources and run records; private material never enters this repository.
- Rules for code and text: the owner's AGENTS.md, attached by the owner at the start of a session; it is not in this repository, so a new session asks for it when it is missing.
