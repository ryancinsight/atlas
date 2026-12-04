"""Runtime-census join tests.

Small fixtures exercise the encoding, alias resolution and classification
that the parity gate uses to join a census with a frozen inventory.
"""

from __future__ import annotations

import copy
import json
import unittest

from atlas_parity_census import decode, encode, join, resolve, summary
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



if __name__ == "__main__":
    unittest.main()
