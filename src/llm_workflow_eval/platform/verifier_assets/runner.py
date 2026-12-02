"""Trusted container entry point. Never run this on the application host."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    workspace = Path("/work/fixture")
    shutil.copytree("/input/fixture", workspace)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"}
    for args in (["git", "apply", "--check", "/input/patch.diff"], ["git", "apply", "/input/patch.diff"]):
        result = subprocess.run(args, cwd=workspace, env=env, text=True, capture_output=True, timeout=10)
        if result.returncode:
            print(json.dumps({"status": "failed", "checks": {"patch_applies": False}, "error": result.stderr[:8192]}))
            return 1
    # Tests live outside the patch tree on the read-only image. Submitted tests
    # and role narratives never determine the functionality result.
    result = subprocess.run(
        [sys.executable, "-I", "/opt/verifier/test_contract.py", str(workspace)],
        cwd=workspace, env=env, text=True, capture_output=True, timeout=45,
    )
    passed = result.returncode == 0
    print(json.dumps({"status": "passed" if passed else "failed",
                      "checks": {"patch_applies": True, "trusted_contract": passed},
                      "test_output": (result.stdout + result.stderr)[:65536]}))
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({"status": "failed", "checks": {"trusted_contract": False}, "error": str(exc)}))
        sys.exit(1)
