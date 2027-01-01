"""Source-only controls for the hosted fixture qualification, never Cargo execution."""
from pathlib import Path
import subprocess
import os
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import atlas_receipt_native_qualification as tool


class Fixture(unittest.TestCase):
    def test_qualification_wiring_is_mandatory_bounded_and_member_free(self):
        path = ROOT / ".github/workflows/python-tests.yml"
        workflows = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(workflows["permissions"], {"contents": "read"})
        native = workflows["jobs"]["receipt-checkout-native"]
        self.assertEqual(native["strategy"], {"fail-fast": "false",
                         "matrix": {"os": ["ubuntu-latest", "macos-latest", "windows-latest"]}})
        self.assertEqual(native["runs-on"], "${{ matrix.os }}")
        self.assertEqual(native["timeout-minutes"], "10")
        self.assertEqual(native["env"], {"RUSTUP_TOOLCHAIN": tool.TOOLCHAIN,
                         "CARGO_NET_OFFLINE": "true", "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(native["steps"][0]["with"], {
            "persist-credentials": "false", "submodules": "false", "lfs": "false",
        })
        self.assertEqual(native["steps"][-1]["run"], "python -B scripts/atlas_receipt_native_qualification.py")
        for item in (native, *native["steps"]):
            self.assertNotIn("if", item)
            self.assertNotIn("continue-on-error", item)
        aggregate = workflows["jobs"]["receipt-checkout-complete"]
        self.assertEqual(aggregate["if"], "always()")
        self.assertEqual(aggregate["needs"], "receipt-checkout-native")
        self.assertNotIn("continue-on-error", aggregate)
        step = aggregate["steps"][0]
        for status in ("success", "failure", "cancelled", "skipped", ""):
            result = subprocess.run(["bash", "-c", step["run"]], env={"NATIVE_RESULT": status},
                                    check=False, capture_output=True, timeout=5)
            self.assertEqual(result.returncode == 0, status == "success")

    def test_empty_partial_skipped_and_failed_discovery_cannot_pass(self):
        class Cases(unittest.TestCase):
            def test_pass(self):
                pass

            @unittest.skip("synthetic omission")
            def test_skip(self):
                pass

            def test_fail(self):
                self.fail("synthetic regression")

        suite = unittest.TestSuite(Cases("test_pass") for _ in range(tool.MIN_TESTS - 1))
        with self.assertRaisesRegex(SystemExit, "incomplete"):
            tool.require_suite(suite)
        for case in ("test_skip", "test_fail"):
            suite = unittest.TestSuite([Cases(case)] + [Cases("test_pass") for _ in range(tool.MIN_TESTS - 1)])
            with patch("sys.stderr"), self.assertRaisesRegex(SystemExit, "incomplete"):
                tool.require_suite(suite)
        suite = unittest.TestSuite(Cases("test_pass") for _ in range(tool.MIN_TESTS))
        with patch("sys.stderr"):
            tool.require_suite(suite)

    def test_discovery_contains_exact_real_fixture_count(self):
        suite = unittest.defaultTestLoader.discover(
            str(ROOT / "scripts/native_tests"), pattern="test_atlas_release_checkout.py")
        self.assertEqual(suite.countTestCases(), tool.MIN_TESTS)
        # Existing fast/slow pytest partitions share testpaths=scripts/tests.
        # Dedicated real Cargo fixtures are outside that tree, not skipped.
        self.assertIn("testpaths = scripts/tests", (ROOT / "pytest.ini").read_text())
        self.assertFalse((ROOT / "scripts/tests/test_atlas_release_checkout.py").exists())

    def test_native_fixture_does_not_leak_forbidden_git_config_into_strict_checkout(self):
        from scripts.native_tests import test_atlas_release_checkout as native
        # Exercise the real isolated Git fixture and actual unmodified strict
        # provider before its Cargo setup. No Cargo subprocess is involved.
        case = native.Checkout()
        with patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/synthetic-global",
                                     "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "1",
                                     "GIT_CONFIG_KEY_0": "core.hooksPath",
                                     "GIT_CONFIG_VALUE_0": "/synthetic-hooks"}):
            try:
                case.prepare_repository()
                self.assertFalse(any(key.startswith("GIT_") for key in os.environ))
                self.assertEqual(case.run_git("config", "--local", "core.hooksPath"),
                                 str(case.root.parent / "empty-hooks"))
                (case.root / "Cargo.lock").write_bytes(b"version = 4\n")
                current = case.commit()
                native.tool.ensure_checkout(case.root, "ryancinsight/fixture", current)
                # The guard must continue rejecting precisely these overrides
                # if introduced into the actual qualification process.
                with patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/synthetic-global"}):
                    with self.assertRaisesRegex(ValueError, "exact independent Git"):
                        native.tool.ensure_checkout(case.root, "ryancinsight/fixture", current)
            finally:
                case.doCleanups()

    def test_outer_process_tree_deadline_and_status_are_preserved(self):
        # Other pytest modules may reload the module with the same Enum
        # names. Compare the exact enum used by the callable, not a second
        # independently loaded process_tree module.
        self.assertEqual(tool.SUITE_DEADLINE_SECONDS + tool.process_tree.PROCESS_TREE_CLEANUP_SECONDS, 310)
        for status in (0, 3):
            with patch.object(sys, "argv", ["qualification"]), \
                    patch.dict(sys.modules, {"process_tree": SimpleNamespace(OutputMode=object())}), \
                    patch.object(tool.process_tree, "run", return_value=SimpleNamespace(returncode=status)) as run:
                with self.assertRaises(SystemExit) as raised:
                    tool.main()
                self.assertEqual(raised.exception.code, status)
                args, options = run.call_args
                self.assertEqual(args[0][-1], "--fixtures")
                self.assertEqual(options, {"timeout": 300, "output_mode": tool.process_tree.OutputMode.INHERIT})


if __name__ == "__main__":
    unittest.main()
