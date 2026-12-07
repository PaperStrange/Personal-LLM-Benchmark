# Working within Claude usage limits

The owner's Claude plan has two limits on Claude Code: a 5-hour session limit and a weekly limit. Claude chat, Claude Code and its cloud sessions all draw on the same limits, and model families can carry their own caps. This document sets how the benchmark's work is paced so that a limit never stops work in a state that loses progress, and so that most of each window goes to work that needs Claude.

## Facts this strategy relies on

| Fact | Source |
|---|---|
| Pro and Max plans have a 5-hour session limit and a weekly limit; Claude and Claude Code share them | [Help Center: Claude Code with Pro or Max](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-or-max-plan) |
| Cloud sessions count toward the same plan limits | [Claude Code on the web](https://code.claude.com/docs/en/claude-code-on-the-web.md) |
| Every request resends the conversation; each tool call is another request carrying its output; subagents make their own requests; `/clear` costs nothing, `/compact` is itself a large request | [Costs](https://code.claude.com/docs/en/costs.md) |
| Sonnet costs less than Opus for most coding work; thinking tokens count as output and cannot be turned off on Opus 5.5, but `/effort` lowers them | [Costs](https://code.claude.com/docs/en/costs.md) |
| `/usage` shows plan usage bars, reset times and a breakdown by subagents and tools | [Costs](https://code.claude.com/docs/en/costs.md) |
| At a limit, requests stop until the reset shown; a small wrap-up allowance can finish the current step; usage credits can be bought | [Errors](https://code.claude.com/docs/en/errors.md), [Help Center](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-or-max-plan) |
| Automatic continuation after a reset works only in an open interactive terminal session, not in cloud or background sessions; scheduled tasks are refused at a limit unless usage credits are on | [Interactive mode](https://code.claude.com/docs/en/interactive-mode.md), [Scheduled tasks](https://code.claude.com/docs/en/scheduled-tasks.md) |

The documentation does not say when the 5-hour window starts or at what hour the weekly limit resets; `/usage` shows both for the owner's account.

## The cost driver in this project

The largest cost is conversation length. The session of 2026-12-02 to 2026-12-04 delivered milestone M0 in one conversation; by its end every request resent a very long history, so each late turn cost more than the same work would in a fresh session. The first rule therefore matters more than the others.

## Rules

1. **One slice per session.** A session takes one slice of a milestone with a stated end (for example "the Responses adapter and its tests"), finishes it, commits and pushes, updates `docs/handover.md`, and ends. The next slice starts in a new session that reads `docs/handover.md` first. A slice is sized to fit well inside one 5-hour window.
2. **Handover note.** `docs/handover.md` holds the current state in under a page: branch, last commit, what is done, the next slice, open questions for the owner, where private data lives. Each session updates it as its last step. It replaces re-reading the plan's history.
3. **Model and effort by kind of work.** Opus for design, reviews, decisions and the questions put to the owner; Sonnet for implementing a designed slice, fixing tests and editing documents; Haiku subagents for mechanical lookups. Choose the model when starting the session, and lower `/effort` for routine slices.
4. **Benchmark runs work without Claude.** Candidate runs, judge qualification and campaign rounds are `llm-bench` commands. A session starts them in the background or from a scheduled task and ends; a later short session reads the stored results. Waiting for a run, CI or a reset never happens inside a session.
5. **Scheduled tasks for paced work.** Campaign rounds must be at least two hours apart, and complimentary OpenAI tokens reset at 00:00 UTC. A scheduled task with a short, self-contained prompt ("run round r of campaign X as `docs/handover.md` describes, commit the results, update the handover") does that work in a fresh session. A firing that meets a Claude limit is refused, so the handover note always records which rounds have run, and the next firing repeats a missing round.
6. **Small context per request.** Read files by line range, run tests quietly and print only failures, keep long tool output out of the main conversation (a subagent reads long web pages or logs and returns the answer), and never poll in a loop inside a session.
7. **Checkpoint before the limit.** Commit and push at every finished step: the cloud container does not survive a long pause. When `/usage` shows the window above about 80 %, the session finishes its current step, updates the handover note and ends.
8. **Weekly reserve.** Planned slices use at most about 80 % of the weekly limit; the rest absorbs reviews and fixes the owner asks for. `/usage` at the start of the week shows the reset time to plan against.
9. **One helper agent at a time.** Helper agents draw on the same 5-hour window as the session that starts them. On 2026-12-06 three Opus helpers ran in parallel from a session that already carried two days of history, and the window ran out with all three unfinished. A session runs at most one helper at a time, on Sonnet unless the work needs Opus. Each brief makes the helper write every finished file at once, so a stop loses only the file in progress, and asks for a reply of a few lines. A stopped helper is resumed with a message, which keeps its context, rather than started again.
10. **A helper's work stays with its session.** Only the session that started a helper can resume it. Before such a session ends, each helper either finishes or leaves a state in its files that a fresh helper can continue from, and the handover note names those files.
11. **Long reports stay out of the main conversation.** A helper's report longer than a page is read by the next step that needs it (a merging helper, or the session that writes the record), never pasted whole into a long session.

## How the next milestones map onto sessions

| Work | Kind | Sessions |
|---|---|---|
| M1 code: Responses adapter, daily token guard, qualification procedure and records | Sonnet, one slice each | done 2026-12-06 |
| M1 controls and T1 audit: held-out reviews, two independent audits, the reference review | helper agents one at a time (rule 9) | resumed 2026-12-07 |
| M1 manifest, procedure tests on the local servers, review record | Sonnet | 1 |
| M1 qualification runs through the relay (D23–D25): Luna, then Sol, then Astra | `llm-bench qualify` started in the background; one short session to read each verdict and reconcile with the relay log | 1 to 3, a few minutes of Claude each |
| M2 report engine and charts | Sonnet slices; one Opus review at the end | 3 to 4 |
| M3 Campaign 1 rounds | scheduled tasks, one round per firing, two hours or more apart | 5 firings |
| M3 transcript review and report | Opus | 1 |

When the owner reports the organization's data-sharing level (Build or Launch and Grow), the quota rows above become a calendar in `docs/handover.md`.
