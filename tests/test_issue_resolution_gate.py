"""Exercise the CURRENT embedded pr-gate wait step without network or sleeps."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch


workflow = Path(__file__).resolve().parents[1] / "workflows/issue-resolution-skillified.yml"
yaml_text = workflow.read_text(encoding="utf-8")
# Extract the Python used by the actual wait step, not an obsolete helper file.
subdag = yaml_text.split("\n---\nname: pr-gate\n", 1)[1]
wait = subdag.split("  - id: wait\n", 1)[1]
source = wait.split("    run: |\n", 1)[1].split("\n    output: VERDICT", 1)[0]
gate = compile(textwrap.dedent(source), str(workflow), "exec")


class GateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.clock = 1.0
        self.mergeable = "MERGEABLE"
        self.merge_state = "CLEAN"
        self.pr_state = "OPEN"
        self.is_draft = False
        self.base = "main"
        self.active_workflows = False
        self.api_error = False
        self.checks = lambda: [
            {"name": "tests", "status": "COMPLETED", "conclusion": "SUCCESS"}
        ]

    def sleep(self, seconds):
        self.clock += seconds

    def cli(self, args, **kwargs):
        if args[:3] == ["gh", "pr", "view"]:
            return json.dumps({
                "headRefOid": "a" * 40,
                "baseRefName": self.base,
                "state": self.pr_state,
                "isDraft": self.is_draft,
                "mergeable": self.mergeable,
                "mergeStateStatus": self.merge_state,
                "statusCheckRollup": self.checks(),
            })
        if args[:2] == ["gh", "api"]:
            if self.api_error:
                raise subprocess.CalledProcessError(1, args)
            return "1" if self.active_workflows else "0"
        self.fail(f"Unexpected command: {args}")

    @contextlib.contextmanager
    def mocked_execution(self, round="0"):
        env = {
            "REPO": "owner/project",
            "PR": "https://github.com/owner/project/pull/1",
            "BASE": "main",
            "STATE_DIR": str(self.state),
            "ROUND": round,
        }
        with patch.dict(os.environ, env), \
             patch.object(subprocess, "check_output", side_effect=self.cli), \
             patch.object(time, "monotonic", side_effect=lambda: self.clock), \
             patch.object(time, "sleep", side_effect=self.sleep), \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            yield

    def execute(self, round="0"):
        with self.mocked_execution(round):
            with self.assertRaises(SystemExit) as result:
                exec(gate, {"__name__": "__main__"})
        report = json.loads((self.state / "ci-state.json").read_text())
        return result.exception.code, report

    def assert_result(self, expected, code=0, round="0"):
        actual_code, report = self.execute(round)
        self.assertEqual(code, actual_code, report)
        self.assertEqual(expected, report["result"], report)
        return report

    def test_native_repeat_is_bounded_and_fail_closed(self):
        ci_step = yaml_text.split("  - id: ci\n", 1)[1].split("  - id: publish_ci\n", 1)[0]
        self.assertIn("on_limit: fail", ci_step)
        self.assertIn("limit: 4", ci_step)
        self.assertIn("round: ${context.step.repeat_index}", ci_step)
        self.assertNotIn("allow_repair", yaml_text)

    def test_green_ci(self):
        self.assertEqual("green", self.assert_result("ready")["ci"])

    def test_pending_ci_becomes_green(self):
        self.checks = lambda: [{
            "name": "tests",
            "status": "IN_PROGRESS" if self.clock < 31 else "COMPLETED",
            "conclusion": None if self.clock < 31 else "SUCCESS",
        }]
        self.assert_result("ready")
        self.assertGreaterEqual(self.clock, 31)

    def test_failed_checks_request_repair(self):
        self.checks = lambda: [
            {"status": "COMPLETED", "conclusion": "FAILURE"}
        ]
        self.assertEqual("failed", self.assert_result("repair")["ci"])

    def test_repair_allowed_through_round_two_then_blocked(self):
        self.checks = lambda: [
            {"status": "COMPLETED", "conclusion": "FAILURE"}
        ]
        self.assert_result("repair", round="2")
        report = self.assert_result("blocked", code=1, round="3")
        self.assertIn("No repair attempts left", report["reason"])

    def test_round_three_can_still_be_ready(self):
        self.assert_result("ready", round="3")

    def test_conflicts_request_repair(self):
        self.mergeable = "CONFLICTING"
        self.merge_state = "DIRTY"
        self.assert_result("repair")
        self.assertEqual(1.0, self.clock)

    def test_outdated_branch_requests_repair(self):
        self.merge_state = "BEHIND"
        self.assert_result("repair")

    def test_no_checks_and_no_actions_is_allowed(self):
        self.checks = lambda: []
        self.assertEqual("no-checks", self.assert_result("ready")["ci"])
        self.assertGreaterEqual(self.clock, 121)

    def test_active_actions_without_checks_is_blocked(self):
        self.checks = lambda: []
        self.active_workflows = True
        report = self.assert_result("blocked", code=1)
        self.assertIn("Active Actions", report["reason"])

    def test_gh_api_errors_fail_the_step(self):
        self.checks = lambda: []
        self.api_error = True
        with self.mocked_execution():
            with self.assertRaises(subprocess.CalledProcessError):
                exec(gate, {"__name__": "__main__"})
        # The error must not be interpreted as successful 'no CI'.
        self.assertFalse((self.state / "ci-state.json").exists())

    def test_closed_pr_is_blocked(self):
        self.pr_state = "CLOSED"
        self.assert_result("blocked", code=1)

    def test_draft_pr_is_blocked(self):
        self.is_draft = True
        self.assert_result("blocked", code=1)

    def test_base_change_is_blocked(self):
        self.base = "other"
        self.assert_result("blocked", code=1)

    def test_reported_external_blocker_is_respected(self):
        (self.state / "repair-blocked.md").write_text("Inherited failure")
        self.assert_result("blocked", code=1)

    def test_unknown_mergeability_times_out(self):
        self.mergeable = "UNKNOWN"
        report = self.assert_result("blocked", code=1)
        self.assertIn("Timed out", report["reason"])
        self.assertGreaterEqual(self.clock, 7201)

    def test_non_clean_merge_policy_blocks(self):
        self.merge_state = "BLOCKED"
        self.assert_result("blocked", code=1)


if __name__ == "__main__":
    unittest.main()
