"""The review-budget step of artifact-budget.yml, run as the runner runs it: a shallow clone, the label payload in the environment."""
import json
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
WORKFLOW = (ROOT / ".github" / "workflows" / "artifact-budget.yml").read_text(encoding="utf-8")
PIN = "9e01337768806c5a5bda6dff67b6e345e86b8ec4"


def step_body(name: str) -> str:
    match = re.search(r"- name: " + re.escape(name) + r"\n.*?\n        run: \|\n(.*?)(?=\n      - |\Z)",
                      WORKFLOW, re.S)
    if match is None:
        raise AssertionError(f"missing workflow step {name}")
    return textwrap.dedent(match.group(1)).replace("python3 ", f'"{Path(sys.executable).as_posix()}" ')


def lines(count: int, salt: str = "") -> str:
    return "".join(f"{salt} line {i} {'x' * (i % 7 + 20)}\n" for i in range(count))


class ReviewBudgetStepTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="atlas-workflow-")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", GIT_ALLOW_PROTOCOL="file")

    def git(self, repo: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], env=self.env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def run_step(self, name: str, runner: Path, **env) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "-c", step_body(name)], cwd=runner,
                              capture_output=True, text=True, timeout=120, env=self.env | env)

    def step(self, labels, files: list[dict[str, str]], messages: list[str],
             moved: dict[str, str] | None = None, *, tag_at: str | None = None,
             bad_sha: str | None = None, bad_pin: str | None = None) -> subprocess.CompletedProcess:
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
        if tag_at in {"base", "head"}:
            self.git(source, "tag", "-a", "-m", "event tag", "event-tag", base if tag_at == "base" else head)
            tag = self.git(source, "rev-parse", "event-tag")
            self.assertEqual(self.git(source, "cat-file", "-t", tag), "tag")
            if tag_at == "base":
                base = tag
            else:
                head = tag
        runner = work / "runner"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "pr", source.as_uri(), str(runner)],
                       env=self.env, check=True)
        if tag_at in {"base", "head"}:
            self.git(runner, "fetch", "--no-tags", "--depth=1", "origin", "refs/tags/event-tag")
            self.assertEqual(self.git(runner, "cat-file", "-t", tag), "tag")
        fetched = self.run_step("Fetch the base revision the ratchet compares against", runner,
                                BASE_SHA=base)
        if tag_at == "base":
            self.assertNotEqual(fetched.returncode, 0)
        else:
            self.assertEqual(fetched.returncode, 0, fetched.stdout + fetched.stderr)
        # Exercise the actual shallow history and immutable provider lookup, not a bare script copy.
        # A distinct provider HEAD simulates a caller-selected old or modified checker.
        provider = work / "provider"
        subprocess.run(["git", "init", "-q", "-b", "main", str(provider)], env=self.env, check=True)
        (provider / "scripts").mkdir()
        (provider / CHECKER).write_bytes((ROOT / CHECKER).read_bytes())
        self.git(provider, "add", "-A")
        self.git(provider, "commit", "-qm", "independently reviewed checker")
        pin = self.git(provider, "rev-parse", "HEAD")
        if bad_pin == "tag":
            self.git(provider, "tag", "-a", "-m", "provider tag", "provider-tag", pin)
            pin = self.git(provider, "rev-parse", "provider-tag")
        (provider / CHECKER).write_text('print("WRONG CHECKER EXECUTED")\n', encoding="utf-8")
        self.git(provider, "add", "-A")
        self.git(provider, "commit", "-qm", "different caller-selected pin")
        provider_head = self.git(provider, "rev-parse", "HEAD")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "main",
                        provider.as_uri(), str(runner / "_atlas")], env=self.env, check=True)
        self.assertEqual(self.run_step("Validate the immutable Atlas input", runner,
                                       ATLAS_REF=provider_head).returncode, 0)
        self.assertEqual(self.run_step("Verify the exact Atlas input", runner,
                                       ATLAS_REF=provider_head).returncode, 0)
        self.assertNotEqual(self.run_step("Verify the exact Atlas input", runner,
                                          ATLAS_REF="f"*40).returncode, 0)
        self.assertNotEqual(self.run_step("Validate the immutable Atlas input", runner,
                                          ATLAS_REF="main").returncode, 0)
        if bad_sha is not None:
            head = bad_sha
        scratch = work / "runner-temp"
        scratch.mkdir()
        return self.run_step("Check the pull request against the review budget", runner,
                             BASE_SHA=base, HEAD_SHA=head, LABELS_JSON=json.dumps(labels),
                             REVIEW_CHECKER_SHA=pin if bad_pin in {None, "tag"} else bad_pin,
                             RUNNER_TEMP=str(scratch))

    def test_a_transform_commit_counts_unless_the_pull_request_carries_the_label(self) -> None:
        files = [{f"gen{i}.rs": lines(350, f"g{i}") for i in range(6)}, {"gen0.rs": lines(300, "g0")}]
        messages = ["t\n\nTransform: gen", "trim"]
        results = [self.step(labels, files, messages).returncode for labels in ([], ["docs"], ["docs", "judge-required"])]
        self.assertEqual(results, [1, 1, 0])

    def test_a_pull_request_that_changes_the_checker_needs_the_label(self) -> None:
        files = [{CHECKER: "print('checker')\n"}]
        unlabelled, labelled = (self.step(labels, files, ["checker"]) for labels in ([], ["judge-required"]))
        self.assertEqual((unlabelled.returncode, labelled.returncode), (1, 0), unlabelled.stderr + labelled.stderr)
        self.assertIn("needs the judge-required label", unlabelled.stdout)
        self.assertNotIn("WRONG CHECKER EXECUTED", labelled.stdout)
        for labels in (["other,judge-required,more"], {"label": "judge-required"}, [1], None):
            with self.subTest(labels=labels):
                self.assertNotEqual(self.step(labels, files, ["checker"]).returncode, 0)
        self.assertNotEqual(self.step([], files, ["checker"]).returncode, 0)

    def test_a_base_that_moved_a_checker_change_after_the_fork_does_not_need_the_label(self) -> None:
        done = self.step([], [{"own.rs": lines(5, "o")}], ["own"], moved={CHECKER: "print('moved')\n"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


    def test_fixed_checker_object_identity_and_real_limits(self):
        files = [{f"f{i}.rs": lines(350, f"f{i}") for i in range(3)}]
        result = self.step([], files, ["actual reviewed checker"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("WRONG CHECKER EXECUTED", result.stdout)
        result = self.step([], [{"oversized.rs": lines(400)}], ["file ratchet"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("physical source lines", result.stdout)
        result = self.step([], [{f"f{i}.rs": lines(350) for i in range(7)}], ["commit limit"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("commit limit <2000", result.stdout)
        for tag in ("base", "head"):
            self.assertNotEqual(self.step([], files, ["tag"], tag_at=tag).returncode, 0)
        for bad in ("main", "f" * 40):
            self.assertNotEqual(self.step([], files, ["wrong event"], bad_sha=bad).returncode, 0)
        for bad in ("main", "f" * 40, "tag"):
            self.assertNotEqual(self.step([], files, ["wrong provider"], bad_pin=bad).returncode, 0)

    def test_large_review_remains_advisory(self):
        files = [{f"p{i}-{j}.rs": lines(350, f"part{i}-{j}") for j in range(5)}
                 for i in range(6)]
        result = self.step([], files, [f"slice {i}" for i in range(6)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ADVISORY", result.stdout)
        self.assertIn("review target <10000", result.stdout)

    def test_shared_caller_contract_keeps_required_identity(self):
        self.assertIn(f"REVIEW_CHECKER_SHA: {PIN}", WORKFLOW)
        self.assertIn("LABELS_JSON: ${{ toJSON(github.event.pull_request.labels.*.name) }}", WORKFLOW)
        self.assertNotIn("join(github.event", WORKFLOW)
        self.assertIn("  workflow_call:", WORKFLOW)
        self.assertIn("    name: Boards and tracked images within budget", WORKFLOW)
        self.assertIn("  contents: read", WORKFLOW)
        self.assertIn("Callers must trigger on label", WORKFLOW)
        self.assertIn("addition/removal", WORKFLOW)
        self.assertIn("python3 _atlas/scripts/atlas-artifact-budget.py check", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
