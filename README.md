# Personal LLM Benchmark

A personal, local benchmark application built on Inspect AI. Launch evaluations in the browser or CLI, inspect saved attempts and native scores, cancel or explicitly resume work, and export evidence with its provenance and budget history.

The active release supports T1 project reviews and custom manifest packs, pinned MMLU-Pro/GSM8K tasks, optional local structured or OpenAI Decisions judges, and container verification of imported T2 v2 work. T3 and previous results remain labeled historical material. Live Agents execution is deferred.

## Install and launch

Python 3.12 and a POSIX host are required (the worker lock uses `fcntl`). The committed `uv.lock` pins the complete environment, including `inspect-ai==0.3.294`, `inspect-evals==0.30.0` and `openai==3.26.0`.

```bash
uv sync --locked --group dev
uv run llm-bench --data-dir .bench-data serve
```

Open `http://127.0.0.1:8765`. The Inspect viewer also starts on loopback port 8766; use `serve --viewer-port 0` to disable it or choose another port. The application binds to loopback, serves assets locally and protects mutation requests. It is intended for one user and one active job. Its three screens are saved runs (`/`), configuration and preflight (`/new`), and progress/evidence (`/runs/{id}`).

See [browser preview](docs/browser-preview.md) for the walkthrough, stopping/restarting the app, and opening it in shared Chrome on a Cloud computer.

For a no-cost walkthrough, import the committed live T1 run and open it in the browser:

```bash
uv run llm-bench --data-dir .bench-data import results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json
```

The imported run is a read-only archive of a real `gpt-6-luna` attempt with its gate result, ledger and Inspect log. To execute a run at no API cost, start the local test model (`uv run python scripts/fetch_test_model.py`, then `uv run python -m llama_cpp.server --model .models/SmolLM2-135M-Instruct-Q4_K_M.gguf --model_alias smollm2-135m-instruct --n_ctx 8192 --logits_all False --port 8089`), register it as a local profile with model `llama-cpp-python/smollm2-135m-instruct` and base URL `http://127.0.0.1:8089/v1`, and run the small pack in `tests/assets/local-model-check/`. A 135M model measures the application, not model capability. T1 defaults to three repeats and academic packs to one.

## Providers and judges

Put registered profiles in `.bench-data/profiles.json` before launching the service. A provisioned Ollama model can use:

```json
[
  {
    "id": "my-local",
    "model": "ollama/llama3.2",
    "kind": "local",
    "base_url": "http://127.0.0.1:11434/v1",
    "offline": true,
    "max_input_tokens": 32768
  }
]
```

Model weights are provisioned separately. Local endpoints must be explicit loopback URLs whose path ends in `/v1`. Local compute costs are unmeasured; configured API charges are accounted separately. The built-in `ollama` profile points at the same endpoint and requires that model to be installed.

API profiles use Inspect model names, `kind: "api"`, an `api_key_env` reference, known `input_price_per_million` and `output_price_per_million` values, a verified request bound (`metadata.bounded_request: true`) and `metadata.price_source` (`url`, `retrieved_on`, `tier`, `context`, `cache_write_ttl`); short-context prices apply up to 272,000 input tokens. Each attempt records its cost basis: `registered pricing: <tier>, retrieved <date>`, `registered local pricing`, or `local API charge; compute unmeasured`. Secrets are resolved server-side from environment variables. Never put credential values in profiles or run configuration. Preflight rejects unknown pricing and unsupported/unbounded paid semantics.

Use `--judge PROFILE_ID` independently of `--provider PROFILE_ID`. Every judge profile declares `metadata.request_timeout_seconds`. The judge reads one input: trusted grading instructions naming the rubric's `subject`, the line-numbered sources, the rubric's `reference_evidence`, and the candidate answer in a section labelled untrusted. A local OpenAI-compatible structured judge uses `metadata.adapter: "structured"` with its model and `/v1` endpoint, and declares `metadata.temperature`, `metadata.seed` and `metadata.response_format` (`json_schema` for providers that accept OpenAI structured outputs, `json_object_schema` for llama.cpp-style servers); it sends one request per rubric item, constrained to that item's level index or probability. A provider that rejects one of these fields leaves the grade as `infrastructure_failure`. Decisions uses `metadata.adapter: "decisions"`, the supported Decisions model, an API credential reference and a verified provider-enforced `metadata.max_request_cost_usd`. Decisions has no SDK output-token limit: do not assert bounded semantics unless your provider arrangement actually guarantees them. SDK retries and explicit prompt-cache writes are disabled. When usage reports cache reads or writes, configure verified `metadata.cached_input_price_per_million` and `metadata.cache_write_price_per_million` total token rates, including applicable regional rates. Missing applicable pricing keeps the reservation uncertain and the charge unavailable; it is never recorded as zero.

A structured judge on OpenAI's reasoning models uses `metadata.endpoint: "responses"` with `metadata.reasoning_effort` and `metadata.response_format: "json_schema"`, and declares no temperature or seed, which those models reject.

T1 deterministic failures prevent judge calls. Without a judge, subjective scores are unavailable. Decisions probabilities are preserved as fractional rubric values, never represented as judge confidence.

A judge must be qualified before it grades T1. `llm-bench qualify --judge PROFILE_ID --budget USD` grades the T1 judge controls in `src/llm_workflow_eval/platform/assets/t1/judge-controls/` (their `manifest.json` records each file's SHA-256): four null probes that must fail the gate without any reservation, a 17,501-byte size probe that must grade `completed`, six development controls three times, then, only if every development check passes, five held-out controls and the reference review three times. Checks Q1–Q10 of the [plan](docs/plans/live-evaluation-campaign.md) (L-2) decide `qualified` or `disqualified`; connection errors, timeouts and uncertain costs end with `infrastructure_failure`, and a campaign budget too small for the next request with `budget_stopped`, neither with a verdict. The record is written once in the data directory's database and under `judges/<profile_id>/`, travels in the qualification run's bundle, and `llm-bench qualifications` lists them. A judged T1 run requires a `qualified` record matching the judge profile, adapter revision, rubric and controls; the record's ID enters the run's cohort. Packs without judge controls (custom packs) still run judged; their grades carry no qualification.

## Prepare and run academic packs

Prepare while connected, preserving the resulting Hugging Face cache directories:

```bash
uv run llm-bench --data-dir .bench-data prepare t1 mmlu_pro gsm8k
uv run llm-bench --data-dir .bench-data run \
  --pack mmlu_pro --provider my-local --mode offline --preflight
uv run llm-bench --data-dir .bench-data run \
  --pack mmlu_pro --provider my-local --mode offline
uv run llm-bench --data-dir .bench-data run \
  --pack gsm8k --provider my-local --mode offline
```

Smoke selections are frozen at 28 MMLU-Pro cases (two per subject) and 20 GSM8K cases. `--full` explicitly selects the pinned full split; `--sample-id ID` may be repeated for an explicit selection. Upstream task parameters and scorers are retained, including GSM8K's few-shot examples. No aggregate score combines these native academic metrics with workflow gates.

Missing assets fail preflight before model calls. Offline mode disables dataset downloads and cloud profiles; it requires a prepared cache and reachable local model. Browsing and exporting saved evidence require neither a model nor networking.

## Lifecycle and evidence

```bash
uv run llm-bench --data-dir .bench-data list
uv run llm-bench --data-dir .bench-data show RUN_ID
uv run llm-bench --data-dir .bench-data cancel RUN_ID
uv run llm-bench --data-dir .bench-data resume RUN_ID
uv run llm-bench --data-dir .bench-data grade RUN_ID
uv run llm-bench --data-dir .bench-data export RUN_ID evidence.json
uv run llm-bench --data-dir .bench-archive import evidence.json
```

Regrading retains the saved judge configuration and original rollout identity. Changed configurations require a new run. Resume keeps completed samples and budget history, creating linked attempts only for unfinished work. Restart marks unfinished jobs interrupted and requires explicit resume. Imported bundles are read-only archives with original provenance; importing does not authenticate a submitter's claims.

The default $25 application ledger is shared across candidate calls, judge calls, resume and regrading. Bounded cost is reserved before dispatch. Ambiguous timeouts retain reservations. Successes, failures, unscored cases, coverage and uncertain spend remain visible. A budget stop is administrative and unscored. The bound depends on correct configured prices and provider limits, not an unconditional billing guarantee.

Spend across campaigns is capped by an iteration ledger, a SQLite file named by `LLM_BENCH_SPEND_LEDGER`. A run with a paid candidate or judge requires it: the run's campaign budget is allocated from the ledger before the run exists, and a budget larger than the unallocated amount is refused. Every paid request needs an open allocation. Closing a campaign returns its unspent and unreserved amount; uncertain reservations stay counted. The margin is never allocated; spend above a campaign's allocation (best-effort provider limits) draws on it, and once it is used up every paid request is refused.

A profile that runs on complimentary tokens (OpenAI's data-sharing program) declares `metadata.complimentary_quota`, a name shared by every profile that draws on the same daily quota, and `metadata.complimentary_daily_tokens`, the quota's size; it also keeps its prices. Before each request the iteration ledger holds the request's worst-case tokens (input limit plus output limit) against every UTC day its timeout window touches, and refuses the request when the day's settled and held tokens would pass 90 % of the quota. A request settles at $0 with the tokens the provider reports, and its record keeps the list price (`list_price_usd`, cost basis `complimentary (data sharing); list price $…`). Undispatched requests release their tokens; uncertain ones stay counted at their limit. `llm-bench ledger status` lists the settled and held tokens of each quota per UTC day. Other use of the same OpenAI project draws on the quota without passing through the ledger.

```bash
export LLM_BENCH_SPEND_LEDGER=$PWD/.bench-data/iteration-ledger.sqlite
llm-bench ledger init --cap 11 --margin 0.5
llm-bench ledger record-external --amount 0.0179 --description "probes" --evidence results/live-probes-2026-12-02/README.md
llm-bench ledger close CAMPAIGN_ID
llm-bench ledger status
```

Inspect logs are stored under `DATA_DIR/logs`. Use the run screen's viewer command or:

```bash
uv run inspect view --host 127.0.0.1 --port 8766 \
  --log-dir .bench-data/logs --recursive --no-trust-content
```

## Custom workflow packs and T2 imports

Register a trusted local T1-style manifest with `llm-bench --data-dir .bench-data prepare --manifest path/to/manifest.json`. It specifies an immutable ID/revision, source filenames, prompt, rubric, section checks and citation anchors. Only registered scorers run; the browser cannot provide Python imports or commands. See [custom packs](docs/custom-packs.md).

T2's [v2 contract](tasks/T2-v2.md) defines current-total discounts, compounding, half-up cents, rejection without mutation and unrelated-field preservation. Prepare its verifier explicitly, then import a submission:

```bash
uv run llm-bench --data-dir .bench-data prepare --verifier
uv run llm-bench --data-dir .bench-data import path/to/submission --t2
```

The patch is applied and executed only inside a non-root, network-disabled, resource-limited Docker container. Trusted tests determine functionality; plans, reviews and optional exported Agents traces retain submitted provenance. See [verifier preparation and controls](verifier/README.md). Docker absence yields an infrastructure failure, never verified correctness.

## Validation and interpretation

```bash
uv run python scripts/fetch_test_model.py
uv run python scripts/build_llama_server.py
uv run pytest tests -q
uv build
```

No test uses a mock, fake or monkeypatch. Pure functions are tested on recorded provider data from `results/`. Engine, service, judge and browser lifecycle tests run against a real local model: `tests/conftest.py` starts `llama-cpp-python`'s server with SmolLM2-135M-Instruct (Q4_K_M, pinned by Hugging Face revision and SHA-256 in `scripts/fetch_test_model.py`). Judges on the Responses endpoint are tested against `llama-server`, which `scripts/build_llama_server.py` builds from the llama.cpp source inside the locked `llama-cpp-python` source distribution (checked against the SHA-256 in `uv.lock`; CMake, Ninja and a C++ compiler required). Without the downloaded model or the built server those tests skip, and `LLM_BENCH_REQUIRE_LOCAL_MODEL=1` makes that a failure. OpenAI live tests (`LLM_BENCH_LIVE_OPENAI=1` with `LLM_BENCH_SPEND_LEDGER`), Docker verifier tests (`LLM_BENCH_DOCKER_TESTS=1`) and the dataset download test (`LLM_BENCH_NETWORK_TESTS=1`) skip without their environment.

CI fetches the model, builds `llama-server` (cached by the lock file and build script), runs the suite with the local model, Chromium and Docker required, runs the dataset download test, and installs the wheel outside the checkout, where it runs a local-model evaluation and round-trips the committed live bundle. See [release validation](docs/release-validation.md) for the checks run and their evidence.

The fixture is synthetic and public; no contamination guarantee is made. Three T1 repeats and academic smoke subsets do not establish reliability, superiority or an overall ranking. See [methodology](docs/methodology.md), [implementation plan](docs/plans/inspect-benchmark-platform.md) and [backlog](docs/backlog.md).

`results/` preserves historical material; it is not a source of current benchmark rankings, and old scores are not silently reinterpreted. The v1 evaluator and legacy drivers are archived at tag `archive/v1-evaluator`, and the Angular dashboard at `archive/angular-dashboard`; both tags mark commit `587b83e`, the last that contains them.

MIT — see [LICENSE](LICENSE).
