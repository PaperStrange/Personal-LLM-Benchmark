import argparse
import hashlib
from pathlib import Path

from huggingface_hub import hf_hub_download

# 测试用的本地模型：SmolLM2-135M-Instruct Q4_K_M（Apache-2.0），按 Hugging Face revision 与 SHA-256 固定
REPOSITORY = "bartowski/SmolLM2-135M-Instruct-GGUF"
REVISION = "09816acd5d99df7be770d85ea30822623dab342c"
FILENAME = "SmolLM2-135M-Instruct-Q4_K_M.gguf"
SHA256 = "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d"

parser = argparse.ArgumentParser(description="Download the pinned local test model and verify its SHA-256")
parser.add_argument("--dest", type=Path, default=Path(".models"))
args = parser.parse_args()
args.dest.mkdir(parents=True, exist_ok=True)
path = Path(hf_hub_download(REPOSITORY, FILENAME, revision=REVISION, local_dir=args.dest))
digest = hashlib.sha256()
with path.open("rb") as model:
    for block in iter(lambda: model.read(1 << 20), b""):
        digest.update(block)
if digest.hexdigest() != SHA256:
    raise ValueError(f"{path} has SHA-256 {digest.hexdigest()}, expected {SHA256}")
print(path)
