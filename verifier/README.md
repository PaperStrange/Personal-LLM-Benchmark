# Prepared T2 v2 verifier

The installed resources are in
`src/llm_workflow_eval/platform/verifier_assets/`. The image uses Python 3.12,
Git for patch application, and trusted standard-library tests. Preparation
requires network access to pull/build dependencies; verification always uses
`--pull never` and `--network none`.

Prepare the image explicitly:

```sh
python -c 'from llm_workflow_eval.platform.verifier import build_verifier_image; print(build_verifier_image())'
```

The preparation result records the immutable Docker image ID and verifier
source digest. Verification requires that digest label and dispatches the
immutable image ID. A stale image must be prepared again.

After preparation, run the real known-good, defective, and early-exit controls:

```sh
LLM_BENCH_DOCKER_TESTS=1 python -m unittest tests.test_platform_verifier -v
```

Without `LLM_BENCH_DOCKER_TESTS=1`, the real Docker control is explicitly
skipped. Application tests never execute submitted patches on the host.
`tasks/T2-v2.md` specifies the import format and functionality contract.

The daemon endpoint is the managed local `unix:///var/run/docker.sock`.
No remote daemon fallback or privileged-container fallback is attempted.
