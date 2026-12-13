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
    action: file.write
    with:
      path: __RESULT__
      content: ${select.output.models}
"""

FAKE = """#!/usr/bin/env python3
import json
from pathlib import Path
import sys
import time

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
    print(stderr, file=sys.stderr, flush=True)
    time.sleep(config.get("delays", {}).get(model, 0))
    sys.exit(status)
else:
    sys.exit("Unexpected OpenCode invocation: " + repr(args))
"""


# Windows needs a native executable for exec (not a POSIX shebang script).
# This test-only launcher forwards arguments and streams to the same Python fake.
WINDOWS_LAUNCHER = """package main

import (
    "os"
    "os/exec"
    "path/filepath"
)

func main() {
    exe, err := os.Executable()
    if err != nil { panic(err) }
    args := append([]string{filepath.Join(filepath.Dir(exe), "opencode.py")}, os.Args[1:]...)
    cmd := exec.Command(__PYTHON__, args...)
    cmd.Stdout, cmd.Stderr, cmd.Stdin = os.Stdout, os.Stderr, os.Stdin
    if err := cmd.Run(); err != nil {
        if e, ok := err.(*exec.ExitError); ok { os.Exit(e.ExitCode()) }
        panic(err)
    }
}
"""


@unittest.skipUnless(shutil.which("dagu"), "Dagu is required for workflow integration tests")
class ModelTierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name == "nt":
            directory = tempfile.TemporaryDirectory()
            cls.addClassCleanup(directory.cleanup)
            root = Path(directory.name)
            source = root / "launcher.go"
            source.write_text(WINDOWS_LAUNCHER.replace("__PYTHON__", json.dumps(sys.executable)))
            cls.launcher = root / "opencode.exe"
            subprocess.run(["go", "build", "-o", str(cls.launcher), str(source)],
                           check=True, timeout=120, env=dict(os.environ, GOTOOLCHAIN="local"))

    def run_selector(self, *, auth=None, catalog=None, responses=None, delays=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = WORKFLOW.read_text(encoding="utf-8")
            if delays:
                # Shorten the actual probe deadline for a fast real timeout test.
                source = source.replace("timeout_sec: 120", "timeout_sec: 3")
            (root / WORKFLOW.name).write_text(source, encoding="utf-8")
            (root / "wrapper.yml").write_text(WRAPPER.replace("__RESULT__", json.dumps(str(root / "result"))))
            if os.name == "nt":
                shutil.copyfile(self.launcher, root / "opencode.exe")
                (root / "opencode.py").write_text(FAKE)
            else:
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
