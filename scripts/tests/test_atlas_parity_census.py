"""Runtime-census join tests.

Small fixtures exercise the encoding, alias resolution and classification
that the parity gate uses to join a census with a frozen inventory. The
committed census files are rechecked through the same join.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import atlas_parity as parity
from atlas_parity_census import (decode, encode, inventory_symbols, join, resolve, summary,
                                 validate_census)
from atlas_parity_schema import ParityError


class JoinTests(unittest.TestCase):
    ROWS = {
        "jax": "module", "jax.numpy": "module", "jax.numpy.add": "callable",
        "jax.Array": "class", "jax.Array.T": "member", "jax.Array.count": "inherited",
        "jax.np": "module-alias", "jax.typing": "foreign-module",
        "jax.Alias": "class", "jax.extra": "callable",
    }
    ALIASES = {"jax.np": "jax.numpy", "jax.Alias": "jax.Array"}

    def test_encoding_round_trips(self):
        encoded = encode(self.ROWS, self.ALIASES)
        self.assertEqual(decode(json.loads(json.dumps(encoded)), "fixture"), (self.ROWS, self.ALIASES))

    def test_decode_rejects_dangling_alias_and_duplicate_rows(self):
        encoded = encode(self.ROWS, self.ALIASES)
        dangling = copy.deepcopy(encoded)
        dangling["aliases"].append(["jax.missing", "jax.nowhere"])
        with self.assertRaisesRegex(ParityError, "dangling"):
            decode(dangling, "fixture")
        duplicate = copy.deepcopy(encoded)
        duplicate["tree"]["jax"].append(duplicate["tree"]["jax"][0])
        with self.assertRaisesRegex(ParityError, "duplicate census row"):
            decode(duplicate, "fixture")

    def test_resolve_follows_module_and_class_aliases(self):
        self.assertEqual(resolve("jax.np.add", self.ROWS, self.ALIASES), "jax.numpy.add")
        self.assertEqual(resolve("jax.Alias.T", self.ROWS, self.ALIASES), "jax.Array.T")
        self.assertIsNone(resolve("jax.np.missing", self.ROWS, self.ALIASES))

    def test_resolve_terminates_on_alias_cycles(self):
        rows = {"jax": "module", "jax.a": "module-alias", "jax.b": "module-alias"}
        self.assertIsNone(resolve("jax.a.x", rows, {"jax.a": "jax.b", "jax.b": "jax.a"}))

    def test_join_classifies_every_inventory_symbol(self):
        symbols = {"jax.np.add", "jax.Alias.T", "jax.Array._private", "jax.gone", "NPY_C_MACRO",
                   "jax.typing", "jax.typing.ArrayLike"}
        result = join("jax", symbols, self.ROWS, self.ALIASES)
        self.assertEqual((result["present"], result["foreign"], result["outside_rule"], result["absent"]),
                         (2, 2, 1, 1))
        self.assertEqual(result["inventory_non_python_symbols"], 1)
        self.assertEqual(result["absent_symbols"], ["jax.gone"])
        # Foreign modules, aliases and foreign-inherited members are never gap candidates.
        self.assertEqual(result["runtime_only_paths"], ["jax", "jax.Array", "jax.extra", "jax.numpy"])
        self.assertNotIn("absent_symbols", summary(result))

    def test_documented_alias_spelling_covers_its_canonical_object(self):
        result = join("jax", {"jax.Alias"}, self.ROWS, self.ALIASES)
        self.assertEqual(result["present"], 1)
        self.assertNotIn("jax.Array", result["runtime_only_paths"])



class CommittedCensusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = parity._read_program(parity.DEFAULT)
        from atlas_parity_references import references
        cls.refs, _ = references(parity.DEFAULT, cls.program["reference_snapshots"])

    def test_committed_census_join_matches_index(self):
        report, inputs = validate_census(parity.DEFAULT, self.program["files"]["runtime_census"],
                                         self.program, self.refs)
        residual = report.pop("scope_residual")
        self.assertLessEqual({"numpy:default", "jax:default", "pytorch:default", "tensorflow:default"},
                             set(report))
        symbols = inventory_symbols(self.refs)
        for name, row in report.items():
            framework = name.partition(":")[0]
            accounted = row["present"] + row["foreign"] + row["outside_rule"] + row["absent"]
            self.assertEqual(accounted, row["inventory_python_symbols"], name)
            self.assertLessEqual(row["inventory_python_symbols"], len(symbols[framework]))
            self.assertLessEqual(residual[framework]["absent"], row["absent"], name)
            if name.endswith(":default"):
                self.assertEqual(residual[framework]["absent"] + residual[framework]["duplicate_route_only"],
                                 row["absent"], name)
        self.assertEqual(len(inputs), len(report) + 1)

    def _copy(self, tmp: Path) -> Path:
        census = Path(tmp) / "reference" / "census"
        census.mkdir(parents=True)
        for path in (parity.DEFAULT / "reference" / "census").iterdir():
            (census / path.name).write_bytes(path.read_bytes())
        return census

    def test_hash_and_summary_drift_are_rejected(self):
        relative = self.program["files"]["runtime_census"]
        with tempfile.TemporaryDirectory() as tmp:
            census = self._copy(tmp)
            index = json.loads((census / "index.json").read_text())
            residual = copy.deepcopy(index)
            residual["scope_residual"]["numpy"]["absent"] += 1
            (census / "index.json").write_text(json.dumps(residual))
            with self.assertRaisesRegex(ParityError, "residual drift"):
                validate_census(Path(tmp), relative, self.program, self.refs)
            index["censuses"][0]["summary"]["absent"] += 1
            (census / "index.json").write_text(json.dumps(index))
            with self.assertRaisesRegex(ParityError, "summary drift"):
                validate_census(Path(tmp), relative, self.program, self.refs)
            index["censuses"][0]["sha256"] = "0" * 64
            (census / "index.json").write_text(json.dumps(index))
            with self.assertRaisesRegex(ParityError, "hash drift"):
                validate_census(Path(tmp), relative, self.program, self.refs)

    def test_census_cannot_close_surface_or_change_release(self):
        relative = self.program["files"]["runtime_census"]
        with tempfile.TemporaryDirectory() as tmp:
            census = self._copy(tmp)
            index = json.loads((census / "index.json").read_text())
            closing = dict(index, public_surface_complete=True)
            (census / "index.json").write_text(json.dumps(closing))
            with self.assertRaisesRegex(ParityError, "cannot close"):
                validate_census(Path(tmp), relative, self.program, self.refs)
            row = index["censuses"][0]
            document = json.loads((census / Path(row["path"]).name).read_text())
            document["probe"]["distributions"][document["probe"]["primary_distribution"]]["version"] = "0.0.0"
            data = json.dumps(document).encode()
            (census / Path(row["path"]).name).write_bytes(data)
            row["sha256"] = hashlib.sha256(data).hexdigest()
            (census / "index.json").write_text(json.dumps(index))
            with self.assertRaisesRegex(ParityError, "not the frozen release"):
                validate_census(Path(tmp), relative, self.program, self.refs)

    def test_inspector_lists_absent_symbols(self):
        run = subprocess.run([sys.executable, str(Path(parity.__file__).with_name("atlas-parity-census.py")),
                              "jax", "absent"], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        report, _ = validate_census(parity.DEFAULT, self.program["files"]["runtime_census"],
                                    self.program, self.refs)
        self.assertEqual(len(run.stdout.splitlines()), report["jax:default"]["absent"])
        every = subprocess.run([sys.executable, str(Path(parity.__file__).with_name("atlas-parity-census.py")),
                                "tensorflow", "absent", "--configuration", "every"],
                               capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(every.returncode, 0, every.stderr)
        self.assertEqual(len(every.stdout.splitlines()),
                         report["scope_residual"]["tensorflow"]["absent"])


if __name__ == "__main__":
    unittest.main()
