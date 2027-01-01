"""Exercise Atlas's actual immutable-base review step in isolated Git repos."""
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
WORKFLOW = ROOT / ".github/workflows/atlas-conformance.yml"
STEP = re.search(
    r"- name: Review source and commit sizes using the immutable base checker\n"
    r".*?\n        run: \|\n(.*?)(?=\n      - |\Z)",
    WORKFLOW.read_text(encoding="utf-8"),
    re.S,
)


def lines(count, salt):
    return "".join(f"{salt} line {i}\n" for i in range(count))


class RootReviewStep(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(STEP)
        scratch = tempfile.TemporaryDirectory(prefix="atlas-root-review-")
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.repo = root / "source"
        self.temp = root / "runner-temp"
        self.temp.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
            GIT_ALLOW_PROTOCOL="none", GIT_NO_LAZY_FETCH="1",
        )
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)],
                       env=self.env, check=True)
        self.write(CHECKER, (ROOT / CHECKER).read_text(encoding="utf-8"))
        self.base = self.commit("base checker")
        self.git("switch", "-qc", "fixture")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], env=self.env,
            text=True, capture_output=True, check=True,
        ).stdout.strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def run_step(self, head, labels, base=None):
        run = textwrap.dedent(STEP.group(1)).replace("python3 ", f'"{sys.executable}" ')
        return subprocess.run(
            ["bash", "-c", run], cwd=self.repo, text=True, capture_output=True, timeout=120,
            env=self.env | {
                "BASE_SHA": base or self.base, "HEAD_SHA": head, "RUNNER_TEMP": str(self.temp),
                "LABELS_JSON": json.dumps(labels),
            },
        )

    def test_root_step_checks_both_real_scopes_and_file_ratchet(self):
        for i in range(3):
            self.write(f"file{i}.rs", lines(350, f"small{i}"))
        head = self.commit("small commit, above old 400 budget")
        result = self.run_step(head, [])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.write("oversized.rs", lines(400, "new file"))
        bad = self.commit("oversized source")
        result = self.run_step(bad, ["judge-required"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("physical source lines", result.stdout)

    def test_candidate_checker_does_not_replace_actual_base_and_label_is_exact(self):
        self.write(CHECKER, 'print("CANDIDATE CHECKER EXECUTED")\n')
        head = self.commit("checker edit")
        for labels in ([], ["other"], ["other,judge-required,more"]):
            result = self.run_step(head, labels)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("needs the judge-required label", result.stdout)
        accepted = self.run_step(head, ["judge-required"])
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.assertNotIn("CANDIDATE CHECKER EXECUTED", accepted.stdout)
        # Same exact commit, after an unlabeled event: prior positive cannot
        # authorize the newly unlabelled state.
        result = self.run_step(head, [])
        self.assertNotEqual(result.returncode, 0)
        for i in range(7):
            self.write(f"big{i}.rs", lines(350, f"large{i}"))
        big = self.commit("oversized commit")
        result = self.run_step(big, ["judge-required"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("commit limit <2000", result.stdout)
        self.assertNotIn("CANDIDATE CHECKER EXECUTED", result.stdout)

    def test_empty_and_bad_event_identity_fail_closed(self):
        self.write("tiny.rs", lines(2, "tiny"))
        head = self.commit("tiny")
        for bad_base in ("f" * 40, "HEAD"):
            result = self.run_step(head, [], base=bad_base)
            self.assertNotEqual(result.returncode, 0)
        result = self.run_step(head, {"label": "judge-required"})
        self.assertNotEqual(result.returncode, 0)
        # Git accepts and peels annotated tags in a ^{commit} expression.
        # GitHub's base/head SHA identifies the commit object itself.
        for tag, sha in (("tag-base", self.base), ("tag-head", head)):
            self.git("tag", "-a", "-m", tag, tag, sha)
            tag_sha = self.git("rev-parse", tag)
            self.assertNotEqual(tag_sha, sha)
            self.assertEqual(self.git("cat-file", "-t", tag_sha), "tag")
            self.assertEqual(self.git("rev-parse", f"{tag_sha}^{{commit}}"), sha)
            if tag == "tag-base":
                result = self.run_step(head, [], base=tag_sha)
            else:
                result = self.run_step(tag_sha, [])
            self.assertNotEqual(result.returncode, 0)

    def test_large_pr_is_advisory_when_each_commit_and_file_is_bounded(self):
        for i in range(6):
            for j in range(5):
                self.write(f"part{i}-{j}.rs", lines(350, f"part{i}-{j}"))
            head = self.commit(f"bounded slice {i}")
        result = self.run_step(head, [])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ADVISORY", result.stdout)
        self.assertIn("review target <10000", result.stdout)


if __name__ == "__main__":
    unittest.main()
