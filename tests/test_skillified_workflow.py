"""Static and git-level checks for the skillified workflow's native skill handling."""

import json
import os
import re
import subprocess
import tempfile
import textwrap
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
        for name in ("ci", "publish_review", "finish"):
            self.assertRegex(self.step(name), r"depends: \[[^\]]*\bpublish\b[^\]]*\]", name)
        self.assertIn("$PR_URL", self.step("publish_review"))
        self.assertIn("$PR_URL", self.step("finish"))
        self.assertNotIn("PR_URL", self.step("review_and_repair"))
        self.assertNotIn("pr-url", self.step("review_and_repair"))
        self.assertIn("${params.pr}", text.split("id: repair\n", 1)[1])

    def test_stage_order_reviews_before_publish(self):
        chain = ["plan", "publish_plan", "implement", "checkpoint", "publish_implementation",
                 "validate", "publish_validation", "review_and_repair", "publish", "ci",
                 "publish_ci", "publish_review", "finish"]
        for prev, name in zip(chain, chain[1:]):
            self.assertRegex(self.step(name), rf"depends: \[[^\]]*\b{prev}\b[^\]]*\]", name)
        self.assertLess(text.index("id: review_and_repair"), text.index("id: publish\n"))
        self.assertNotIn("ci_final", text)

    def test_review_is_local_and_publish_requires_review(self):
        review = self.step("review_and_repair")
        self.assertIn("git diff origin/${BASE}...HEAD", review)
        self.assertIn("never push", review)
        publish = self.step("publish")
        self.assertIn('test "$(cat "$STATE/reviewed.sha")" = "$(git rev-parse HEAD)"', publish)
        self.assertIn('test "$(cat "$STATE/validated.sha")" = "$(git rev-parse HEAD)"', publish)
        self.assertLess(publish.index("reviewed.sha"), publish.index("git push"))

    def test_review_comment_needs_ancestor_not_head(self):
        block = self.step("publish_review")
        self.assertIn('git merge-base --is-ancestor "$(cat "$STATE/reviewed.sha")" HEAD', block)
        self.assertNotIn('reviewed.sha")" = "$(git rev-parse HEAD)"', block)

    def test_finish_needs_ancestor_and_ready_gate_on_head(self):
        block = self.step("finish")
        self.assertIn('git merge-base --is-ancestor "$(cat "$STATE/reviewed.sha")" "$HEAD_SHA"', block)
        self.assertIn('jq -r .result "$STATE/ci-state.json")" = ready', block)
        self.assertIn('jq -r .head "$STATE/ci-state.json")" = "$HEAD_SHA"', block)
        self.assertNotIn('reviewed.sha")" = "$HEAD_SHA"', block)
        self.assertNotIn("validated.sha", block)

    def test_finish_gate_in_real_shell(self):
        block = self.step("finish")
        start = block.index('git merge-base --is-ancestor')
        end = block.index('test "$(git branch')
        guard = "set -eu\nHEAD_SHA=\"$(git rev-parse HEAD)\"\n" + textwrap.dedent(block[start:end])
        with tempfile.TemporaryDirectory() as tmp:
            repo, state = Path(tmp) / "r", Path(tmp) / "s"
            repo.mkdir(); state.mkdir()
            git = lambda *a: subprocess.check_output(["git", "-C", str(repo), *a], text=True).strip()
            git("init", "-q")
            for n in ("a", "b"):
                (repo / n).write_text(n)
                git("add", n)
                git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", n)
            first, head = git("rev-parse", "HEAD~1"), git("rev-parse", "HEAD")
            side = git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "-m", "x", "HEAD^{tree}")

            def run(reviewed, result, ci_head):
                (state / "reviewed.sha").write_text(reviewed + "\n")
                (state / "ci-state.json").write_text(json.dumps({"result": result, "head": ci_head}))
                return subprocess.run(["sh", "-c", guard], cwd=repo, env={**os.environ, "STATE": str(state)},
                                      capture_output=True).returncode
            self.assertEqual(run(first, "ready", head), 0)
            self.assertEqual(run(head, "ready", head), 0)
            self.assertNotEqual(run(first, "ready", first), 0)
            self.assertNotEqual(run(first, "repair", head), 0)
            self.assertNotEqual(run(side, "ready", head), 0)

    def test_ci_loop_allows_three_rechecked_repairs(self):
        block = self.step("ci")
        self.assertIn("limit: 4", block)
        self.assertIn("on_limit: fail", block)
        self.assertIn("round: ${context.step.repeat_index}", block)
        self.assertNotIn("allow_repair", text)
        self.assertIn("on_limit: fail", self.step("review_and_repair"))

    def repo_with_head(self, tmp):
        repo, state = Path(tmp) / "r", Path(tmp) / "s"
        repo.mkdir(); state.mkdir()
        git = lambda *a: subprocess.check_output(["git", "-C", str(repo), *a], text=True).strip()
        git("init", "-q", "-b", "feat")
        (repo / "a").write_text("a")
        git("add", "a")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
        return repo, state, git("rev-parse", "HEAD")

    def test_publish_guard_in_real_shell(self):
        block = self.step("publish")
        guard = textwrap.dedent(block[block.index("set -eu"):block.index("gh issue view")])
        with tempfile.TemporaryDirectory() as tmp:
            repo, state, head = self.repo_with_head(tmp)
            run = lambda: subprocess.run(["sh", "-c", guard], cwd=repo, capture_output=True,
                                         env={**os.environ, "STATE": str(state), "BRANCH": "feat"}).returncode
            for name in ("reviewed.sha", "validated.sha"):
                (state / name).write_text(head + "\n")
            self.assertEqual(run(), 0)
            (state / "repair-blocked.md").write_text("blocked")
            self.assertNotEqual(run(), 0)
            (state / "repair-blocked.md").unlink()
            (repo / "dirty").write_text("x")
            self.assertNotEqual(run(), 0)
            (repo / "dirty").unlink()
            for name in ("reviewed.sha", "validated.sha"):
                (state / name).write_text("0" * 40 + "\n")
                self.assertNotEqual(run(), 0)
                (state / name).write_text(head + "\n")
            self.assertEqual(run(), 0)

    def test_review_repeat_condition_in_real_shell(self):
        condition = re.search(r"condition: '(.*)'", self.step("review_and_repair")).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            repo, state, head = self.repo_with_head(tmp)
            run = lambda: subprocess.run(["sh", "-c", condition], cwd=repo, capture_output=True,
                                         env={**os.environ, "STATE": str(state)}).returncode
            self.assertNotEqual(run(), 0)
            (state / "reviewed.sha").write_text(head + "\n")
            self.assertNotEqual(run(), 0)
            (state / "validated.sha").write_text("0" * 40 + "\n")
            self.assertNotEqual(run(), 0)
            (state / "validated.sha").write_text(head + "\n")
            self.assertEqual(run(), 0)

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
            self.assertIn('test -n "$(git status --porcelain)"', self.step(name), name)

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
