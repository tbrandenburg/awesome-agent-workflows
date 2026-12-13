"""Run the real Dagu model selector against a fake OpenCode CLI (no inference)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/select-model-tiers.yml"
ECONOMY = "github-copilot/claude-haiku-5.5"
BALANCED = "github-copilot/claude-sonnet-5.5"
ECONOMY_FALLBACK = "openai/gpt-6-luna"
BALANCED_FALLBACK = "openai/gpt-6.2-sol"
CATALOG = [ECONOMY, BALANCED, ECONOMY_FALLBACK, BALANCED_FALLBACK]

# Exercise the exact structured output contract consumed by issue resolution.
WRAPPER = """type: graph
steps:
  - id: select
    action: dag.run
    with:
      dag: select-model-tiers.yml
    output:
      models: {from: stdout, decode: json, select: .outputs.MODEL_TIERS_JSON}
  - id: verify
    depends: [select]
    env:
      - MODELS_JSON: ${select.output.models}
    run: |
      printf '%s\\n' "$MODELS_JSON" > "__RESULT__"
"""

FAKE = """#!/usr/bin/env python3
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
config = json.loads((root / "mock-config.json").read_text())
args = sys.argv[1:]
if args == ["auth", "list", "--format", "json", "--standalone"]:
    print(json.dumps(config["auth"]))
elif args == ["models", "--standalone"]:
    print("\\n".join(config["catalog"]))
elif args[:5] == ["run", "--standalone", "--agent", "build", "--auto"]:
    model = args[args.index("--model") + 1]
    with (root / "calls").open("a") as calls:
        calls.write(model + "\\n")
    status, stdout, stderr = config["responses"].get(model, [0, "MODEL_READY", ""])
    print(stdout)
    print(stderr, file=sys.stderr)
    sys.exit(status)
else:
    sys.exit("Unexpected OpenCode invocation: " + repr(args))
"""


@unittest.skipUnless(shutil.which("dagu"), "Dagu is required for workflow integration tests")
class ModelTierTests(unittest.TestCase):
    def run_selector(self, *, auth=None, catalog=None, responses=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(WORKFLOW, root / WORKFLOW.name)
            (root / "wrapper.yml").write_text(WRAPPER.replace("__RESULT__", str(root / "result")))
            mock = root / "opencode"
            mock.write_text(FAKE)
            mock.chmod(0o755)
            calls = root / "calls"
            result = root / "result"
            env = dict(os.environ, DAGU_HOME=str(root / "dagu-home"),
                       PATH=str(root) + os.pathsep + os.environ["PATH"])
            (root / "mock-config.json").write_text(json.dumps({
                           "auth": auth if auth is not None else [
                               {"id": provider, "connections": [{"type": "credential"}]}
                               for provider in ["github-copilot", "openai"]
                           ],
                           "catalog": catalog if catalog is not None else CATALOG,
                           "responses": responses or {},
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

    def test_catalog_skip(self):
        self.assert_selection(ECONOMY_FALLBACK, BALANCED,
                              [ECONOMY_FALLBACK, BALANCED, BALANCED],
                              catalog=[BALANCED, ECONOMY_FALLBACK, BALANCED_FALLBACK])

    def test_unauthenticated_provider_skipped(self):
        self.assert_selection(ECONOMY_FALLBACK, BALANCED_FALLBACK,
                              [ECONOMY_FALLBACK, BALANCED_FALLBACK, BALANCED_FALLBACK],
                              auth=[{"id": "openai", "connections": [{"type": "env"}]}])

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

    def test_exhaustion_fails(self):
        code, selected, probes, logs = self.run_selector(catalog=[])
        self.assertNotEqual(code, 0, logs)
        self.assertIsNone(selected)
        self.assertEqual(probes, [], logs)
        self.assertIn("No usable model selected", logs)


if __name__ == "__main__":
    unittest.main()
