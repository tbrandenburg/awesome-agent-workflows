"""Static and git-level checks for the skillified workflow's native skill handling."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

workflow = Path(__file__).resolve().parents[1] / "workflows/issue-resolution-skillified.yml"
text = workflow.read_text(encoding="utf-8")


class SkillifiedTests(unittest.TestCase):
    def test_custom_skill_plumbing_is_gone(self):
        for stale in ("id: configure", "skill_sources", "plan_skills", "ci_skills", "review_skills", "plan_tier", "review_tier", "upstream", ".opencode/skills"):
            self.assertNotIn(stale, text)

    def test_every_stage_pins_skills_to_full_commits(self):
        sources = re.findall(r"source: (\S+)", text)
        self.assertEqual(len(sources), 9)
        for source in sources:
            self.assertRegex(source, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")

    def test_exclusions_hide_generated_skills_but_not_other_files(self):
        block = text.split("action: file.write", 1)[1].split("content: |\n", 1)[1]
        patterns = [line.strip() for line in block.split("\n\n", 1)[0].splitlines()]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / ".git/info/exclude").write_text("\n".join(patterns) + "\n")
            skill = repo / ".agents/skills/demo"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("x")
            (repo / ".agents/.dagu-skill-demo.sha256").write_text("x")
            (repo / ".agents/.dagu-skill-install.lock").write_text("x")
            self.assertEqual(self.status(repo), "")
            (repo / ".agents/other.md").write_text("x")
            self.assertIn(".agents/other.md", self.status(repo))

    def status(self, repo):
        return subprocess.check_output(
            ["git", "-C", str(repo), "status", "--porcelain", "-uall"], text=True
        ).strip()


@unittest.skipUnless(shutil.which("dagu"), "Dagu is required for workflow integration tests")
class OutcomeStepsTests(unittest.TestCase):
    """Run the production cleanup/outcome/record_outcome steps for real."""

    def record(self, result):
        steps = {step["id"]: step for step in yaml.safe_load(text.split("\n---\n")[0])["steps"]}
        chain = [dict(steps[name]) for name in ("cleanup", "outcome", "record_outcome")]
        chain[0]["depends"] = ["seed"]
        seed = {"id": "seed", "action": "file.write", "with": {
            "path": "${env.DAG_RUN_WORK_DIR}/evidence/result.json", "create_dirs": True,
            "content": json.dumps(result)}}
        with tempfile.TemporaryDirectory() as tmp:
            dag = Path(tmp) / "outcome.yml"
            dag.write_text(yaml.safe_dump({"name": "outcome", "steps": [seed, *chain]}))
            home = Path(tmp) / "home"
            subprocess.run(["dagu", "start", str(dag)], check=True, capture_output=True,
                           env=dict(os.environ, DAGU_HOME=str(home)), timeout=60)
            (path,) = home.glob("data/dag-run-work/outcome/*/root/evidence/outcome.json")
            return json.loads(path.read_text())

    def test_merged_pr(self):
        got = self.record({"state": "MERGED", "url": "u", "headRefOid": "h", "extra": 1})
        self.assertEqual(got, {"outcome": "merged", "pr": "u", "head": "h"})

    def test_open_pr_is_delivered(self):
        got = self.record({"state": "OPEN", "url": "u2", "headRefOid": "h2"})
        self.assertEqual(got, {"outcome": "delivered", "pr": "u2", "head": "h2"})


if __name__ == "__main__":
    unittest.main()
