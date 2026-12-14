import argparse
import hashlib
import shutil
import subprocess
import tarfile
import tomllib
from pathlib import Path

import httpx

# 测试用的 llama-server：从 uv.lock 固定的 llama-cpp-python sdist（按 SHA-256 校验）中的 vendored llama.cpp 构建，
# 提供 /v1/responses，供 Responses endpoint 上的 structured judge 在本地模型上端到端测试
PACKAGE = "llama-cpp-python"
# GGML_NATIVE=OFF：构建结果不依赖构建机的完整指令集，CI 缓存的二进制可在其他 runner 上运行；
# 启用 GitHub runner 都支持的 AVX2、FMA 与 F16C，否则 T1 judge input 的 prompt 处理慢一个数量级
FLAGS = ["-DCMAKE_BUILD_TYPE=Release", "-DGGML_NATIVE=OFF", "-DGGML_AVX=ON", "-DGGML_AVX2=ON", "-DGGML_FMA=ON", "-DGGML_F16C=ON",
         "-DBUILD_SHARED_LIBS=OFF", "-DLLAMA_BUILD_SERVER=ON", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_CURL=OFF"]

parser = argparse.ArgumentParser(description="Build llama-server from the locked llama-cpp-python source distribution")
parser.add_argument("--dest", type=Path, default=Path(".tools/llama-server"))
parser.add_argument("--jobs", type=int, default=4)
args = parser.parse_args()

lock = tomllib.loads(Path("uv.lock").read_text())
(package,) = [entry for entry in lock["package"] if entry["name"] == PACKAGE]
url, expected = package["sdist"]["url"], package["sdist"]["hash"].removeprefix("sha256:")
binary = args.dest / "build" / "bin" / "llama-server"
stamp = args.dest / "source.sha256"
# stamp 记录源码包的 SHA-256 与构建参数：任一变化都重新构建
identity = " ".join([expected, *FLAGS])
if binary.exists() and stamp.exists() and stamp.read_text() == identity:
    print(binary)
    raise SystemExit(0)

download = args.dest / "download"
download.mkdir(parents=True, exist_ok=True)
archive = download / url.rsplit("/", 1)[-1]
digest = hashlib.sha256()
with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response, archive.open("wb") as output:
    response.raise_for_status()
    for block in response.iter_bytes(1 << 20):
        digest.update(block)
        output.write(block)
if digest.hexdigest() != expected:
    raise ValueError(f"{archive} has SHA-256 {digest.hexdigest()}, expected {expected}")

source = args.dest / "source"
with tarfile.open(archive) as bundle:
    bundle.extractall(source, filter="data")
(root,) = source.iterdir()
llama = root / "vendor" / "llama.cpp"
build = args.dest / "build"
subprocess.run(["cmake", "-S", str(llama), "-B", str(build), "-G", "Ninja", *FLAGS], check=True)
subprocess.run(["cmake", "--build", str(build), "--target", "llama-server", "--parallel", str(args.jobs)], check=True)
stamp.write_text(identity)
# 二进制只链接系统库；源码包与解压的源码不再需要
shutil.rmtree(download)
shutil.rmtree(source)
print(binary)
