"""Structural coverage for the Atlas conformance aggregate."""

from __future__ import annotations

from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
CONFORMANCE_PATH = ROOT / ".github/workflows/atlas-conformance.yml"
PYTHON_TESTS_PATH = ROOT / ".github/workflows/python-tests.yml"


def workflow(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


class AtlasWorkflowGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conformance_text = CONFORMANCE_PATH.read_text(encoding="utf-8")
        self.python_text = PYTHON_TESTS_PATH.read_text(encoding="utf-8")
        self.conformance = workflow(CONFORMANCE_PATH)
        self.python_tests = workflow(PYTHON_TESTS_PATH)

    def test_python_suite_has_one_parameterless_execution_owner(self) -> None:
        self.assertEqual(set(self.python_tests["on"]), {"workflow_call"})
        self.assertEqual(self.python_tests["on"]["workflow_call"], "")
        self.assertNotIn("concurrency", self.python_tests)
        conformance_runs = "\n".join(
            step.get("run", "")
            for job in self.conformance["jobs"].values()
            for step in job.get("steps", [])
        )
        self.assertNotIn("-m pytest", conformance_runs)
        self.assertEqual(self.python_text.count("output_mode=process_tree.OutputMode.INHERIT"), 2)

    def test_fast_and_slow_selectors_are_preserved_and_bounded(self) -> None:
        expected = {
            "pytest-fast": (
                'python - python -m pytest -v -p xdist.plugin -m "not slow" '
                "-n auto --maxprocesses=8 --max-worker-restart=0 --dist=worksteal"
            ),
            "pytest-slow": "python - python -m pytest -v -m slow",
        }
        jobs = self.python_tests["jobs"]
        self.assertEqual(set(jobs), set(expected) | {
            "windows-lock-protocol", "strict-checkout-native", "strict-checkout-complete",
            "receipt-checkout-native", "receipt-checkout-complete",
        })
        for job_name, command in expected.items():
            with self.subTest(job=job_name):
                step_name = "Run pytest (fast)" if job_name == "pytest-fast" else "Run pytest (slow)"
                step = next(item for item in jobs[job_name]["steps"] if item["name"] == step_name)
                self.assertIn(command, step["run"])
                self.assertIn("timeout=600", step["run"])
                self.assertIn("output_mode=process_tree.OutputMode.INHERIT", step["run"])
                self.assertIn("raise SystemExit(result.returncode)", step["run"])
                self.assertNotIn("buffer.write", step["run"])
        self.assertEqual(jobs["pytest-fast"]["timeout-minutes"], "10")
        self.assertEqual(jobs["pytest-slow"]["timeout-minutes"], "15")
        setup = next(
            step for step in jobs["pytest-slow"]["steps"]
            if step["name"] == "Setup recorded consumer toolchain"
        )
        self.assertIn(
            'rustup target add --toolchain "$channel" wasm32-unknown-unknown',
            setup["run"],
        )

    def test_windows_lock_protocol_is_native_bounded_and_required(self) -> None:
        job = self.python_tests["jobs"]["windows-lock-protocol"]
        self.assertEqual(job["runs-on"], "windows-latest")
        self.assertEqual(job["timeout-minutes"], "5")
        self.assertEqual(self.python_tests["permissions"], {"contents": "read"})
        self.assertNotIn("permissions", job)
        self.assertNotIn("if", job)
        self.assertNotIn("continue-on-error", job)
        for step in job["steps"]:
            self.assertNotIn("continue-on-error", step)
            self.assertNotIn("if", step)
        setup = next(step for step in job["steps"] if step["name"] == "Setup native Python 3.11")
        self.assertEqual(setup["with"]["python-version"], "3.11")
        select = next(step for step in job["steps"] if step["name"] == "Select Git Bash for fixture subprocesses")
        self.assertEqual(select["shell"], "pwsh")
        self.assertIn('Resolve-Path "$env:ProgramFiles/Git/bin/bash.exe" -ErrorAction Stop', select["run"])
        self.assertIn('"ATLAS_TEST_BASH=$bash"', select["run"])
        self.assertIn('$env:GITHUB_ENV', select["run"])
        execute = next(step for step in job["steps"] if step["name"] == "Exercise native Python and Git Bash lock fixtures")
        self.assertEqual(execute["shell"], "bash")
        lines = execute["run"].strip().splitlines()
        self.assertIn('assert os.name == "nt"', lines[0])
        self.assertIn('os.environ["ATLAS_TEST_BASH"]', lines[0])
        self.assertIn('subprocess.run([str(bash), "--version"], check=True)', lines[0])
        # Both real suites must execute; neither a failed first suite nor an
        # unconditional successful exit may suppress the aggregate failure.
        self.assertEqual(lines[1:], [
            "status=0",
            "python -m unittest discover -s scripts/tests -p test_atlas_push_lock.py -v || status=1",
            "python -m unittest discover -s scripts/tests -p test_atlas_stale_reclaim.py -v || status=1",
            'exit "$status"',
        ])
        caller = self.conformance["jobs"]["script-tests"]
        self.assertEqual(caller["uses"], "./.github/workflows/python-tests.yml")
        self.assertEqual(caller["permissions"], {"contents": "read"})
        self.assertNotIn("continue-on-error", caller)
        result = self.conformance["jobs"]["conformance-result"]
        self.assertIn("script-tests", result["needs"])
        self.assertEqual(result["steps"][0]["env"]["SCRIPT_TESTS_RESULT"],
                         "${{ needs.script-tests.result }}")

    def test_strict_checkout_qualification_is_native_and_required(self) -> None:
        jobs = self.python_tests["jobs"]
        native = jobs["strict-checkout-native"]
        self.assertEqual(native["runs-on"], "${{ matrix.os }}")
        self.assertEqual(native["strategy"], {
            "fail-fast": "false",
            "matrix": {"os": ["ubuntu-latest", "macos-latest", "windows-latest"]},
        })
        self.assertEqual(native["timeout-minutes"], "5")
        for key in ("if", "continue-on-error", "permissions"):
            self.assertNotIn(key, native)
        for step in native["steps"]:
            self.assertNotIn("if", step)
            self.assertNotIn("continue-on-error", step)
        checkout, setup, execute = native["steps"]
        self.assertEqual(checkout["with"], {
            "persist-credentials": "false", "submodules": "false", "lfs": "false",
        })
        self.assertEqual(setup["with"]["python-version"], "3.11")
        self.assertEqual(execute["shell"], "bash")
        self.assertEqual(execute["env"].get("PYTHONDONTWRITEBYTECODE"), "1")
        for contract in (
            'sys.platform != platform[os.environ["RUNNER_OS"]]',
            'parent.is_relative_to(workspace) or workspace.is_relative_to(parent)',
            'pattern="test_strict_checkout.py"',
            'if count < 22:',
            'not result.wasSuccessful() or result.skipped or result.testsRun != count',
        ):
            self.assertIn(contract, execute["run"])

        complete = jobs["strict-checkout-complete"]
        self.assertEqual(complete["if"], "always()")
        self.assertEqual(complete["needs"], "strict-checkout-native")
        self.assertEqual(complete["timeout-minutes"], "1")
        self.assertNotIn("continue-on-error", complete)
        self.assertNotIn("permissions", complete)
        self.assertEqual(len(complete["steps"]), 1)
        step = complete["steps"][0]
        self.assertNotIn("if", step)
        self.assertNotIn("continue-on-error", step)
        self.assertEqual(step["env"], {
            "NATIVE_RESULT": "${{ needs.strict-checkout-native.result }}",
        })
        for result in ("success", "failure", "skipped", "cancelled", ""):
            with self.subTest(result=result):
                verdict = subprocess.run(
                    ["bash", "-c", step["run"]], env={"NATIVE_RESULT": result},
                    check=False, capture_output=True, timeout=5,
                )
                self.assertEqual(verdict.returncode == 0, result == "success")

    def test_conformance_calls_script_suite_once(self) -> None:
        jobs = self.conformance["jobs"]
        calls = [
            job for job in jobs.values()
            if job.get("uses") == "./.github/workflows/python-tests.yml"
        ]
        self.assertEqual(len(calls), 1)
        self.assertEqual(jobs["conformance-check"]["name"], "Debt-class inventory")
        self.assertEqual(jobs["conformance-check"]["timeout-minutes"], "10")

    def test_required_result_rejects_every_incomplete_verdict_and_draft(self) -> None:
        result = self.conformance["jobs"]["conformance-result"]
        self.assertEqual(
            result["name"],
            "Debt-class ratchet (counts non-increasing vs committed baseline)",
        )
        self.assertEqual(
            set(result["needs"]),
            {"workflow-lint", "conformance-check", "script-tests"},
        )
        self.assertIn("always()", result["if"])
        step = result["steps"][0]
        self.assertEqual(
            set(step["env"]),
            {
                "PULL_REQUEST_DRAFT",
                "WORKFLOW_LINT_RESULT",
                "CONFORMANCE_RESULT",
                "SCRIPT_TESTS_RESULT",
            },
        )
        self.assertIn('$PULL_REQUEST_DRAFT" = "true', step["run"])
        self.assertIn('$result" != "success', step["run"])

    def test_trigger_union_covers_scripts_without_filtering_pull_requests(self) -> None:
        triggers = self.conformance["on"]
        self.assertNotIn("paths", triggers["pull_request"])
        self.assertEqual(
            set(triggers["pull_request"]["types"]),
            {"opened", "synchronize", "reopened", "ready_for_review", "labeled", "unlabeled"},
        )
        push_paths = set(triggers["push"]["paths"])
        self.assertIn("scripts/**", push_paths)
        self.assertIn(".github/workflows/**", push_paths)
        self.assertIn(".github/actions/crate-release-identity/strict_checkout.py", push_paths)
        self.assertIn(".github/actions/crate-release-identity/test_strict_checkout.py", push_paths)
        self.assertEqual(set(triggers["schedule"][0]), {"cron"})

    def test_schedule_excludes_every_job_except_pin_drift(self) -> None:
        jobs = self.conformance["jobs"]
        for name in ("workflow-lint", "conformance-check", "script-tests", "conformance-result"):
            with self.subTest(job=name):
                self.assertIn("github.event_name != 'schedule'", jobs[name]["if"])
        self.assertNotIn("if", jobs["pin-drift"])
        for name in ("conformance-check", "script-tests"):
            self.assertIn("github.event.pull_request.draft == false", jobs[name]["if"])


if __name__ == "__main__":
    unittest.main()
