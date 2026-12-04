"""Unit tests for scripts/atlas-lock-duplicates.py (run: python -m unittest)."""

import importlib.util
import unittest
from pathlib import Path


def _load_module():
    import sys

    path = Path(__file__).resolve().parent / "atlas-lock-duplicates.py"
    spec = importlib.util.spec_from_file_location("atlas_lock_duplicates", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_mod = _load_module()
DuplicateRow = _mod.DuplicateRow
find_duplicates = _mod.find_duplicates
parse_lockfile = _mod.parse_lockfile
render_json = _mod.render_json
render_text = _mod.render_text


SAMPLE_LOCK = """\
[[package]]
name = "serde"
version = "1.0.219"

[[package]]
name = "rand"
version = "0.8.5"

[[package]]
name = "rand"
version = "0.9.2"

[[package]]
name = "rand_core"
version = "0.6.4"

[[package]]
name = "rand_core"
version = "0.9.3"
"""


class ParseTests(unittest.TestCase):
    def test_collects_versions_per_name(self) -> None:
        pinned = parse_lockfile(SAMPLE_LOCK)
        self.assertEqual(pinned["serde"], {"1.0.219"})
        self.assertEqual(pinned["rand"], {"0.8.5", "0.9.2"})

    def test_empty_lock_parses_clean(self) -> None:
        self.assertEqual(parse_lockfile(""), {})


class FindTests(unittest.TestCase):
    def test_reports_only_multi_version_crates(self) -> None:
        rows = find_duplicates(parse_lockfile(SAMPLE_LOCK))
        self.assertEqual(
            rows,
            [
                DuplicateRow(name="rand", versions=("0.8.5", "0.9.2")),
                DuplicateRow(name="rand_core", versions=("0.6.4", "0.9.3")),
            ],
        )

    def test_clean_lock_has_no_rows(self) -> None:
        pinned = parse_lockfile('[[package]]\nname = "serde"\nversion = "1.0.219"\n')
        self.assertEqual(find_duplicates(pinned), [])


class RenderTests(unittest.TestCase):
    def test_text_lists_every_row(self) -> None:
        rows = find_duplicates(parse_lockfile(SAMPLE_LOCK))
        text = render_text(rows)
        self.assertIn("2 duplicate crate(s)", text)
        self.assertIn("rand", text)
        self.assertIn("0.8.5, 0.9.2", text)

    def test_text_clean_message(self) -> None:
        self.assertEqual(render_text([]), "no duplicate crate versions")

    def test_json_round_trip(self) -> None:
        import json

        rows = find_duplicates(parse_lockfile(SAMPLE_LOCK))
        payload = json.loads(render_json(rows))
        self.assertEqual(len(payload["duplicates"]), 2)
        self.assertEqual(payload["duplicates"][0]["name"], "rand")


if __name__ == "__main__":
    unittest.main()
