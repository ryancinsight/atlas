"""The review-budget step of artifact-budget.yml, run as the runner runs it: a shallow clone, the label payload in the environment."""
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKER = "scripts/atlas-review-budget.py"
STEP = re.search(r"- name: Check the pull request against the review budget\n.*?\n        run: \|\n(.*?)(?=\n      - |\Z)",
                 (ROOT / ".github" / "workflows" / "artifact-budget.yml").read_text(encoding="utf-8"), re.S)


def lines(count: int, salt: str = "") -> str:
    return "".join(f"{salt} line {i} {'x' * (i % 7 + 20)}\n" for i in range(count))


class ReviewBudgetStepTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.assertIsNotNone(STEP, "the review budget step is missing from artifact-budget.yml")
        temp = tempfile.TemporaryDirectory(prefix="atlas-workflow-")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

    def git(self, repo: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], env=self.env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def step(self, labels: str, files: list[dict[str, str]], messages: list[str],
             moved: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """Run the step on a pull request of one commit per `files`/`messages` entry over a base commit.

        `moved` is committed on the base branch after the pull request forked, so the base the step sees
        has moved on."""
        work = self.temp / f"run-{sum(1 for _ in self.temp.iterdir())}"
        work.mkdir()
        source = work / "source"
        subprocess.run(["git", "init", "-q", "-b", "main", str(source)], env=self.env, check=True)
        self.git(source, "config", "uploadpack.allowFilter", "true")
        (source / "base.rs").write_text(lines(5), encoding="utf-8", newline="\n")
        self.git(source, "add", "-A")
        self.git(source, "commit", "-qm", "base")
        base = self.git(source, "rev-parse", "HEAD")
        self.git(source, "switch", "-qc", "pr")
        for changes, message in zip(files, messages):
            for name, text in changes.items():
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                (source / name).write_text(text, encoding="utf-8", newline="\n")
            self.git(source, "add", "-A")
            self.git(source, "commit", "-qm", message)
        head = self.git(source, "rev-parse", "HEAD")
        if moved:
            self.git(source, "switch", "-q", "main")
            for name, text in moved.items():
                (source / name).parent.mkdir(parents=True, exist_ok=True)
                (source / name).write_text(text, encoding="utf-8", newline="\n")
            self.git(source, "add", "-A")
            self.git(source, "commit", "-qm", "moved")
            base = self.git(source, "rev-parse", "HEAD")
        runner = work / "runner"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "pr", source.as_uri(), str(runner)],
                       env=self.env, check=True)
        (runner / "_atlas" / "scripts").mkdir(parents=True)
        (runner / CHECKER.replace("scripts/", "_atlas/scripts/")).write_bytes((ROOT / CHECKER).read_bytes())
        script = textwrap.dedent(STEP.group(1)).replace("python3 ", f'"{Path(sys.executable).as_posix()}" ')
        return subprocess.run(["bash", "-c", script], cwd=runner, capture_output=True, text=True, timeout=120,
                              env=self.env | {"BASE_SHA": base, "HEAD_SHA": head, "LABELS": labels})

    def test_a_transform_commit_counts_unless_the_pull_request_carries_the_label(self) -> None:
        files = [{f"gen{i}.rs": lines(350, f"g{i}") for i in range(6)}, {"gen0.rs": lines(300, "g0")}]
        messages = ["t\n\nTransform: gen", "trim"]
        results = [self.step(labels, files, messages).returncode for labels in ("", "docs", "docs,judge-required")]
        self.assertEqual(results, [1, 1, 0])

    def test_a_pull_request_that_changes_the_checker_needs_the_label(self) -> None:
        files = [{CHECKER: "print('checker')\n"}]
        unlabelled, labelled = (self.step(labels, files, ["checker"]) for labels in ("", "judge-required"))
        self.assertEqual((unlabelled.returncode, labelled.returncode), (1, 0), unlabelled.stderr + labelled.stderr)
        self.assertIn("needs the judge-required label", unlabelled.stdout)

    def test_a_base_that_moved_a_checker_change_after_the_fork_does_not_need_the_label(self) -> None:
        done = self.step("", [{"own.rs": lines(5, "o")}], ["own"], moved={CHECKER: "print('moved')\n"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
