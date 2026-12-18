# Roadmap

Two tracks run side by side. The **development track** builds the platform in milestones M0–M7, each made of deliverables from the [live evaluation plan](plans/live-evaluation-campaign.md) (L-1 to L-11) and closed by evidence. The **customization track** (Y1–Y5) is where the owner's own benchmark grows: it starts today with what the platform already supports, and each later step opens when the milestone it needs closes.

Decisions D1–D16 are defined in the plan's decisions table. Budget figures are the plan's campaign budgets inside the $11 OpenAI approval of 2026-12-02.

```mermaid
flowchart LR
  M0[M0 Trustworthy runs] --> M1[M1 Qualified judge]
  M0 --> M2[M2 Campaign machinery]
  M1 --> M3[M3 Campaign 1]
  M2 --> M3
  M1 --> M4[M4 Harness runs]
  M2 --> M4
  M3 --> M5[M5 Scale and calibration]
  M0 --> M6[M6 Multi-agent and expandability]
  M6 --> M7[M7 Custom execution packs]
  Y1[Y1 Your review pack] --> Y2[Y2 Judge for your pack]
  M1 --> Y2
  Y2 --> Y3[Y3 Your campaign]
  M2 --> Y3
  Y3 --> Y4[Y4 Your implementation tasks]
  M7 --> Y4
  M6 --> Y5[Y5 Your extension tasks]
```

## Development track

### M0 — Trustworthy runs

Every recorded result means what it says, and spend cannot exceed the approval.

| | |
|---|---|
| Deliverables | L-1 (truncation as candidate failure, citation parsing, judge input layout, structured judge settings, timeouts, iteration ledger); L-11 test rules and removal of mocks and fakes; L-10 archive of the v1 evaluator and dashboard |
| Exit evidence | Live 16,384-token `gpt-6-luna` T1 run stored as a bundle; iteration ledger tests; CI green with `grep` finding no mock or fake in `src` or `tests`; archive tags pushed |
| Budget | $0.02 |
| Decisions needed | D2 (prices, attestation); D3 and D9 decided |

### M1 — Qualified judge

A judge whose scores separate good reviews from broken ones on controls it has never been tuned on.

| | |
|---|---|
| Deliverables | T1 task-validity audit with `reference.md`; L-2 controls (development, held-out, null, size probe) and qualification procedure; preflight requires a qualified judge; the judge pool (D17): structured adapter on the Responses endpoint for `gpt-6-astra` and `gpt-6-sol`; the daily token guard for complimentary tokens (D19) |
| Exit evidence | `docs/reviews/review-task-validity-<date>.md`; `qualified` records on `t1` for `gpt-6-luna-structured-mengluo`, `gpt-6-astra-structured-mengluo` and `gpt-6-sol-structured-mengluo` (Q1–Q10 in 3/3 repeats, 37 grades each; D23, D25); `gpt-6-luna-decisions` follows when the owner's OpenAI account has credit |
| Budget | through the relay, up to about $21 at relay prices without prompt caching (Astra about $17, Sol $3.30, Luna $0.50) inside the $30 approval (D24); $1.22 at list price for the Decisions judge later |
| Progress | Structured adapter on the Responses endpoint built and tested on the local test model (2026-12-05); the sharing project and its key exist (2026-12-05); daily token guard built and tested on the local test model (2026-12-06); T1 task-validity audit and revision 4 (2026-12-07); `gpt-6-astra-structured-mengluo` **qualified** on T1, Luna and Sol disqualified (2026-12-17, `results/qualification-2026-12-14/`); Luna and Sol at medium reasoning effort disqualified (2026-12-18, D33): Campaign 1 has a ranking judge for one of its three pairs |
| Decisions needed | D22 (data-sharing level); the owner adds credit (D19) |

### M2 — Campaign machinery

Several runs share one ledger, and reports compute intervals, orders and accounting from stored evidence only.

| | |
|---|---|
| Deliverables | L-4 (campaign plans and rounds, campaign bundles and regrade, measures, report engine, charts, CLI report); L-10 legacy conversion and documentation repairs |
| Exit evidence | Estimator tests against hand-computed tables; report tests on converted historical runs; Chromium chart test under the unchanged CSP; the $0.05 refusal campaign |
| Budget | $0.05 |
| Decisions needed | none (D15 decided 2026-12-04) |

### M3 — Campaign 1

The first graded comparison: T1 raw-model baseline on `gpt-6-luna`, `gpt-6.1-sol`, `gpt-6-astra`, each pair ranked by the judge outside both candidates' model lines.

| | |
|---|---|
| Deliverables | L-5 in five Latin-square rounds at least two hours apart (5 repeats); transcript review; L-3 calibration tooling exercised on its outputs |
| Exit evidence | `results/campaign-1/` (campaign bundle, `report.json`, `report.md`, `transcript-review.md`, provider reconciliation); bit-for-bit regeneration from the bundle |
| Budget | complimentary tokens, about 1.2 million (2 days of quota at the Launch level, 5 at Build); $0.50 for reconciliation differences |
| Decisions needed | none (D1 and D10 decided 2026-12-04) |

### M4 — Harness runs

The same model with and without an agent harness, and direct versus programmatic tool calling.

| | |
|---|---|
| Deliverables | L-7 Agents runner, live tests, PTC comparison, `HarnessReport` for `gpt-6-luna` |
| Exit evidence | Live test evidence files and ledger rows; PTC and harness reports |
| Budget | $0.75 (best-effort Agents spend; $0.50 iteration margin) |
| Decisions needed | D7 (hosted containers, retention) for the T2-through-Agents sessions only |

### M5 — Scale and calibration

How scores move with input size, and whether the judge agrees with people.

| | |
|---|---|
| Deliverables | L-6 (`t1-large-v1` audit, qualification and scale campaign; labor and value tooling); L-3 calibration with human grades |
| Exit evidence | `results/campaign-1-scale/`; calibration report with per-item status and n |
| Budget | $2.10 (qualification $1.22, scale campaign $0.88); the further calibration campaign needs its own approval |
| Decisions needed | D5 (graders, further campaign), D6 (labor baselines), D11 (scale pack) |

### M6 — Multi-agent and expandability

Automated planner–implementer–reviewer runs verified in Docker, extension installs with residue checks, and Ruflo under enforced policy.

| | |
|---|---|
| Deliverables | L-8 (planting, damage items, `t2-run` with `claude-code` and `codex-cli` adapters, role evidence); L-9 (T3 pack, Ruflo profile); audits of `t2-run` and `t3` |
| Exit evidence | CI Docker controls; one live attempt per adapter with `.eval` log and `ProcessEvidence`; live `t3` attempt; Ruflo `gate-probe` log |
| Budget | $1.00 |
| Decisions needed | D8 (Docker host with key), D12 (T3 allowlist), D13 (damage weights), D14 (Ruflo pin), D16 (Claude Code on `gpt-6-luna`) |

### M7 — Custom execution packs

Implementation tasks on the owner's own code, verified by the owner's own tests. Today T2 v2 and the verifier are fixed to the BillingSvc fixture; this milestone opens them to registered packs and is planned in detail when M6 closes.

| | |
|---|---|
| Deliverables | A registered T2-style manifest (sources, task specification, trusted test command, allowed paths, reference patch); verifier image built per pack with its dependencies pinned and hashed; planted defects and damage items declared per pack; task-validity audit per pack |
| Exit evidence | Reference patch passes and a deliberately defective patch fails inside the restricted container for one registered pack |
| Budget | set when planned |
| Decisions needed | set when planned |

## Customization track: your own benchmark

Each step names what the owner provides and what the platform does with it.

### Y1 — Your review pack (available now)

A source-review task on code the owner chooses, registered with the existing `llm-bench prepare --manifest` (see [custom packs](custom-packs.md)).

| Owner provides | Platform does |
|---|---|
| A code snapshot: 1–100 text files, at most 2 MB together with prompt and rubric. Private code that has never been published gives the contamination resistance the public fixture cannot. | Snapshots the files, numbers their lines for candidates, and fixes the pack digest; a revised pack takes a new ID |
| The review prompt: what a reviewer must produce, with the section headings to check | Gates each answer on sections, citation validity and evidence size |
| An answer key: the known issues as `file:line` anchors in the manifest, and their descriptions in the rubric's `reference_evidence` text, which only the judge sees | Reports citation coverage against the anchors |
| A rubric: score items with ordered levels and yes/no items, and a `subject` naming what the candidate reviews | Validates the items at registration; requires `subject` and `reference_evidence` for judged runs (Y2) |

Several review kinds on the same code become several packs, one per kind; each pack is one task, so k packs give k independent samples for the statistics of the Measurement design.

Pack sources, answer keys and results on private code stay outside this public repository: in a gitignored data directory while they are built, and in a private repository afterwards.

Exit evidence: the registered packs, each confirmed answer-key item recorded as owner-confirmed, and three deterministic `gpt-6-luna` runs per pack (at most $0.0246 per run at a 131,072-token input bound; four packs fit in the unallocated $0.43).

### Y2 — A judge for your pack (after M1)

The owner writes the pack's development and held-out controls and a reference review that reaches the top level of every rubric item; two reviewers audit the pack. A pack whose rubric lacks `subject` is registered again under a new ID with it before qualification (the `-v3` packs carry it). The platform runs the qualification procedure on it. Private packs run without data sharing, so every call is billed from account credit; the judges for them are chosen when Y2 starts (D21: qualification on the private packs costs about $0.20 with `gpt-6-luna`, $5 with `gpt-6-sol`, over $20 with `gpt-6-astra`).

### Y3 — Your campaign (after M2)

The owner picks candidates and repeats; the platform plans the rounds, runs them, and writes the report with intervals and orders. Budget: from the candidates' worst-case bounds, approved per campaign.

Across several packs, the combined score uses weights the owner declares (equal unless set). With n packs as samples, standard errors follow S4 Eq. (1) on per-pack means and candidate comparisons use paired differences, S4 Eq. (7). A weight stability check redraws the weights 10,000 times from a flat Dirichlet distribution and reports, for each candidate order, the share of draws in which it holds; an order is called robust to weighting only when it holds in at least 95 % of draws.

### Y4 — Your implementation tasks (after M7)

T2-style tasks on the owner's code: a task specification, the owner's trusted tests and a reference patch.

### Y5 — Your extension tasks (after M6)

T3-style tasks: extensions the owner actually uses, added to the allowlist with exact versions and hashes.
