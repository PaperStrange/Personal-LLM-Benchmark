"""No submitted code runs on the host; live contract checks opt into Docker."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from llm_workflow_eval.platform import verifier


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.manifest = {
            "schema_version": 1, "task_version": "t2-v2", "fixture_digest": verifier.fixture_digest(),
            "provenance": {"kind": "agents-export", "session_id": "reported-session"},
            "patch": "patch.diff", "plan": "PLAN.md", "review": "REVIEW.md",
        }
        self.write_manifest()
        (self.root / "patch.diff").write_bytes((verifier.ASSETS / "controls/good.diff").read_bytes())
        (self.root / "PLAN.md").write_text("Submitted planning narrative")
        (self.root / "REVIEW.md").write_text("Submitted review narrative")

    def write_manifest(self):
        (self.root / "manifest.json").write_text(json.dumps(self.manifest))

    def test_import_retains_provenance_and_hashes(self):
        submission = verifier.load_submission(self.root)
        self.assertEqual(submission.manifest["provenance"], self.manifest["provenance"])
        self.assertEqual(set(submission.digests), {"manifest", "patch", "plan", "review"})

    def test_fixture_mismatch_fails_before_docker(self):
        self.manifest["fixture_digest"] = "0" * 64
        self.write_manifest()
        # 摘要不符在任何 Docker 调用之前抛出 ValueError；Docker 不可用时也是同一个错误
        with self.assertRaisesRegex(ValueError, "digest"):
            verifier.verify_submission(self.root)

    def test_historical_evidence_cannot_be_verified_as_v2(self):
        self.manifest["task_version"] = "t2-v1"
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "historical"):
            verifier.load_submission(self.root)

    def test_rejects_path_traversal_and_symlinks(self):
        self.manifest["patch"] = "../outside.diff"
        self.write_manifest()
        with self.assertRaises(ValueError):
            verifier.load_submission(self.root)
        self.manifest["patch"] = "link.diff"
        self.write_manifest()
        (self.root / "link.diff").symlink_to(self.root / "patch.diff")
        with self.assertRaisesRegex(ValueError, "links"):
            verifier.load_submission(self.root)

    def test_digest_covers_paths_and_contents(self):
        (self.root / "patch.diff").write_text("first")
        first = verifier.fixture_digest(self.root)
        (self.root / "patch.diff").write_text("second")
        self.assertNotEqual(first, verifier.fixture_digest(self.root))
        second = verifier.fixture_digest(self.root)
        (self.root / "patch.diff").rename(self.root / "other.diff")
        self.assertNotEqual(second, verifier.fixture_digest(self.root))

    def test_installation_bytecode_does_not_change_fixture_identity(self):
        before = verifier.fixture_digest(self.root)
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "test.cpython-312.pyc").write_bytes(b"installation-specific bytecode")
        self.assertEqual(before, verifier.fixture_digest(self.root))

    def test_sandbox_command_has_only_narrow_readonly_mount(self):
        command = verifier.docker_command(self.root / "input", "sha256:" + "a" * 64, "test", self.root / "config")
        joined = " ".join(command)
        for expected in ("--network none", "--read-only", "--user 65532:65532", "--cap-drop ALL", "no-new-privileges", "--pids-limit 64", "--pull never", "--memory 512m"):
            self.assertIn(expected, joined)
        mounts = [command[i + 1] for i, arg in enumerate(command) if arg == "--mount"]
        self.assertEqual(mounts, [f"type=bind,source={self.root / 'input'},target=/input,readonly"])
        self.assertNotIn("--privileged", command)
        self.assertNotIn("--env-file", command)
        self.assertNotIn("docker.sock", mounts[0])

    def test_unavailable_verifier_is_unscored_infrastructure_failure(self):
        # 不存在的 image（或不可用的 Docker）：verification 不计分
        result = verifier.verify_submission(self.root, image="llm-bench-verifier:missing-test-image")
        self.assertEqual(result.status, "infrastructure_failure")
        self.assertIsNone(result.functional_score)
        self.assertEqual(result.provenance, self.manifest["provenance"])

    def test_only_trusted_completion_can_pass(self):
        # 提交的代码可以控制容器输出；只有可信运行器的完整格式才算完成
        for output in ('{}', '{"status":"passed","checks":{}}', 'fake output', '{"status":"passed","checks":{"patch_applies":true}}'):
            with self.subTest(output=output):
                result = verifier.interpret_completion(0, output, "")
                self.assertEqual(result.status, "infrastructure_failure")
                self.assertIsNone(result.functional_score)
        self.assertEqual(verifier.interpret_completion(137, "", "killed").status, "infrastructure_failure")

    def test_wrong_patch_fails_regardless_of_role_narratives(self):
        failure = json.dumps({"status": "failed", "checks": {"patch_applies": True, "trusted_contract": False}})
        result = verifier.interpret_completion(1, failure, "")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.functional_score, 0)

    @unittest.skipUnless(os.environ.get("LLM_BENCH_DOCKER_TESTS") == "1", "requires an explicitly prepared Docker verifier")
    def test_client_timeout_removes_the_container(self):
        result = verifier.verify_submission(self.root, timeout_seconds=1)
        self.assertEqual(result.status, "infrastructure_failure")
        listed = subprocess.run(["docker", "ps", "--all", "--filter", "name=llm-bench-verify-", "--format", "{{.Names}}"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(listed.stdout.strip(), "")

    @unittest.skipUnless(os.environ.get("LLM_BENCH_DOCKER_TESTS") == "1", "requires an explicitly prepared Docker verifier")
    def test_image_requires_matching_trusted_test_revision(self):
        # 由已准备的 verifier image 派生、带有其他 trusted test revision 标签的 image 被拒绝
        stale = "llm-bench-verifier:stale-label-test"
        subprocess.run(["docker", "build", "--label", "org.llmbench.verifier-sha256=" + "0" * 64, "-t", stale, "-"],
                       input=f"FROM {verifier.DEFAULT_IMAGE}\n", text=True, capture_output=True, check=True)
        self.addCleanup(subprocess.run, ["docker", "image", "rm", "--force", stale], capture_output=True)
        with self.assertRaisesRegex(RuntimeError, "trusted test revision"):
            verifier.inspect_verifier_image(stale)

    @unittest.skipUnless(os.environ.get("LLM_BENCH_DOCKER_TESTS") == "1", "requires an explicitly prepared Docker verifier")
    def test_live_good_defective_and_early_exit_controls(self):
        for control, expected in (("good", "passed"), ("defective", "failed"), ("exit-zero", "failed")):
            with self.subTest(control=control):
                (self.root / "patch.diff").write_bytes((verifier.ASSETS / "controls" / f"{control}.diff").read_bytes())
                result = verifier.verify_submission(self.root)
                self.assertEqual(result.status, expected, result.to_dict())


if __name__ == "__main__":
    unittest.main()
