"""Unit tests for scripts/atlas-lock-duplicates.py (run: python -m unittest)."""

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


def _load_module():
    import sys

    path = Path(__file__).resolve().parents[1] / "atlas-lock-duplicates.py"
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

    def test_valid_toml_can_reorder_fields(self) -> None:
        self.assertEqual(
            parse_lockfile("[[package]]\nversion = '1.0.0'\nname = 'serde'\n"),
            {"serde": {"1.0.0"}},
        )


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
        rows = find_duplicates(parse_lockfile(SAMPLE_LOCK))
        payload = json.loads(render_json(rows))
        self.assertEqual(len(payload["duplicates"]), 2)
        self.assertEqual(payload["duplicates"][0]["name"], "rand")


class StackTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def member(self, name: str, text: str | None, *, registered: bool = True) -> None:
        if registered:
            with (self.root / ".gitmodules").open("a", encoding="utf-8") as modules:
                modules.write(f'[submodule "{name}"]\n\tpath = repos/{name}\n')
        if text is not None:
            lock = self.root / "repos" / name / "Cargo.lock"
            lock.parent.mkdir(parents=True)
            lock.write_text(text, encoding="utf-8")

    def test_stack_keeps_version_source_and_member_together(self) -> None:
        local = '[[package]]\nname = "serde"\nversion = "1.0.0"\n'
        source = "registry+https://github.com/rust-lang/crates.io-index"
        registry = f'source = "{source}"\n'
        newer = local.replace("1.0.0", "1.1.0")
        self.member("alpha", (local + registry) * 2)
        self.member("beta", local + newer)
        self.member("gamma", newer + registry)
        self.member("absent", None)
        self.member("unregistered", newer.replace("1.1.0", "2.0.0"), registered=False)

        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main([
                "--stack", "--atlas-root", str(self.root), "--json", "--fail-on-duplicates",
            ])
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(output.getvalue()), {
            "members_audited": ["alpha", "beta", "gamma"],
            "members_skipped": ["absent"],
            "errors": [],
            "duplicates": [{
                "name": "serde",
                "pins": [
                    {"version": "1.0.0", "source": None, "members": ["beta"]},
                    {"version": "1.0.0", "source": source, "members": ["alpha"]},
                    {"version": "1.1.0", "source": None, "members": ["beta"]},
                    {"version": "1.1.0", "source": source, "members": ["gamma"]},
                ],
            }],
        })

    def test_bad_lock_cannot_supply_partial_rows(self) -> None:
        self.member("alpha", SAMPLE_LOCK)
        self.member("broken", SAMPLE_LOCK.replace('"0.9.2"', '7'))
        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main([
                "--stack", "--atlas-root", str(self.root), "--json", "--fail-on-duplicates",
            ])
        self.assertEqual(code, 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["members_audited"], ["alpha"])
        self.assertIn("broken:", result["errors"][0])
        self.assertEqual(result["duplicates"][0]["pins"][1]["members"], ["alpha"])

    def test_same_version_from_two_sources_is_clean(self) -> None:
        lock = '[[package]]\nname = "serde"\nversion = "1.0.0"\n'
        self.member("alpha", lock)
        self.member("beta", lock + 'source = "git+https://example.invalid/serde"\n')
        self.assertEqual(_mod.audit_stack(self.root)["duplicates"], [])

    def test_entirely_unavailable_stack_is_an_error(self) -> None:
        self.member("alpha", None)
        result = _mod.audit_stack(self.root)
        self.assertEqual(result["members_skipped"], ["alpha"])
        self.assertTrue(result["errors"])

    def test_first_party_only_filters_out_third_party_crates(self) -> None:
        self.member(
            "alpha",
            '[[package]]\nname = "alpha-core"\nversion = "0.1.0"\n'
            '[[package]]\nname = "serde"\nversion = "1.0.0"\n'
            '[[package]]\nname = "serde"\nversion = "1.0.1"\n',
        )
        (self.root / "repos" / "alpha" / "Cargo.toml").write_text(
            '[package]\nname = "alpha-core"\nversion = "0.2.0"\n', encoding="utf-8"
        )
        self.member(
            "beta",
            '[[package]]\nname = "alpha-core"\nversion = "0.2.0"\n',
        )
        result = _mod.audit_stack(self.root, first_party_only=True)
        self.assertEqual([row["name"] for row in result["duplicates"]], ["alpha-core"])

    def test_stack_baseline_allows_recorded_versions_and_fails_new_ones(self) -> None:
        self.member(
            "alpha",
            '[[package]]\nname = "alpha-core"\nversion = "0.1.0"\n',
        )
        self.member(
            "beta",
            '[[package]]\nname = "alpha-core"\nversion = "0.2.0"\n',
        )
        baseline_path = self.root / "dups-baseline.json"
        baseline_path.write_text(
            json.dumps({"crates": {"alpha-core": ["0.1.0", "0.2.0"], "resolved": ["1.0.0", "2.0.0"]}}),
            encoding="utf-8",
        )
        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main([
                "--stack", "--atlas-root", str(self.root),
                "--baseline", str(baseline_path), "--json", "--fail-on-duplicates",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["duplicates"], [])

        # Adding a third unbaselined version fails with exit 2.
        self.member(
            "gamma",
            '[[package]]\nname = "alpha-core"\nversion = "0.3.0"\n',
        )
        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main([
                "--stack", "--atlas-root", str(self.root),
                "--baseline", str(baseline_path), "--json", "--fail-on-duplicates",
            ])
        self.assertEqual(code, 2)
        self.assertEqual([row["name"] for row in json.loads(output.getvalue())["duplicates"]], ["alpha-core"])


if __name__ == "__main__":
    unittest.main()
