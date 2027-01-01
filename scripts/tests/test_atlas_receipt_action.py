"""The shared receipt action cannot grant a receipt when verification fails."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
ACTION = yaml.safe_load((ROOT / ".github/actions/verify-publication-receipt/action.yml").read_text())


class ReceiptAction(unittest.TestCase):
    def test_scoped_read_only_action(self):
        self.assertEqual(set(ACTION["inputs"]), {"package", "version", "ledger"})
        self.assertEqual(ACTION["outputs"]["verified"]["value"], "${{ steps.verify.outputs.verified }}")
        self.assertNotIn("CARGO_REGISTRY_TOKEN", str(ACTION))
        self.assertNotIn("cargo publish", str(ACTION))

    def test_failure_is_not_an_output(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            shim = root / "python3"
            output = root / "output"
            body = ACTION["runs"]["steps"][0]["run"]
            env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"],
                       GITHUB_ACTION_PATH=str(root), GITHUB_WORKSPACE=str(root),
                       GITHUB_REPOSITORY="ryancinsight/fixture", GITHUB_SHA="a" * 40,
                       PACKAGE="fixture", VERSION="0.2.1", LEDGER="receipt.json",
                       GITHUB_OUTPUT=str(output))
            for status in (1, 0):
                output.unlink(missing_ok=True)
                shim.write_text(f"#!/bin/sh\nexit {status}\n")
                shim.chmod(0o755)
                result = subprocess.run(["bash", "-ec", body], env=env, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, status)
                if status:
                    self.assertFalse(output.exists())
                else:
                    self.assertEqual(output.read_text(), "verified=fixture@0.2.1:" + "a" * 40 + "\n")


if __name__ == "__main__":
    unittest.main()
