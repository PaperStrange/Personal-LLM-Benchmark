# Browser preview

Run these commands from the repository root on a Python 3.12 POSIX host:

```bash
uv sync --locked --group dev
uv run llm-bench --data-dir .bench-data serve \
  --host 127.0.0.1 --port 8765 --viewer-port 8766
```

Keep the terminal running. The application listens on `127.0.0.1:8765`; its Inspect transcript viewer listens on `127.0.0.1:8766`. Both ports must be free. Use different `--port` and `--viewer-port` values if needed, or `--viewer-port 0` to run without the transcript viewer. Closing the foreground process with Ctrl+C stops the application and its owned viewer.

On the computer running the application, open `http://127.0.0.1:8765`:

| Route | Preview |
|---|---|
| `/` | Saved evaluations and the evidence-bundle import action |
| `/new` | Task/provider selection, limits, readiness checks and Start |
| `/runs/{id}` | Saved progress, metrics, attempts, budget, actions and Inspect viewer link |

For a no-cost walkthrough, use **Import bundle** on `/` with `results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json`: a read-only archive of one real `gpt-6-luna` T1 attempt, with its gate result, ledger and Inspect log. To launch a run without API cost, register the local test model described in the README and select the `local-model-check` pack with 256 output tokens; a 135M model exercises the application, not model capability.

The server process is temporary. Saved state in `.bench-data/` remains after shutdown and is reused by the same launch command. SQLite state, Inspect logs, prepared assets and local profiles stay in this ignored data directory; starting the preview does not publish them to the Git remote. Use the run screen's export action to save a portable evidence bundle.

## Opening a Cloud preview

When the server runs on a managed Cloud computer, the localhost URLs above belong to that Cloud computer. Open them in its shared Chrome session through the Cloud Desktop viewer. Typing those URLs into a browser on another computer will not reach the Cloud application.

A separate hosted preview requires a configured authenticated HTTP preview portal and an integration compatible with this application's loopback binding and Host/Origin protections. The current CLI deliberately accepts loopback hosts only; configuring a portal alone does not expose it. SSH forwarding, when available in the client, can provide local access without changing the application binding. Shared Chrome is sufficient for inspecting this release without changing its network exposure.

See [release validation](release-validation.md) for the automated browser and installation checks and remaining live-integration limits.

## Preview verification — 2026-12-02

The application was started with the ports above and left running in the Cloud workspace for review. HTTP checks returned 200 for `/`, `/new` and the Inspect viewer. Shared Chrome visibly rendered **Saved runs**, the empty run history, **New run** and **Import bundle**. The live browser tab was retained for review and a screenshot was captured.

This preview check did not launch a benchmark or make paid model calls. The running preview lasts only while its process and Cloud workspace remain available; the launch command above recreates it with the saved data directory.
