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

    def step(self, name):
        match = re.search(rf"^  - id: {name}\n(.*?)(?=^  - id: |^---|\Z)", text, re.S | re.M)
        self.assertIsNotNone(match, name)
        return match.group(1)

    def test_pr_url_file_is_only_read_by_failure_handler(self):
        reads = [m.start() for m in re.finditer(r'cat "\$STATE/pr-url"', text)]
        self.assertEqual(len(reads), 1)
        self.assertLess(reads[0], text.index("steps:"))
        self.assertNotIn("state_dir}/pr-url", text)
        self.assertIn('tee "$STATE/pr-url"', self.step("publish"))

    def test_pr_url_consumers_depend_on_publish(self):
        for name in ("ci", "ci_final", "publish_review", "finish"):
            self.assertRegex(self.step(name), r"depends: \[[^\]]*\bpublish\b[^\]]*\]", name)
        self.assertIn("$PR_URL", self.step("publish_review"))
        self.assertIn("$PR_URL", self.step("finish"))
        self.assertIn("${PR_URL}", self.step("review_and_repair"))
        self.assertIn("${params.pr}", text.split("id: repair\n", 1)[1])

    def test_report_steps_check_heading(self):
        for name, file, heading in (
            ("publish_plan", "plan.md", "# Plan"),
            ("checkpoint", "implementation.md", "# Implementation"),
            ("publish_implementation", "implementation.md", "# Implementation"),
            ("publish_validation", "validation.md", "# Validation"),
            ("publish_review", "review.md", "# Review"),
        ):
            block = self.step(name)
            self.assertIn(f'head -n1 "$STATE/{file}"', block, name)
            self.assertIn(f'"{heading}"*', block, name)
        for heading in ("# Plan", "# Implementation", "# Validation", "# Review"):
            self.assertRegex(re.sub(r"\s+", " ", text), rf"MUST start with `{heading}`")

    def test_plan_and_validation_require_clean_worktree(self):
        for name in ("publish_plan", "publish_validation"):
            self.assertIn('test -z "$(git status --porcelain)"', self.step(name), name)

    def test_heading_case_and_clean_check_in_real_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / ".git/info/exclude").write_text("/.agents/skills/\n")
            (repo / ".agents/skills").mkdir(parents=True)
            (repo / ".agents/skills/s.md").write_text("x")
            (repo / "plan.md").write_text("# Plan\nbody\n")
            check = 'case "$(head -n1 plan.md)" in "# Plan"*) ;; *) exit 1 ;; esac; test -z "$(git status --porcelain --untracked-files=all -- .agents)"'
            run = lambda: subprocess.run(["sh", "-c", check], cwd=repo).returncode
            self.assertEqual(run(), 0)
            (repo / "plan.md").write_text("Quick check.\n# Plan\n")
            self.assertEqual(run(), 1)
            (repo / "plan.md").write_text("# Plan\n")
            (repo / ".agents/other.md").write_text("x")
            self.assertEqual(run(), 1)

    def status(self, repo):
        return subprocess.check_output(
            ["git", "-C", str(repo), "status", "--porcelain", "-uall"], text=True
        ).strip()


if __name__ == "__main__":
    unittest.main()
