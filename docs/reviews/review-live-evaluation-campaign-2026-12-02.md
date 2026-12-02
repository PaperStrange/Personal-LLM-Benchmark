# Review record: live evaluation campaign plan (2026-12-02)

Reviewers: adversarial methodology + mistake-hunt/executability (independent
subagents, parallel, read-only, bound by AGENTS.md). Verdicts on the draft at
`b2f6567`: adversarial REJECT (3 BLOCKERs, 10 SHOULD-FIX, 2 NOTEs);
mistake-hunt APPROVE WITH FIXES (2 BLOCKERs, 10 SHOULD-FIX, 4 NOTEs). The
operator re-measured the shared blocker before applying fixes: the fixed part
of a numbered-layout judge request is 20,175 bytes and the one real T1 review
is 17,501 bytes. All findings applied in the revised plan.

## Adversarial

- **A1 / M1 (judge input bound):** a 32,768 bound left 11,569 bytes for a
  review. Applied: judge `max_input_tokens` 131,072 and
  `max_request_cost_usd` $0.0164; T1 `max_evidence_bytes` 73,728; a 17,501-byte
  size probe in qualification.
- **A2 / M4 (budget enforcement):** separate ledgers could not bound the
  iteration. Applied: `IterationLedger` holding the $11, a $0.50 Agents
  overrun margin, allocation at campaign creation for CLI, browser and live
  tests; budget table recomputed with every campaign on its own row.
- **A3 (mocks and fakes):** applied: the `mock` profile kind, `mockllm`,
  monkeypatch and `SimpleNamespace` fakes, `unittest.mock` and the canned
  `mock_typesafe` helper are removed or rewritten; acceptance includes a grep
  over `src` and `tests`.
- **A4 (self-grading):** applied: same-model scores stay outside every order;
  the order needs a judge whose model is not a candidate.
- **A5 (time limit):** applied: `min_timeout_seconds` 1,800 for T1; unusable
  causes reported separately with the K = 3 limit line.
- **A6 (uncertain reservations):** applied: only a plan-time refusal makes a
  candidate budget-blocked; Campaign 1 carries headroom for one Astra request
  and one judge call.
- **A7 / M2 (scale judge):** applied: development, held-out and null controls
  for `t1-large-v1` and a qualification run with its budget row.
- **A8 / M10 (calibration statistics and sets):** applied: judge level from the
  argmax of Decisions probabilities, agreement and kappa per grader; the
  iteration's 18 outputs are stated, and the further campaign with a fourth
  model is decision D5.
- **A9 (dependencies):** applied: dependency diagram redrawn.
- **A10 (harness contribution):** applied: `HarnessReport` for `gpt-6-luna`
  only, on gate pass rate, citation coverage, cost and latency.
- **A11 (tool definitions in the input bound):** applied in L-4.
- **A12 (controls that chose the layout):** applied: held-out controls derived
  from the live review by an author who has not seen probe scores; both sets
  must pass.
- **A13 / M6 (v1 rules):** applied: the Measurement design states the rules,
  defines a complete candidate, and decision D15 lists the departures from v1.
- **A14 (item coupling):** applied in Limits; per-item scores shown beside
  each composite.
- **A15 (Claude Code on `gpt-6-luna`):** applied as decision D16 and an L-9
  statement.

## Mistake-hunt

- **M3 (truncation test blocked by the new minimum):** applied: a pure
  `attempt_status` tested on the recorded `.eval` log; preflight refusal test;
  one live run at 16,384.
- **M5 (campaign bundles):** applied: `llm-bench export --campaign ID`.
- **M7 (input bound in bytes; per-pack profiles):** applied in L-6.
- **M8 (null probes outside the package):** applied: byte copies stored with
  the controls.
- **M9 (call duration):** applied in F6.
- **M11 (README reproduction):** applied: the profile comes from the bundle.
- **M12 (Agents evidence file):** applied: probe re-run with output saved;
  `agents-session-access.jsonl` records one turn with `usage: null` and one
  with 6,967 input tokens (6,964 cached).
- **M13 (legacy driver import behaviour):** applied in F11.
- **M14 (dependencies):** applied: `inspect-swe==0.3.4`, `mcp==2.3.0`.
- **M15 (`json_schema` on llama-cpp-python):** applied:
  `metadata.response_format` selects the request form.
- **M16 (word rules):** applied.

## Methodology sources

Read in full and applied as the plan's Measurement design: S1 Anthropic
"Demystifying evals for AI agents"; S2 Anthropic "Infrastructure noise in
agentic coding evals"; S3 OpenAI "Separating signal from noise in coding
evaluations"; S4 Miller, "Adding Error Bars to Evals" (arXiv 2411.00640),
whose verbatim text covered Sections 1–6; its appendices were not read in
full and the plan uses no appendix formula.

## Standing

The plan's scope and deliverables stand. The revision changes the judge
sizing, budget enforcement, comparison rules, test rules and calibration set
sizing, and adds the pre-declared detectable effect (≈ 0.094 at K = 3).
