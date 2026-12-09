"""Exercise the actual embedded PR gate without network, agents or sleeps."""
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch


workflow = Path(__file__).resolve().parents[1] / "workflows/issue-resolution-skillified.yml"
# Extract the gate exactly as Dagu writes it; keep the DAG self-contained.
source = workflow.read_text(encoding="utf-8").split(
    '      cat > "$STATE/pr-gate.py" <<\'PY\'\n', 1
)[1].split("\n      PY\n", 1)[0]
gate = compile(textwrap.dedent(source), str(workflow), "exec")


class GateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        (self.state / "pr-url").write_text("https://github.com/owner/project/pull/1")
        self.clock = 0
        self.head = "a" * 40
        self.remote_head = self.head
        self.mergeable = "MERGEABLE"
        self.merge_state = "CLEAN"
        self.active = False
        self.api_error = False
        self.checks = lambda: [
            {"name": "tests", "status": "COMPLETED", "conclusion": "SUCCESS"}
        ]

    def sleep(self, seconds):
        self.clock += seconds

    def cli(self, args, **kwargs):
        if args[:2] == ("git", "rev-parse"):
            return self.head
        if args[:2] == ("git", "branch"):
            return "agent/issue-1-test"
        if args[:2] == ("git", "status"):
            return ""
        if args[:3] == ("gh", "pr", "view"):
            return json.dumps({
                "number": 1, "headRefOid": self.remote_head,
                "headRefName": "agent/issue-1-test", "baseRefName": "main",
                "baseRefOid": "b" * 40, "state": "OPEN", "isDraft": False,
                "mergeable": self.mergeable, "mergeStateStatus": self.merge_state,
                "statusCheckRollup": self.checks(),
            })
        if args[:2] == ("gh", "api"):
            if self.api_error:
                raise subprocess.CalledProcessError(1, args)
            if any("/check-runs?" in arg for arg in args):
                return "\n".join(json.dumps(c) for c in (self.checks() or []))
            if any("/status?" in arg for arg in args):
                return ""
            if any("/actions/workflows?" in arg for arg in args):
                return "42" if self.active else ""
        self.fail(f"Unexpected command: {args}")

    def execute(self, mode="observe"):
        env = {"STATE": str(self.state), "REPO": "owner/project",
               "BRANCH": "agent/issue-1-test", "BASE": "main"}
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["gate", mode]), \
                patch.object(subprocess, "check_output", side_effect=self.cli), \
                patch.object(time, "monotonic", side_effect=lambda: self.clock), \
                patch.object(time, "sleep", side_effect=self.sleep), \
                patch("sys.stdout", new=io.StringIO()), \
                patch("sys.stderr", new=io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                exec(gate, {"__name__": "__main__"})
        report = json.loads((self.state / "ci-state.json").read_text())
        return result.exception.code, report

    def assert_result(self, expected, code=0, mode="observe"):
        actual_code, report = self.execute(mode)
        self.assertEqual(code, actual_code, report)
        self.assertEqual(expected, report["result"], report)
        return report

    def attest(self):
        (self.state / "review.md").write_text("review evidence")
        for name in ("reviewed.sha", "validated.sha"):
            (self.state / name).write_text(self.head)

    def test_green(self):
        self.assertEqual("green", self.assert_result("ready")["ci"])

    def test_no_ci(self):
        self.checks = lambda: None
        self.assertEqual("no-checks", self.assert_result("ready")["ci"])
        self.assertGreaterEqual(self.clock, 120)

    def test_configured_ci_missing(self):
        self.checks = lambda: []
        self.active = True
        report = self.assert_result("blocked", code=1)
        self.assertIn("Active Actions", report["reason"])

    def test_no_ci_conflict(self):
        self.checks = lambda: []
        self.mergeable, self.merge_state = "CONFLICTING", "DIRTY"
        self.assert_result("repair")
        self.assertEqual(0, self.clock)

    def test_failed_checks(self):
        self.checks = lambda: [
            {"name": "tests", "status": "COMPLETED", "conclusion": "FAILURE"}
        ]
        self.assert_result("repair")
        self.assert_result("repair", code=1, mode="settled")

    def test_pending_then_green(self):
        self.checks = lambda: [
            {"name": "tests", "status": "IN_PROGRESS" if self.clock < 30 else "COMPLETED",
             "conclusion": None if self.clock < 30 else "SUCCESS"}
        ]
        self.assert_result("ready")
        self.assertGreaterEqual(self.clock, 30)

    def test_api_error_stops_loop_but_fails_gate(self):
        self.checks = lambda: []
        self.api_error = True
        self.assert_result("blocked", mode="settled")
        self.assert_result("blocked", code=1, mode="ready")

    def test_disappearing_ci(self):
        self.assert_result("ready")
        self.checks = lambda: []
        self.assert_result("blocked", code=1)

    def test_remote_head_mismatch(self):
        self.remote_head = "c" * 40
        self.assert_result("blocked", code=1)

    def test_external_blocker_stops_loop(self):
        (self.state / "repair-blocked.md").write_text("Inherited failure")
        self.assert_result("blocked", mode="settled")
        self.assert_result("blocked", code=1, mode="ready")

    def test_changed_review_head_requires_fresh_session(self):
        self.assert_result("ready")
        self.head = self.remote_head = "c" * 40
        # A reviewing agent cannot approve code it just changed.
        self.attest()
        self.assert_result("ready", code=1, mode="review")
        self.assertFalse((self.state / "reviewed.sha").exists())
        self.assertFalse((self.state / "validated.sha").exists())
        self.attest()
        self.assert_result("ready", mode="review")

    def test_policy_block_without_ci(self):
        self.checks = lambda: []
        self.merge_state = "BLOCKED"
        self.assert_result("blocked", code=1)


if __name__ == "__main__":
    unittest.main()
