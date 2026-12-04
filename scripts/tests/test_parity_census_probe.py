"""Runtime-census probe tests.

The probe runs against a synthetic package in a temporary directory, so no
framework wheel is needed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1] / "parity" / "census" / "probe.py"


class ProbeTests(unittest.TestCase):
    def test_probe_walks_lazy_submodules_aliases_and_classes(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "fakefw"
            (package / "lazy").mkdir(parents=True)
            (package / "tests").mkdir()
            (package / "__init__.py").write_text(textwrap.dedent("""
                import types as _types
                from fakefw import core
                from fakefw.core import Base as Alias
                core_again = core
                __all__ = ["Base", "policies"]
                Base = core.Base
                policies = _types.SimpleNamespace(save_all=1)
                print("noise on stdout")
            """))
            (package / "core.py").write_text(textwrap.dedent("""
                class Base(tuple):
                    class Nested:
                        depth = 1
                    def own(self):
                        return self
                def helper():
                    return 1
            """))
            (package / "lazy" / "__init__.py").write_text("value = 2\n")
            (package / "tests" / "__init__.py").write_text("raise RuntimeError('test suites are skipped')\n")
            (package / "broken_test.py").write_text("raise RuntimeError('never imported')\n")
            environment = dict(os.environ, PYTHONPATH=tmp)
            run = subprocess.run([sys.executable, str(PROBE), "fakefw", "--import-submodules"],
                                 cwd=tmp, env=environment, capture_output=True, text=True,
                                 timeout=60, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("noise on stdout", run.stderr)
        data = json.loads(run.stdout)
        rows, aliases = dict(data["rows"]), dict(data["aliases"])
        self.assertEqual(rows["fakefw.core"], "module")
        self.assertEqual(rows["fakefw.lazy"], "module")
        self.assertEqual(rows["fakefw.lazy.value"], "data")
        self.assertEqual(rows["fakefw.core_again"], "module-alias")
        self.assertEqual(aliases["fakefw.core_again"], "fakefw.core")
        self.assertEqual(rows["fakefw.Alias.own"], "member")
        self.assertEqual(rows["fakefw.Alias.count"], "inherited")
        self.assertEqual(rows["fakefw.Alias.Nested.depth"], "member")
        self.assertEqual(aliases["fakefw.Base"], "fakefw.Alias")
        self.assertEqual(rows["fakefw.policies.save_all"], "member")
        self.assertNotIn("fakefw.tests", rows)
        self.assertEqual(data["errors"], [])



if __name__ == "__main__":
    unittest.main()
