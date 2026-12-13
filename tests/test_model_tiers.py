"""Run the real Dagu model selector against a fake OpenCode CLI (no inference)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/select-model-tiers.yml"
ECONOMY = "github-copilot/claude-haiku-5.5"
BALANCED = "github-copilot/claude-sonnet-5.5"
ECONOMY_FALLBACK = "openai/gpt-6-luna"
BALANCED_FALLBACK = "openai/gpt-6.2-sol"
CATALOG = [ECONOMY, BALANCED, ECONOMY_FALLBACK, BALANCED_FALLBACK]

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@unittest.skipUnless(shutil.which("dagu"), "Dagu is required for workflow integration tests")
class ModelTierTests(unittest.TestCase):
    def run_selector(self, *, auth=None, catalog=None, responses=None, delays=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = WORKFLOW.read_text(encoding="utf-8")
            if delays:
                # Shorten the actual probe deadline for a fast real timeout test.
                source = source.replace("timeout_sec: 120", "timeout_sec: 3")
            # Invoke the fixture with the installed Python interpreter directly.
            # Only the test copy changes; the production workflow still invokes OpenCode.
            fake = root / "fake_opencode.py"
            shutil.copyfile(FIXTURES / fake.name, fake)
            # Fail closed if the workflow's command layout changes.
            self.assertEqual(source.count("command: opencode"), 3)
            for args in ("args: [auth,", "args: [models,", "args:\n        - run"):
                self.assertEqual(source.count(args), 1, args)
            source = source.replace(
                "command: opencode", "command: " + json.dumps(sys.executable)
            ).replace(
                "args: [auth,", "args: [" + json.dumps(str(fake)) + ", auth,"
            ).replace(
                "args: [models,", "args: [" + json.dumps(str(fake)) + ", models,"
            ).replace(
                "args:\n        - run", "args:\n        - " + json.dumps(str(fake)) + "\n        - run"
            )
            (root / WORKFLOW.name).write_text(source, encoding="utf-8")
            wrapper = (FIXTURES / "model-selector-consumer.yml").read_text(encoding="utf-8")
            (root / "wrapper.yml").write_text(
                wrapper.replace("__RESULT__", json.dumps(str(root / "result"))), encoding="utf-8"
            )
            calls = root / "calls"
            result = root / "result"
            env = dict(os.environ, DAGU_HOME=str(root / "dagu-home"))
            (root / "mock-config.json").write_text(json.dumps({
                           "auth": auth if auth is not None else [
                               {"id": provider, "connections": [{"type": "credential"}]}
                               for provider in ["github-copilot", "openai"]
                           ],
                           "catalog": catalog if catalog is not None else CATALOG,
                           "responses": responses or {},
                           "delays": delays or {},
                       }))
            completed = subprocess.run(
                ["dagu", "start", "--recursive-output", str(root / "wrapper.yml")], env=env,
                cwd=root, capture_output=True, text=True, timeout=60,
            )
            logs = completed.stdout + completed.stderr
            selected = json.loads(result.read_text()) if result.exists() else None
            probes = calls.read_text().splitlines() if calls.exists() else []
            return completed.returncode, selected, probes, logs

    def assert_selection(self, economy, balanced, probes, **kwargs):
        code, selected, actual_probes, logs = self.run_selector(**kwargs)
        self.assertEqual(code, 0, logs)
        self.assertEqual(selected, {"economy": economy, "balanced": balanced,
                                    "premium": balanced}, logs)
        self.assertEqual(actual_probes, probes, logs)

    def test_preferred_models(self):
        self.assert_selection(ECONOMY, BALANCED, [ECONOMY, BALANCED, BALANCED])

    def test_quota_fallback(self):
        self.assert_selection(ECONOMY_FALLBACK, BALANCED,
                              [ECONOMY, ECONOMY_FALLBACK, BALANCED, BALANCED],
                              responses={ECONOMY: [1, "", "insufficient quota"]})

    def test_unexpected_error_is_fatal(self):
        code, selected, probes, logs = self.run_selector(
            responses={ECONOMY: [1, "", "network connection reset"]})
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [ECONOMY], logs)

    def test_nonzero_readiness_is_not_success(self):
        code, selected, probes, logs = self.run_selector(
            responses={ECONOMY: [1, "MODEL_READY", "network connection reset"]})
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [ECONOMY], logs)

    def test_timeout_exit_is_fatal(self):
        code, selected, probes, logs = self.run_selector(
            responses={ECONOMY: [124, "", "authentication error"]})
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [ECONOMY], logs)

    def test_actual_timeout_is_fatal(self):
        code, selected, probes, logs = self.run_selector(
            responses={ECONOMY: [1, "", "authentication error"]}, delays={ECONOMY: 10})
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [ECONOMY], logs)

    def test_exhaustion_fails(self):
        code, selected, probes, logs = self.run_selector(catalog=[])
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [], logs)
        self.assertIn("No usable model selected", logs)


if __name__ == "__main__":
    unittest.main()
