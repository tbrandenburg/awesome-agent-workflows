"""Static and git-level checks for the skillified workflow's native skill handling."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
