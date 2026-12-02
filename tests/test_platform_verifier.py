"""No submitted code runs on the host; live contract checks opt into Docker."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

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
        with patch.object(verifier, "inspect_verifier_image") as docker:
            with self.assertRaisesRegex(ValueError, "digest"):
                verifier.verify_submission(self.root)
            docker.assert_not_called()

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

    def test_unavailable_docker_is_unscored_infrastructure_failure(self):
        with patch.object(verifier, "inspect_verifier_image", side_effect=RuntimeError("Docker unavailable")):
            result = verifier.verify_submission(self.root)
        self.assertEqual(result.status, "infrastructure_failure")
        self.assertIsNone(result.functional_score)
        self.assertEqual(result.provenance, self.manifest["provenance"])

    def test_only_trusted_completion_can_pass(self):
        for output in ('{}', '{"status":"passed","checks":{}}', 'fake output'):
            with self.subTest(output=output), patch.object(verifier, "inspect_verifier_image", return_value="sha256:" + "a" * 64), patch.object(verifier, "_bounded_run", return_value=(0, output, "")), patch.object(verifier.subprocess, "run"):
                result = verifier.verify_submission(self.root)
                self.assertEqual(result.status, "infrastructure_failure")
                self.assertIsNone(result.functional_score)

    def test_wrong_patch_fails_regardless_of_role_narratives(self):
        failure = json.dumps({"status": "failed", "checks": {"patch_applies": True, "trusted_contract": False}})
        with patch.object(verifier, "inspect_verifier_image", return_value="sha256:" + "a" * 64), patch.object(verifier, "_bounded_run", return_value=(1, failure, "")), patch.object(verifier.subprocess, "run"):
            result = verifier.verify_submission(self.root)
        self.assertEqual(result.functional_score, 0)

    def test_cancellation_kills_container_after_client_timeout(self):
        with patch.object(verifier, "inspect_verifier_image", return_value="sha256:" + "a" * 64), patch.object(verifier, "_bounded_run", side_effect=TimeoutError("time limit")), patch.object(verifier.subprocess, "run") as runner:
            result = verifier.verify_submission(self.root)
        self.assertEqual(result.status, "infrastructure_failure")
        self.assertIn("rm", runner.call_args.args[0])
        self.assertIn("--force", runner.call_args.args[0])

    def test_image_requires_matching_trusted_test_revision(self):
        reply = subprocess.CompletedProcess([], 0, json.dumps([{"Id": "sha256:" + "a" * 64, "Config": {"Labels": {}}}]), "")
        with patch.object(verifier.subprocess, "run", return_value=reply):
            with self.assertRaisesRegex(RuntimeError, "trusted test revision"):
                verifier.inspect_verifier_image()

    @unittest.skipUnless(os.environ.get("LLM_BENCH_DOCKER_TESTS") == "1", "requires an explicitly prepared Docker verifier")
    def test_live_good_defective_and_early_exit_controls(self):
        for control, expected in (("good", "passed"), ("defective", "failed"), ("exit-zero", "failed")):
            with self.subTest(control=control):
                (self.root / "patch.diff").write_bytes((verifier.ASSETS / "controls" / f"{control}.diff").read_bytes())
                result = verifier.verify_submission(self.root)
                self.assertEqual(result.status, expected, result.to_dict())


if __name__ == "__main__":
    unittest.main()
