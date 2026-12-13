"""Real sub-DAG handoffs with harmless children, without GitHub or inference."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"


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
        self.write("repo-prompt.yml", """type: graph
params:
  - {name: repo, type: string, required: true}
  - {name: prompt, type: string, required: true}
  - {name: branch, type: string, required: true}
steps:
  - id: received
    action: js.run
    with:
      input:
        repo: ${params.repo}
        prompt: ${params.prompt}
        branch: ${params.branch}
      script: return JSON.stringify(input);
    output: RECEIVED
  - id: save
    depends: [received]
    action: file.write
    with:
      path: __ROOT__/${params.repo}.json
      content: ${RECEIVED}
""".replace("__ROOT__", self.root.as_posix()))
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
        self.write("github-issue-triage.yaml", """type: graph
params:
  - {name: issue_url, type: string, required: true}
steps:
  - id: received
    action: outputs.write
    with:
      values:
        url: ${params.issue_url}
""")
        self.write("batch.test.yaml", """dag: github-issue-triage-badge.yaml
real: [cutoff, fetch_issues, triage_issues]
mocks:
  owner:
    stdout: example
  waiting:
    stdout: '[{"url":"https://github.com/owner/project/issues/1"}]'
  pending:
    stdout: '[{"url":"https://github.com/owner/project/issues/1"},{"url":"https://github.com/owner/project/issues/2"}]'
cases:
  - name: fan out exactly two unique URLs to the actual fixture children
    params:
      count: 2
    expect:
      status: succeeded
      steps:
        triage_issues:
          stdout:
            matches: '(?s)"total":\\s*2,\\s*"succeeded":\\s*2,\\s*"failed":\\s*0.*"url":\\s*"https://github.com/owner/project/issues/1".*"url":\\s*"https://github.com/owner/project/issues/2"'
""")
        result = subprocess.run(
            ["dagu", "test", str(self.root / "batch.test.yaml")],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
