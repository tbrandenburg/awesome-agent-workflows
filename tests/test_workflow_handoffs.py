"""Real sub-DAG handoffs with harmless children, without GitHub or inference."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@unittest.skipUnless(shutil.which("dagu"), "Dagu is required for workflow integration tests")
class HandoffTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = dict(os.environ, DAGU_HOME=str(self.root / "dagu-home"))

    def write(self, name, content):
        (self.root / name).write_text(content, encoding="utf-8")

    def run_dag(self, name, params):
        result = subprocess.run(
            ["dagu", "start", "--recursive-output", "--params", json.dumps(params),
             str(self.root / name)],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_parallel_prompt_round_trip(self):
        shutil.copyfile(WORKFLOWS / "multi-repo-prompt.yml", self.root / "multi-repo-prompt.yml")
        (self.root / "owner").mkdir()
        fixture = (FIXTURES / "repo-prompt.yml").read_text(encoding="utf-8")
        self.write("repo-prompt.yml", fixture.replace("__ROOT__", self.root.as_posix()))
        prompt = 'Check "quoted" and C:\\path\\file\nSecond line with \\ and "quotes".'
        repos = ["owner/one", "owner/two"]
        branch = "test/round-trip"
        self.run_dag("multi-repo-prompt.yml",
                     {"repos": "\n".join(repos), "prompt": prompt, "branch": branch})
        for repo in repos:
            self.assertEqual(
                json.loads((self.root / (repo + ".json")).read_text(encoding="utf-8")),
                {"repo": repo, "prompt": prompt, "branch": branch},
            )

    def test_triage_fanout(self):
        shutil.copyfile(WORKFLOWS / "github-issue-triage-badge.yaml",
                        self.root / "github-issue-triage-badge.yaml")
        shutil.copyfile(FIXTURES / "github-issue-triage.yaml",
                        self.root / "github-issue-triage.yaml")
        shutil.copyfile(FIXTURES / "triage-fanout.case.yaml",
                        self.root / "batch.test.yaml")
        result = subprocess.run(
            ["dagu", "test", str(self.root / "batch.test.yaml")],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
