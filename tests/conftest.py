import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from openai import OpenAI

from llm_workflow_eval.platform.contracts import ProviderProfile

# 本地测试模型：llama-cpp-python server 加载 scripts/fetch_test_model.py 下载的 SmolLM2-135M-Instruct
# 没有模型文件时跳过相关测试；LLM_BENCH_REQUIRE_LOCAL_MODEL=1（CI）时改为失败
ROOT = Path(__file__).resolve().parents[1]
MODEL_ALIAS = "smollm2-135m-instruct"
TEST_PACK = ROOT / "tests/assets/local-model-check/manifest.json"
# 回答没有要求的标题、gate 失败的 pack
GATE_FAILURE_PACK = ROOT / "tests/assets/local-model-gate-failure/manifest.json"


def model_path() -> Path:
    return Path(os.environ.get("LLM_BENCH_TEST_MODEL", ROOT / ".models/SmolLM2-135M-Instruct-Q4_K_M.gguf"))


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_model_server(log_path: Path, port: int | None = None) -> tuple[subprocess.Popen, str]:
    # 启动一个真实的 llama-cpp-python server；返回进程与以 /v1 结尾的 base URL；给定 port 时在同一地址重新启动
    path = model_path()
    if not path.is_file():
        if os.environ.get("LLM_BENCH_REQUIRE_LOCAL_MODEL") == "1":
            pytest.fail(f"Local model tests require {path}; run scripts/fetch_test_model.py")
        pytest.skip(f"local test model not downloaded: run scripts/fetch_test_model.py ({path})")
    port = port or free_port()
    log = log_path.open("a")
    # --interrupt_requests False：新请求不打断正在进行的流式请求，server 按到达顺序逐个处理
    process = subprocess.Popen([sys.executable, "-m", "llama_cpp.server", "--model", str(path), "--model_alias", MODEL_ALIAS,
                                "--n_ctx", "8192", "--n_threads", "2", "--logits_all", "False", "--interrupt_requests", "False",
                                "--host", "127.0.0.1", "--port", str(port)], stdout=log, stderr=subprocess.STDOUT)
    base_url = f"http://127.0.0.1:{port}/v1"
    deadline = time.monotonic() + 120
    with httpx.Client(trust_env=False) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"Local model server exited:\n{log_path.read_text()}")
            try:
                if client.get(base_url + "/models", timeout=0.5).status_code == 200:
                    return process, base_url
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
    stop_model_server(process)
    pytest.fail(f"Local model server did not become ready:\n{log_path.read_text()}")


def stop_model_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


class ServerHold:
    # 一个禁止结束 token 的流式生成占住 server，直到 release() 断开连接；期间到达的请求排队等待
    # 占用时长由测试决定，与模型输出长度和 CPU 速度无关
    def __init__(self, base_url: str):
        client = OpenAI(base_url=base_url, api_key="local-unused", max_retries=0, timeout=600)
        self.stream = client.chat.completions.create(
            model=MODEL_ALIAS, stream=True, max_tokens=7000, temperature=0, seed=0,
            logit_bias={"0": -100, "1": -100, "2": -100},
            messages=[{"role": "user", "content": "Write a very long story."}])
        next(iter(self.stream))

    def release(self) -> None:
        self.stream.close()


def local_profile(base_url: str, **updates) -> ProviderProfile:
    # 本地候选模型 profile：温度 0、固定 seed，生成可重复
    profile = ProviderProfile(id="local-smollm2", model=f"llama-cpp-python/{MODEL_ALIAS}", kind="local", base_url=base_url,
                              offline=True, max_input_tokens=8192, metadata={"temperature": 0, "seed": 0})
    return profile.model_copy(update=updates)


def local_judge(base_url: str, **updates) -> ProviderProfile:
    # 本地 structured judge：同一个测试模型，每个 rubric item 一个受 JSON schema 约束的请求
    profile = ProviderProfile(id="local-judge", model=f"openai/{MODEL_ALIAS}", kind="local", base_url=base_url, offline=True,
                              max_input_tokens=8192, metadata={"adapter": "structured", "temperature": 0, "seed": 0,
                              "response_format": "json_object_schema", "request_timeout_seconds": 120, "max_output_tokens": 16})
    return profile.model_copy(update=updates)


def run_request(pack_id: str, repeats: int, **extra) -> dict:
    return {"pack_id": pack_id, "provider_id": "local-smollm2", "repeats": repeats, "max_tokens": 256, "timeout_seconds": 120,
            "budget_usd": 0, **extra}


@dataclass(frozen=True)
class LocalModel:
    base_url: str
    log_path: Path

    def requests(self) -> int:
        # server 的 access log 中已完成的生成请求数
        return self.log_path.read_text(errors="replace").count('"POST /v1/chat/completions')


@pytest.fixture(scope="session")
def local_model(tmp_path_factory) -> LocalModel:
    log_path = tmp_path_factory.mktemp("local-model") / "server.log"
    process, base_url = start_model_server(log_path)
    try:
        yield LocalModel(base_url, log_path)
    finally:
        stop_model_server(process)
