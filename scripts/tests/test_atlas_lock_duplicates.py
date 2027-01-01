"""Unit tests for scripts/atlas-lock-duplicates.py (run: python -m unittest)."""

import importlib.util
import io
import itertools
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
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

    def test_mask_matches_exhaustive_member_counts(self) -> None:
        # All assignments of three distinct pins to four members.
        for masks in itertools.product(range(16), repeat=3):
            expected = sum(
                bit for bit in (1, 2, 4, 8)
                if sum(bool(bit & pin) for pin in masks) >= 2
            )
            self.assertEqual(_mod._colliding_members(iter(masks)), expected, masks)

    def test_one_version_from_two_sources_is_a_local_collision(self) -> None:
        record = '[[package]]\nname = "engine"\nversion = "1.0.0"\n'
        self.member("alpha", record + record + 'source = "git+https://example.org/engine#abc"\n')
        self.assertEqual(_mod.audit_stack(self.root)["duplicates"], [])
        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main(["--stack", "--within-member", "--atlas-root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("1.0.0 [<workspace>] <- alpha", output.getvalue())
        self.assertIn("1.0.0 [git+https://example.org/engine#abc] <- alpha", output.getvalue())

    def test_within_member_reports_only_colliding_identities(self) -> None:
        local = '[[package]]\nname = "engine"\nversion = "1.0.0"\n'
        registry = local + 'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        git = local + 'source = "git+https://example.org/engine#abc"\n'
        newer = local.replace("1.0.0", "1.1.0")
        self.member("alpha", git + registry)
        self.member("beta", registry + newer)
        self.member("gamma", local + git + newer)
        self.member("single", registry * 2)
        self.member("different", local.replace("1.0.0", "2.0.0"))
        self.member("missing", None)
        self.member("unregistered", local + registry, registered=False)
        # Exercise membership masks beyond one machine word.
        for index in range(65):
            self.member(f"single-{index}", git)
        self.member("zeta", git + local)
        output = io.StringIO()
        with redirect_stdout(output):
            code = _mod.main([
                "--stack", "--within-member", "--atlas-root", str(self.root),
                "--json", "--fail-on-duplicates",
            ])
        self.assertEqual(code, 2)
        report = json.loads(output.getvalue())
        self.assertEqual(report["members_skipped"], ["missing"])
        self.assertEqual(report["duplicates"], [{
            "name": "engine",
            "pins": [
                {"version": "1.0.0", "source": None, "members": ["gamma", "zeta"]},
                {"version": "1.0.0", "source": "git+https://example.org/engine#abc",
                 "members": ["alpha", "gamma", "zeta"]},
                {"version": "1.0.0", "source": "registry+https://github.com/rust-lang/crates.io-index",
                 "members": ["alpha", "beta"]},
                {"version": "1.1.0", "source": None, "members": ["beta", "gamma"]},
            ],
        }])

    def test_within_member_excludes_cross_workspace_differences(self) -> None:
        record = '[[package]]\nname = "engine"\nversion = "1.0.0"\n'
        self.member("alpha", record)
        self.member("beta", record.replace("1.0.0", "2.0.0"))
        args = ["--stack", "--within-member", "--atlas-root", str(self.root)]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(_mod.main([*args, "--fail-on-duplicates"]), 0)
        self.assertIn("no duplicate crate identities", output.getvalue())
        self.member("broken", record + '[[package]]\nname = "engine"\n')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(_mod.main(args), 1)

    def test_within_member_rejects_version_baselines_and_single_lock_mode(self) -> None:
        for args in (["--stack", "--baseline", "versions.json"], ["Cargo.lock"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as failure:
                    _mod.main(["--within-member", *args])
                self.assertEqual(failure.exception.code, 2)
                self.assertNotIn("unrecognized arguments", error.getvalue())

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

    def test_checkout_ancestor_does_not_hide_nested_packages(self) -> None:
        self.root = self.root / "worktrees" / "checkout"
        self.root.mkdir(parents=True)
        self.member("alpha", SAMPLE_LOCK)
        self.member("absent", None)
        owner = self.root / "repos" / "alpha"
        (owner / "Cargo.toml").write_text('[workspace]\nmembers = ["core"]')
        (owner / "core").mkdir()
        (owner / "core" / "Cargo.toml").write_text('[package]\nname = "rand"')
        (owner / "target").mkdir()
        (owner / "target" / "Cargo.toml").write_bytes(b"\xff")
        result = _mod.audit_stack(self.root, first_party_only=True)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["members_skipped"], ["absent"])
        self.assertEqual([row["name"] for row in result["duplicates"]], ["rand"])

    def test_incomplete_census_keeps_known_findings_and_fails(self) -> None:
        self.member("alpha", SAMPLE_LOCK)
        self.member("beta", SAMPLE_LOCK)
        (self.root / "repos/alpha/Cargo.toml").write_text('[package]\nname = "rand"')
        manifest = self.root / "repos/beta/Cargo.toml"
        nested = manifest.parent / "fixture"
        nested.mkdir()
        (nested / "Cargo.toml").write_text('[package]\nname = "fixture"')
        args = ["--atlas-root", str(self.root), "--first-party-only"]
        for content in (None, b"[broken", b"\xff", b"[package]\nname = 7", b""):
            if content is not None:
                manifest.write_bytes(content)
            with self.subTest(content=content), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(_mod.main([*args, "--stack", "--fail-on-duplicates", "--json"]), 1)
                data = json.loads(output.getvalue())
                self.assertIn("beta", data["errors"][0])
                self.assertEqual([row["name"] for row in data["duplicates"]], ["rand"])
            with redirect_stderr(io.StringIO()) as error:
                self.assertEqual(_mod.main([*args, str(manifest.with_name("Cargo.lock"))]), 1)
                self.assertIn("beta", error.getvalue())

    def test_empty_census_does_not_claim_success(self) -> None:
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(_mod.main(["--stack", "--atlas-root", str(self.root),
                                        "--first-party-only"]), 1)
        self.assertNotIn("no duplicate", output.getvalue())
        self.assertIn("error:", output.getvalue())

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
        (self.root / "repos/beta/Cargo.toml").write_text('[package]\nname = "beta"')
        result = _mod.audit_stack(self.root, first_party_only=True)
        self.assertEqual(result["errors"], [])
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
