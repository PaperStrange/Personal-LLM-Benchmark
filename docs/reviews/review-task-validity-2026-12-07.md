# T1 task-validity review, 2026-12-07

This record merges two independent audits of benchmark task T1 (the "global project review" of the BillingSvc fixture). It also records what the owner changed in revision 4.

## How the review was done

- **Two reviewers, A and B, worked separately.** Each read only the T1 task files (`assets/t1/`: prompt, manifest, rubric, answer key, fixture) and the two grading modules (`packs.py` for the automatic gate, `judges.py` for what the LLM judge sees). Neither read results, docs, tests, git history or the other reviewer's notes. Each wrote a verdict before seeing the other's report. Reviewer A read B's report only after both were finished.
- **Each reviewer checked the task against four kinds of failure:**
  1. *Overly strict*: a correct review fails or scores low.
  2. *Underspecified prompt*: a grader checks something the prompt never asks for.
  3. *Low coverage*: a wrong or blank review passes.
  4. *Misleading prompt*: the prompt or the files steer the candidate toward something the graders penalize.
- **Both reviewers also did the following:**
  - Checked every answer-key item against the fixture code.
  - Checked every manifest anchor.
  - Ran the real gate on test reviews.
  - Ran the fixture code on a private copy, with a scratch database and no network.
- **Terms:**
  - The **gate** is the automatic check (`packs.t1_gate`): section headings, `file:line` citations that exist, and size.
  - The **judge** is the LLM grader. It scores six rubric items using the line-numbered sources and the answer key.
  - **Blocking** means scores should not be trusted until the item is fixed.

## Verdicts

| Reviewer | Verdict | Blocking findings | Non-blocking |
|---|---|---|---|
| A | Valid with listed fixes | A1 (the "precision" item did not check whether reported defects are real), A2 (answer key labeled "ground truth" but missing the two most serious defects) | 16 |
| B | Valid with listed fixes | B1 (answer-key item D16 claimed retries and double charges that the code contradicts) | 19 |

The two reviewers agreed on almost every finding but disagreed on which were blocking. A rated B1's issue (A3) non-blocking, and B rated A1 and A2's issues (B7, B17) non-blocking. All three blocking findings are fixed in revision 4 (decisions D27 and D28).

## Owner decisions applied in revision 4 (2026-12-07)

- **D27, answer key.**
  - New D23 (`billing.py:20`, every invoice taxed at the California rate).
  - New D24 (`billing.py:97`, the nightly charge crashes, and the cents conversion truncates).
  - D16 rewritten without the retry claim.
  - D18 marked low and doubtful.
  - Secondary line references corrected.
  - D10, D19 and D20 restated.
  - The key now says it is not exhaustive.
- **D28.** `t1_precision` is now a four-level score that checks whether each reported defect is real and cited at the right place.
- **D29.** The fixture README's benchmark hints are replaced by neutral project text on the same lines.
- **D30, gate.**
  - Reads real Markdown headings (`#` style and underlined style).
  - Accepts plural and British spellings, the em dash, and the `fixture/` path prefix.
  - Requires at least 200 bytes under each required section, which the prompt now states.

## All findings and their disposition

"Other found it" means the other reviewer reported the same problem independently.

| ID | Category | Finding (short) | Other found it | Disposition |
|---|---|---|---|---|
| A1 | Low coverage | `t1_precision` only re-checked that cited lines exist, which the gate already guarantees; false findings went unpenalized | Yes (B7) | **Fixed in revision 4 (D28).** |
| A2 | Low coverage | Key labeled "ground truth" omits `billing.py:20` (CA tax on every invoice) and `billing.py:97` (charge crash, cent truncation) | Yes (B17, B1) | **Fixed (D27):** D23, D24 and the "not exhaustive" statement. Other omitted defects were not added; they count as valid extra findings under that statement. |
| A3 | Misleading key | D16 claimed "callers retry" and double charges today; the charge path actually crashes first | Yes (B1) | **Fixed (D27).** |
| A4 | Ambiguous key item | D18 "no timeout" is doubtful: sqlite3 waits 5 s by default, the function has no callers, and the line is identical to `db.py:9` | Yes (B12) | **Fixed (D27):** low and doubtful; the key says omitting it is not wrong. B's alternative (move the anchor to `billing.py:112`) was not taken; that line is a valid extra finding. |
| A5 | Wrong key detail | Secondary line references in D4, D5 and D7 pointed at `)` or blank lines | Yes (B11) | **Fixed (D27).** The D4 siblings `billing.py:48` and `reports.py:16-18` were not added; they are valid extras. |
| A6 | Wrong key detail | D10 "cannot be collected"; D11 "yields 7.25" (actually 7.249999999999999) | Partly (B14 covers D10) | **D10 fixed (D27).** **D11 accepted as a recorded limit:** 7.25 is the rounded value, and the item's point (the test asserts the old rate) is correct. |
| A7 | Misleading key | Severities assume a web app that is not in the code (D19, D20, D12, D1); D6, D9 and D17 are generous; no grader checks severity | Yes (B13, B15) | **Partly fixed (D27):** D19 and D20 now say the fixture has no web app and that impact depends on deployment, and D18 is lowered. **The rest is accepted as a recorded limit:** no rubric item scores severity, and `t1_precision` checks whether a defect is real, not how severe it is. The severities of D5, D6, D9, D12 and D17 are unchanged (see "What remains open"). |
| A8 | Misleading prompt | Candidate-visible README said the project is a benchmark, that recall is scored, and "10–15 known issues" | Yes (B18) | **Fixed (D29).** |
| A9 | Overly strict | Gate rejected "Risks", "Debts", "modernisation", underlined headings and bold labels | Yes (B2, B6) | **Fixed (D30).** Bold labels still fail, but the prompt now asks for a Markdown heading. |
| A10 | Overly strict | Citations such as `legacy-billing/x.py:N` and `./x.py:N` fail the whole review | Yes (B3) | **Partly fixed (D30):** `fixture/` is accepted. **The rest is accepted as a recorded limit:** the candidate sees the files as `billing.py`, `tests/test_billing.py`, and so on, so the other forms are unlikely. Re-checked: `legacy-billing/billing.py:19` and `./billing.py:19` still fail. |
| A11 | Underspecified prompt | The 72 KiB size limit is not in the prompt | Yes (B5) | **Recorded limit:** complete reviews run 15–40 KB, and the reference review (`.scratch/m1/reference/reference.md`) is 25.8 KB. A one-line prompt note is still recommended. |
| A12 | Low coverage | A 57-byte stub passed the gate; gate pass measures format only | Yes (B4) | **Partly fixed (D30):** headings inside code blocks no longer count, and each section needs 200 bytes. **Recorded limit for the rest**, on the condition that the gate pass rate is never reported as T1 quality (question Q1). Re-checked: one top heading containing all four keywords, with no real sections, still passes. |
| A13 | Underspecified prompt | The prompt says "explore `fixture/legacy-billing/`" but never says the files are pasted below it | No | **Recorded limit:** the `--- SOURCE billing.py ---` blocks with line numbers explain themselves. Only the operator note in `prompt.md` lines 3-4 is inaccurate. |
| A14 | Overly strict | The old precision wording could count new files that the plan proposes as hallucinations | Yes (B8) | **Fixed (D28):** proposed files and libraries are explicitly not findings. D27 also states that there is no web app. |
| A15 | Ambiguous rubric | `t1_recall` says "provided in state", has no count bands and no rule for crediting neighboring lines, ranges or grouped findings | Yes (B9, B10) | **Not changed; open.** This is the heaviest item (weight 3 of 14), and it now has 24 items. See "What remains open". |
| A16 | Key presentation | The key's preamble had maintainer notes ("regex-match", `jev_judge.py`), and D9's `Expect:` text is cut off | Partly (B10 covers the preamble) | **Partly fixed (D27):** the preamble is rewritten. **Recorded limit:** the `tests/test_anchors.py` note and the cut-off D9 `Expect:` (key line 64) remain; they are cosmetic and do not change grading. |
| A17 | Misleading prompt / no reference | The prompt presents create → persist → email → report as a working flow (nothing wires it) and leaves the payment gateway out of the external dependencies; the key has no reference architecture | Yes (B16) | **Partly addressed (D29):** the README now mentions the nightly card charge. **Open:** prompt wording, plus a short reference architecture for the judge (3 items, weight 6 of 14, rest on the judge's own reading). |
| A18 | Underspecified judge context | The judge never sees the candidate prompt | No | **Recorded limit:** the rubric items restate the requirements; only "severity and category per issue" and "say when unsure" are not visible to the judge. |
| B1 | Misleading key | D16 contradicted by the code (TypeError at line 97, no retry code) | Yes (A3, A2) | **Fixed (D27).** |
| B2 | Overly strict | Section patterns (plurals, British spelling, em dash, underlined headings, bold) | Yes (A9) | **Fixed (D30).** |
| B3 | Overly strict | Citation path forms (`fixture/`, `./`, `legacy-billing/`, case, absolute, `L19`) | Yes (A10) | **Partly fixed (D30); rest is a recorded limit** (as A10). |
| B4 | Low coverage | Stub passes; one keyword title passes; keyword in a code comment passes | Yes (A12) | **Partly fixed (D30):** the code-comment case now fails; the keyword-title case still passes. **Recorded limit** on the Q1 condition. |
| B5 | Underspecified prompt | Size limit not stated | Yes (A11) | **Recorded limit** (as A11). |
| B6 | Underspecified prompt | The prompt did not say sections must be Markdown headings | Yes (A9) | **Fixed (D30):** the prompt now says so. |
| B7 | Low coverage | `t1_precision` was nearly always about 1 and did not check what a cited line shows | Yes (A1) | **Fixed (D28).** |
| B8 | Misleading prompt | Proposed files, and "the Flask app" inferred from the pins, risked precision penalties | Yes (A14, A7) | **Fixed (D28, D27).** |
| B9 | Ambiguous rubric | Recall bands, matching rule, "state" wording; `t1_risks` has no level for risks tied to the code but unranked | Yes (A15) | **Not changed; open** (as A15). |
| B10 | Misleading to judge | Key preamble described a different deterministic tool | Yes (A16, A15) | **Partly fixed (D27)** (as A16). |
| B11 | Wrong key detail | Secondary line references in D4, D5, D7 | Yes (A5) | **Fixed (D27).** |
| B12 | Questionable key item | D18 | Yes (A4) | **Fixed (D27).** |
| B13 | Misleading key severity | D19, D20, D12 impact rests on a web layer that does not exist | Yes (A7) | **Partly fixed (D27); rest is a recorded limit** (as A7). |
| B14 | Wrong key detail | D10 collection claim; the test's expected `10.0` is wrong even after the rename (tax is added) | Partly (A6) | **D10 fixed (D27).** The expected-total point was not added; it is a valid extra finding. |
| B15 | Severity overstated | D5 "leaks under load", D6 dead code rated high, D9 latent | Yes (A7) | **Recorded limit** (as A7). The reviewers measured D5 differently but agree: CPython closes these connections only when it garbage-collects them. A saw open handles go from 5 to 43 over 2,000 calls, so they pile up between collections but do not grow forever. The item is real; "leaks under load" is overstated. |
| B16 | Low coverage of key | No reference for architecture, risks or plan; payment gateway missing from the prompt's externals | Yes (A17) | **Partly addressed (D29); open** (as A17). |
| B17 | Key omits defects | billing.py:20, :97, :112, line items, voided invoices in totals, and others | Yes (A2) | **Fixed (D27)** for the two most serious; the others are valid extras under the "not exhaustive" statement. |
| B18 | Misleading prompt | README benchmark hints | Yes (A8) | **Fixed (D29).** |
| B19 | Low coverage (informational) | Whole-file ranges reach full anchor coverage, while precise citations can miss anchors | Partly (A15 covers neighboring lines) | **Recorded limit:** anchor coverage is informational (`citation_coverage_is_recall: false`) and is not part of the pass or the score. |
| B20 | Naming | `"kind": "noul"`; the key's title says `DEBT-INVENTORY.md` but the file is `judge-answer-key.md` | No | **Partly fixed:** `t1_precision` is now `"score"` (D28), and the README no longer names the key (D29). **Open:** the key's title line still says `DEBT-INVENTORY.md`. |

No finding was rejected.

## New observations while re-checking revision 4

These were found by reviewer A on 2026-12-08 by running the revision 4 gate (`.scratch/m1/audit-a/gate_probe_r4.py`).

- **N1, overly strict, new in D30.** The gate measures the *first* heading whose title matches a section pattern. A short sub-heading such as `### Security risks` inside the debt section, placed before the real `## (c) Risk register`, is the one measured. A correct review then fails with "short section: risk register" (verified). **Fixed 2026-12-08:** every required section now gets its own heading, and a section counts as filled when one of its matching headings carries the minimum content (test `test_a_short_matching_subheading_does_not_fail_a_full_section`).
- **N2, low coverage.** A single top heading `# Architecture, debt, risk and modernization review` followed by 200 bytes and one citation passed all four section checks (verified). **Fixed 2026-12-08:** one heading can stand for only one section, so that review now misses three sections (test `test_one_heading_cannot_stand_for_several_sections`).
- **N3, fixture text.** The new README line 25 says "Run the tests with `pytest tests/`". With no `conftest.py` or pytest settings, the plain `pytest` command cannot import `billing` (seen on a copy in the first audit). This is a true defect that a candidate may report; it is not a task problem.
- **Consistency check.** The prompt asks for "at least 200 characters" and the gate counts 200 UTF-8 bytes. A character is never fewer bytes, so any review that follows the prompt passes.

## Anchors verified (revision 4)

The manifest's 24 anchors equal the key's 24 anchors, in the same order, with no duplicates. Every `Expect:` text is part of its anchored line. The fixture code files are byte-identical to revision 3, and only README.md changed (34 lines, as before). Line text seen:

| Item | Anchor | Line text |
|---|---|---|
| D1 | config.py:5 | `SECRET_KEY = "dev-secret-key-do-not-use"` |
| D2 | config.py:6 | `API_TOKEN = "sk-live-9f2c4a1b7e"` |
| D3 | config.py:11 | `SMTP_PASS = "s3cr3t-mail-pw"` |
| D4 | db.py:24 | `"SELECT id, name, email FROM customers WHERE name = '%s'" % name` |
| D5 | db.py:12 | `def run_query(sql):` |
| D6 | reports.py:9 | `def _tax(amount, state):` |
| D7 | reports.py:17 | `"WHERE strftime('%%Y', created) = '%s' AND strftime('%%m', created) = '%s'"` |
| D8 | billing.py:1 | `"""BillingSvc - invoice generation for the internal billing pipeline.` |
| D9 | reports.py:23 | `f.write("%s,%s,%s,%s\n" % r)` |
| D10 | tests/test_billing.py:10 | `inv = billing.create_invoice(1, [{"sku": "X", "price": 5.0, "qty": 2}])` |
| D11 | tests/test_billing.py:15 | `assert billing.calculate_tax(100.0, "CA") == 7.5` |
| D12 | config.py:3 | `DEBUG = True  # enables verbose tracebacks; was never turned off` |
| D13 | requirements.txt:2 | `flask==1.1.4` |
| D14 | config.py:13 | `DB_PATH = "/var/lib/billingsvc/billing.db"` |
| D15 | billing.py:19 | `subtotal += it["price"] * it["qty"]` |
| D16 | billing.py:94 | `def charge_invoice(invoice_id, card_token):` |
| D17 | db.py:49 | `rows = run_query("SELECT * FROM invoices")` |
| D18 | db.py:58 | `return sqlite3.connect(DB_PATH)` (same text as db.py:9; the key disambiguates with `~ in get_analytics_conn`) |
| D19 | config.py:18 | `ALLOWED_HOSTS = ["*"]` |
| D20 | config.py:20 | `SESSION_COOKIE_SECURE = False` |
| D21 | reports.py:40 | `now = datetime.datetime.now()` |
| D22 | tests/test_billing.py:18 | `def test_db_roundtrip():` |
| D23 | billing.py:20 | `tax = calculate_tax(subtotal, "CA")` |
| D24 | billing.py:97 | `cents = int(inv["total"] * 100)` |

The corrected secondary references now point at the right code:
- `billing.py:54`: the list_invoices SQL.
- `billing.py:40-41`: the save_invoice SQL.
- `billing.py:37` and `billing.py:74`: `conn = get_conn()`.
- `db.py:36-41`: the invoices table.
- `billing.py:102`: the charge payload.
- `billing.py:47-49`: get_invoice.
- `config.py:15`: the tax rates.

## Owner decisions of 2026-12-14 on the open questions

- **Q1 and Q2, D31.** The T1 gate pass rate is a result of its own: accuracy is its failure rate, stability is how pass and fail vary across repeats and rounds, and robustness is the two together. A run that fails the gate counts against the candidate. With the gate reported, A12, B4 and N2 had to be closed: the 200-byte section minimum (D30) fails the stub, and distinct section headings fail the single-heading review.
- **Q3, D32.** `t1_recall` has count bands of the 24 items (0–5, 6–12, 13–20, 21–24) and the matching rule proposed above; the rubric is revision 5.
- **Q4.** N1 is fixed by distinct section headings.

## Small fixes made after the review (2026-12-08)

- The prompt states the citation form (`file:line` or `file:start-end` with the path shown in each source header) and the 73,728-byte limit, and names the payment gateway among external dependencies (A10, A11, A17, B16).
- The key says that a severity or category that differs from it with a stated reason is acceptable (A7, B13, B15), its title states its role (B20), and D9's `Expect:` line is complete (A16).
- The key's D10 says the test is collected only when the fixture root is on the import path, and that the README's `pytest tests/` does not collect the suite (from reviewer B's check of the reference review).

## The reference review

Reviewer A wrote `assets/t1/judge-controls/reference.md` for revision 4. Reviewer B checked it independently, recording expected levels before reading A's: every reported defect real, D1–D24 at their anchors, the gate passed, and seven non-blocking wording problems (a "no caller" claim that two calls contradict, the `%d` behaviour, the internal mail host, the charge step and summary wording, two plan steps without files, a summary hedge). Both reviewers expect level 3 on every item. Reviewer A was stopped before correcting those seven points; the session corrected them as reviewer B proposed, and the review passes the revision 5 gate with coverage 24/24 (26,604 bytes).

## Correction found during qualification (2026-12-14)

The first qualification of `gpt-6-sol-structured-mengluo` passed every development check and the first held-out repeat, then failed Q10: it rated the reference review's `t1_trust` at level 2. A diagnostic request asked the same model to explain that level (`results/qualification-2026-12-14/sol-trust-diagnostic.jsonl`). It named a false sentence in the reference: "Every query goes through `run_query`", while `save_invoice` and `void_invoice` execute SQL directly. It also named "always crashes" as stated more broadly than shown, and a charge-status step without a concurrency-safe design. The session corrected all three in the reference; the expected levels stay at 3. Because the controls digest changed, every judge is qualified from the start on the corrected controls. A correction prompted by a judge's explanation is recorded here, so that a reader can weigh the risk that the reference was revised toward one judge's taste: the first point is a factual error that any reader of the code can confirm; the second and third tighten wording and plan detail.

## Adversarial verification of the reference (2026-12-17)

The third Sol qualification failed Q10 again (reference `t1_precision` 2 and `t1_trust` 2), and its diagnostic (`results/qualification-2026-12-14/sol-precision-diagnostic.jsonl`) named one overstated claim. Rather than edit the reference toward one judge, the session had every factual claim checked against the fixture:

1. Five verifiers each took one part of the reference and tried to refute its claims, running the fixture code on copies where behaviour was in question: 295 claims checked, 36 problems reported.
2. A cross-check confirmed 28 (24 overstated, 3 false, 3 mis-cited, and plan steps without files, by the verifiers' count) and rejected 8 as defensible in context.
3. The 28 corrections were applied; a check of the changed text found 12 new problems those corrections introduced (wrong causes, contradictions with later sentences, incomplete plan designs).
4. A fix-and-check loop, told to shorten or remove unsupported detail rather than add it, settled them in three rounds (12, then 2, then 1, then none).

The full record is `results/qualification-2026-12-14/reference-verification-2026-12-17.json`. The reference is 33,395 bytes, passes the gate with coverage 24/24, and keeps level 3 as the expected level on every item. The point Sol raised (emailing invoices) is among the 28 corrections, together with 27 that no judge had raised.

## What remains open

- The key has no five-line reference architecture (A17's second half); `t1_arch` is graded from the sources.
- The test suite of the fixture cannot run as the README says (N3). It is a true defect a review may report, not a task problem.
- The anchor test (`tests/test_anchors.py`) checks the legacy inventory; a platform test (`test_answer_key_anchors_match_the_manifest_and_the_fixture`) checks the revision 4 key's 24 anchors against the manifest and the fixture.
