"""Cross-crate re-exports that cargo-semver-checks reports as removed (Moirai 0.12.1)."""

from __future__ import annotations

import copy
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import atlas_semver_pr
import atlas_semver_registry
from atlas_semver_reexports import Unaccepted, _hidden, parse_report
from atlas_semver_reexports import review as review_with

# Captured from cargo-semver-checks on moirai-async 0.12.0 -> 0.12.1 (Moirai a5df02e6).
DESCRIPTION = """
Description:
A publicly-visible {0} cannot be imported by its prior path. A `pub use` may have been removed, or the {0} itself may have been renamed or removed entirely.
        ref: https://doc.rust-lang.org/cargo/reference/semver.html#item-remove
       impl: https://github.com/obi1kenobi/cargo-semver-checks/tree/v0.51.0/src/lints/{0}_missing.ron

Failed in:
"""
FUNCTIONS = ("\n--- failure function_missing: pub fn removed or renamed ---\n"
             + DESCRIPTION.format("function")
             + "  function moirai_async::sync::oneshot::channel, previously in file src/sync/oneshot.rs:170\n"
             "  function moirai_async::sync::oneshot_channel, previously in file src/sync/oneshot.rs:170\n")
STRUCTS = ("\n--- failure struct_missing: pub struct removed or renamed ---\n"
           + DESCRIPTION.format("struct")
           + "  struct moirai_async::sync::oneshot::RecvFuture, previously in file src/sync/oneshot.rs:148\n"
           "  struct moirai_async::sync::oneshot::Sender, previously in file src/sync/oneshot.rs:24\n"
           "  struct moirai_async::sync::OneshotSender, previously in file src/sync/oneshot.rs:24\n"
           "  struct moirai_async::sync::oneshot::Receiver, previously in file src/sync/oneshot.rs:80\n"
           "  struct moirai_async::sync::OneshotReceiver, previously in file src/sync/oneshot.rs:80\n")
METHOD = ("\n--- failure inherent_method_missing: pub method removed or renamed ---\n"
          "\nDescription:\nA publicly-visible method or associated fn is no longer available.\n\n"
          "Failed in:\n  Sender::send, previously in file src/sync/oneshot.rs:40\n")


# moirai-async's workspace: the library crate names its members define.
LIBRARIES = frozenset({"moirai_async", "moirai_utils", "moirai_core"})
# The candidate's rustdoc target directory, where its siblings were compiled.
BUILD = "/atlas-build/target"
SYSROOT = "/toolchains/nightly/lib/rustlib/x86_64-unknown-linux-gnu/lib"


def review(stdout, stderr, tree, libraries=LIBRARIES, build=BUILD):
    return review_with(stdout, stderr, tree, libraries, Path(build))


def placed(tree: dict, build) -> str:
    """Serialize a fixture whose sibling crates were compiled under `build`."""
    return json.dumps(tree).replace(BUILD, str(build))


def summary(major: int, minor: int = 0) -> str:
    return ("     Checking moirai-async v0.12.0 -> v0.12.1 (patch change)\n"
            f"     Checked [   0.048s] 235 checks: 233 pass, {major + minor} fail, 0 warn, 44 skip\n\n"
            f"     Summary semver requires new major version: {major} major and {minor} minor "
            "checks failed\n")


def item(ident, name, inner, crate_id=0, visibility="public", attrs=()):
    return {"id": ident, "crate_id": crate_id, "name": name, "visibility": visibility,
            "attrs": list(attrs), "inner": inner}


def module(ident, name, items, **extra):
    return item(ident, name, {"module": {"is_crate": ident == 0, "items": items,
                                         "is_stripped": False}}, **extra)


def use(ident, name, target, source, glob=False, **extra):
    return item(ident, None, {"use": {"source": source, "name": name, "id": target,
                                      "is_glob": glob}}, **extra)


def external(path, kind, crate_id=3):
    return {"crate_id": crate_id, "path": path.split("::"), "kind": kind}


def document():
    """moirai-async's current `sync` tree in rustdoc JSON format 57, cut to the oneshot items."""
    index = [
        module(0, "moirai_async", [1]),
        module(1, "sync", [2, 3, 4, 5]),
        module(2, "oneshot", [6, 7, 8, 9]),
        use(6, "Sender", 100, "moirai_utils::oneshot::Sender"),
        use(7, "Receiver", 101, "moirai_utils::oneshot::Receiver"),
        use(8, "channel", 102, "moirai_utils::oneshot::channel"),
        use(9, "RecvFuture", 103, "moirai_utils::oneshot::RecvFuture"),
        # rustdoc records a local `use` chain by its final target id.
        use(3, "OneshotSender", 100, "oneshot::Sender"),
        use(4, "OneshotReceiver", 101, "oneshot::Receiver"),
        use(5, "oneshot_channel", 102, "oneshot::channel"),
    ]
    paths = {
        "0": external("moirai_async", "module", 0),
        "1": external("moirai_async::sync", "module", 0),
        "2": external("moirai_async::sync::oneshot", "module", 0),
        "100": external("moirai_utils::oneshot::Sender", "struct"),
        "101": external("moirai_utils::oneshot::Receiver", "struct"),
        "102": external("moirai_utils::oneshot::channel", "function"),
        "103": external("moirai_utils::oneshot::RecvFuture", "struct"),
        "104": external("moirai_utils::oneshot", "module"),
    }
    crates = {"1": {"name": "std", "path": f"{SYSROOT}/libstd-0.rmeta"},
              "3": {"name": "moirai_utils",
                    "path": f"{BUILD}/debug/deps/libmoirai_utils-0.rmeta"}}
    return {"format_version": 57, "root": 0, "crate_version": "0.12.1",
            "index": {str(entry["id"]): entry for entry in index}, "paths": paths,
            "external_crates": crates}


class ReviewTests(unittest.TestCase):
    def test_every_failure_re_exported_from_another_crate_is_accepted(self):
        verdict = review(FUNCTIONS + STRUCTS, summary(2), document())
        self.assertIsNone(verdict.reason)
        self.assertEqual(len(verdict.accepted), 7)
        targets = {entry.path: entry.target for entry in verdict.accepted}
        self.assertEqual(targets["moirai_async::sync::OneshotReceiver"],
                         "moirai_utils::oneshot::Receiver")
        self.assertEqual(targets["moirai_async::sync::oneshot::RecvFuture"],
                         "moirai_utils::oneshot::RecvFuture")

    def test_a_renamed_re_export_through_a_parent_module_is_accepted(self):
        report = FUNCTIONS.replace(
            "  function moirai_async::sync::oneshot::channel, previously in file "
            "src/sync/oneshot.rs:170\n", "")
        verdict = review(report, summary(1), document())
        self.assertIsNone(verdict.reason)
        self.assertEqual([(a.kind, a.path, a.target) for a in verdict.accepted],
                         [("function", "moirai_async::sync::oneshot_channel",
                           "moirai_utils::oneshot::channel")])

    def test_one_unresolved_path_keeps_the_failure(self):
        tree = document()
        tree["index"]["2"]["inner"]["module"]["items"].remove(9)  # RecvFuture really removed
        verdict = review(FUNCTIONS + STRUCTS, summary(2), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::RecvFuture", verdict.reason)

    def test_a_target_of_another_kind_keeps_the_failure(self):
        tree = document()
        tree["paths"]["103"]["kind"] = "enum"
        verdict = review(STRUCTS, summary(1), tree)
        self.assertIn("RecvFuture does not resolve to a struct", verdict.reason)

    def test_a_lint_other_than_item_missing_keeps_the_failure(self):
        verdict = review(FUNCTIONS + STRUCTS + METHOD, summary(3), document())
        self.assertEqual(verdict.accepted, [])
        self.assertIn("inherent_method_missing", verdict.reason)

    def test_a_hidden_or_private_route_does_not_count(self):
        hidden = document()
        hidden["index"]["9"]["attrs"] = [{"other": "#[doc(hidden)]"}]
        self.assertIn("RecvFuture", review(STRUCTS, summary(1), hidden).reason)
        private = document()
        private["index"]["2"]["visibility"] = {"restricted": {"parent": 1, "path": "::sync"}}
        self.assertIn("oneshot::", review(STRUCTS, summary(1), private).reason)

    def test_an_item_still_defined_locally_is_not_a_cross_crate_re_export(self):
        tree = document()
        tree["index"]["9"] = item(9, "RecvFuture", {"struct": {}})
        self.assertIn("RecvFuture", review(STRUCTS, summary(1), tree).reason)

    def test_glob_imports_resolve_through_local_and_external_modules(self):
        tree = document()
        inner = tree["index"]["2"]["inner"]["module"]
        inner["items"] = [10, 11]
        tree["index"]["10"] = module(10, "detail", [7, 8, 9], visibility="crate")
        tree["index"]["11"] = use(11, "detail", 10, "self::detail", glob=True)
        tree["index"]["1"]["inner"]["module"]["items"] += [12]
        tree["index"]["12"] = use(12, "oneshot", 104, "moirai_utils::oneshot", glob=True)
        report = (FUNCTIONS + "  function moirai_async::sync::channel, previously in file "
                  "src/sync/oneshot.rs:170\n")
        verdict = review(report, summary(1), tree)
        self.assertIsNone(verdict.reason)
        self.assertEqual({a.target for a in verdict.accepted}, {"moirai_utils::oneshot::channel"})

    def test_a_private_named_binding_shadows_a_glob_that_would_resolve(self):
        # pub mod oneshot { struct Sender; pub use self::detail::*; } -- rustc: E0603.
        tree = document()
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 10, 11, 13]
        tree["index"]["10"] = module(10, "detail", [6], visibility="crate")
        tree["index"]["11"] = use(11, "detail", 10, "self::detail", glob=True)
        tree["index"]["13"] = item(13, "Sender", {"struct": {}},
                                   visibility={"restricted": {"parent": 2, "path": "::oneshot"}})
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::Sender does not resolve", verdict.reason)
        del tree["index"]["13"]  # without the private struct the glob supplies Sender
        tree["index"]["2"]["inner"]["module"]["items"].remove(13)
        self.assertIsNone(review(STRUCTS, summary(1), tree).reason)
        # A private named `use` and a hidden public one shadow the glob the same way.
        tree["index"]["2"]["inner"]["module"]["items"].append(14)
        tree["index"]["14"] = use(14, "Sender", 100, "moirai_utils::oneshot::Sender",
                                  visibility="crate")
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)
        tree["index"]["14"] = use(14, "Sender", 100, "moirai_utils::oneshot::Sender",
                                  attrs=[{"other": "#[doc(hidden)]"}])
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)

    def test_a_name_a_private_glob_also_supplies_is_not_accepted(self):
        # rustc reports the name private or ambiguous when a private glob also supplies it.
        tree = document()
        tree["index"]["10"] = module(10, "detail", [6], visibility="crate")
        tree["index"]["11"] = use(11, "detail", 10, "self::detail", glob=True)
        tree["index"]["12"] = module(12, "legacy", [13], visibility="crate")
        tree["index"]["13"] = item(13, "Sender", {"struct": {}})
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 10, 11, 12, 15]
        tree["index"]["15"] = use(15, "legacy", 12, "self::legacy", glob=True,
                                  visibility="crate")
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)
        tree["index"]["15"] = use(15, "oneshot", 104, "moirai_utils::oneshot", glob=True,
                                  visibility="crate")
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)

    def test_a_named_use_rustdoc_cannot_resolve_shadows_a_glob(self):
        # pub mod oneshot { pub use u8 as Sender; pub use self::detail::*; } -- rustc
        # resolves Sender to u8; rustdoc records the primitive re-export with a null id.
        tree = document()
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 10, 11, 6]
        tree["index"]["10"] = module(10, "detail", [16], visibility="crate")
        tree["index"]["11"] = use(11, "detail", 10, "self::detail", glob=True)
        tree["index"]["16"] = use(16, "Sender", 100, "moirai_utils::oneshot::Sender")
        self.assertIsNone(review(STRUCTS, summary(1), tree).reason)
        tree["index"]["6"] = use(6, "Sender", None, "u8")
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::Sender does not resolve", verdict.reason)
        # Reached through a glob, the null binding still supplies the name and blocks it.
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 10, 11, 12, 15]
        tree["index"]["12"] = module(12, "primitive", [6], visibility="crate")
        tree["index"]["15"] = use(15, "primitive", 12, "self::primitive", glob=True)
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)
        # So does a glob rustdoc could not resolve, which may supply any name.
        tree["index"]["15"] = use(15, "unknown", None, "unknown", glob=True)
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)

    def test_globs_supplying_one_name_ambiguously_are_not_accepted(self):
        # pub mod oneshot { pub use self::a::*; pub use moirai_utils::oneshot::*; } where
        # a::Sender is a local enum -- rustc: E0659, Sender is ambiguous.
        tree = document()
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 10, 11, 12]
        tree["index"]["10"] = module(10, "a", [13])
        tree["index"]["11"] = use(11, "a", 10, "self::a", glob=True)
        tree["index"]["12"] = use(12, "oneshot", 104, "moirai_utils::oneshot", glob=True)
        tree["index"]["13"] = item(13, "Sender", {"enum": {"variants": []}})
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::Sender does not resolve", verdict.reason)
        # A glob over an enum's variants supplies the name the same way.
        tree["index"]["13"] = item(13, "Kind", {"enum": {"variants": [14]}})
        tree["index"]["14"] = item(14, "Sender", {"variant": {}}, visibility="default")
        tree["index"]["11"] = use(11, "Kind", 13, "self::Kind", glob=True)
        self.assertIn("oneshot::Sender", review(STRUCTS, summary(1), tree).reason)
        # Two globs that reach the same item are not ambiguous.
        tree["index"]["10"]["inner"]["module"]["items"] = [16]
        tree["index"]["16"] = use(16, "Sender", 100, "moirai_utils::oneshot::Sender")
        tree["index"]["11"] = use(11, "a", 10, "self::a", glob=True)
        verdict = review(STRUCTS, summary(1), tree)
        self.assertIsNone(verdict.reason)
        self.assertIn(("moirai_async::sync::oneshot::Sender", "moirai_utils::oneshot::Sender"),
                      [(a.path, a.target) for a in verdict.accepted])

    def test_a_target_not_compiled_in_this_build_is_no_sibling(self):
        # A member may name its library `alloc`; rustdoc then names the sysroot's alloc the
        # same way, but the sysroot crate was never compiled into this build's target dir.
        tree = document()
        tree["external_crates"]["3"]["path"] = f"{SYSROOT}/libmoirai_utils-0.rmeta"
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("does not resolve to a struct", verdict.reason)
        # A crate entry without a path cannot be placed, so it is no sibling either.
        del tree["external_crates"]["3"]["path"]
        self.assertIn("does not resolve", review(STRUCTS, summary(1), tree).reason)
        # Nor is anything without a known build directory.
        self.assertIn("does not resolve", review_with(STRUCTS, summary(1), document(),
                                                     LIBRARIES, None).reason)

    def test_an_external_glob_missing_from_paths_may_still_supply_the_name(self):
        # pub mod oneshot { pub use moirai_utils::*; pub use moirai_utils::oneshot::*; } where
        # moirai_utils also defines a root `Sender` the candidate never references, so `paths`
        # lacks it -- rustc: E0659 at the use site, so the miss must not read as absent.
        tree = document()
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 11, 12]
        tree["paths"]["105"] = external("moirai_utils", "module")
        tree["index"]["11"] = use(11, "moirai_utils", 105, "moirai_utils", glob=True)
        tree["index"]["12"] = use(12, "oneshot", 104, "moirai_utils::oneshot", glob=True)
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::Sender does not resolve", verdict.reason)
        # The glob over the module that `paths` does list still resolves alone.
        tree["index"]["2"]["inner"]["module"]["items"] = [7, 8, 9, 12]
        self.assertIsNone(review(STRUCTS, summary(1), tree).reason)

    def test_globs_supplying_two_modules_of_one_name_are_not_accepted(self):
        # pub mod sync { pub use self::x::*; pub use self::y::*; } with a `pub mod oneshot`
        # in each of x and y -- rustc: E0659 at the middle segment.
        tree = document()
        tree["index"]["1"]["inner"]["module"]["items"] = [3, 4, 5, 20, 21, 22, 23]
        tree["index"]["20"] = module(20, "x", [2], visibility="crate")
        tree["index"]["21"] = use(21, "x", 20, "self::x", glob=True)
        tree["index"]["22"] = module(22, "y", [2], visibility="crate")
        tree["index"]["23"] = use(23, "y", 22, "self::y", glob=True)
        self.assertIsNone(review(STRUCTS, summary(1), tree).reason)  # both reach module 2
        tree["index"]["22"]["inner"]["module"]["items"] = [24]
        tree["index"]["24"] = module(24, "oneshot", [6, 7, 8, 9])
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("moirai_async::sync::oneshot::RecvFuture does not resolve", verdict.reason)

    def test_only_a_sibling_library_of_the_workspace_counts_as_a_target(self):
        # Replacing an own `pub struct Sender` with `pub use std::sync::mpsc::Sender`.
        tree = document()
        tree["paths"]["100"] = external("std::sync::mpsc::Sender", "struct", 1)
        verdict = review(STRUCTS, summary(1), tree)
        self.assertEqual(verdict.accepted, [])
        self.assertIn("oneshot::Sender does not resolve to a struct defined in another "
                      "library of the workspace", verdict.reason)
        # moirai_utils is a sibling only while it is a member of the candidate's workspace.
        self.assertIsNone(review(STRUCTS, summary(1), document()).reason)
        alone = review(STRUCTS, summary(1), document(), frozenset({"moirai_async"}))
        self.assertIn("RecvFuture", alone.reason)
        unnamed = document()
        del unnamed["external_crates"]["3"]
        self.assertIn("RecvFuture", review(STRUCTS, summary(1), unnamed).reason)
        # An older release of the candidate itself is not a sibling.
        own = document()
        own["external_crates"]["3"]["name"] = "moirai_async"
        self.assertIn("RecvFuture", review(STRUCTS, summary(1), own).reason)

    def test_only_verified_rustdoc_json_formats_are_read(self):
        for version in (57, 61):
            tree = dict(document(), format_version=version)
            self.assertIsNone(review(STRUCTS, summary(1), tree).reason, version)
        for version in (56, 62, None, "57"):
            tree = dict(document(), format_version=version)
            verdict = review(STRUCTS, summary(1), tree)
            self.assertEqual(verdict.accepted, [])
            self.assertIn("outside the verified range 57..=61", verdict.reason)
        tree = document()
        del tree["format_version"]
        self.assertIn("format_version None", review(STRUCTS, summary(1), tree).reason)

    def test_doc_hidden_is_seen_in_every_attrs_shape(self):
        # Shapes emitted by formats 57 and 61: one {"other": ...} entry per doc argument.
        hidden = ([{"other": "#[doc(hidden)]"}],
                  [{"other": '#[doc(alias = "x")]'}, {"other": "#[doc(hidden)]"}],
                  [{"other": '#[doc(alias = "x", hidden)]'}],
                  [{"other": "#[doc( hidden )]"}],
                  ["#[doc(hidden)]"],
                  [{"doc": "hidden"}])  # an unrecognized shape counts as hidden
        for attrs in hidden:
            self.assertTrue(_hidden({"attrs": attrs}), attrs)
        shown = ([], ["non_exhaustive"], [{"other": '#[doc(alias = "hidden")]'}],
                 [{"other": '#[doc = "hidden words"]'}],
                 [{"other": "#[attr = TrackCaller]"}], [{"must_use": {"reason": None}}])
        for attrs in shown:
            self.assertFalse(_hidden({"attrs": attrs}), attrs)

    def test_unparseable_output_keeps_the_failure(self):
        with self.assertRaisesRegex(Unaccepted, "summary"):
            parse_report(FUNCTIONS, "error: rustdoc JSON format mismatch\n")
        with self.assertRaisesRegex(Unaccepted, "summary counts 2"):
            parse_report(FUNCTIONS, summary(2))
        garbled = FUNCTIONS.replace("  function moirai_async::sync::oneshot_channel",
                                    "  struct moirai_async::sync::oneshot_channel")
        self.assertIn("unrecognized line", review(garbled, summary(1), document()).reason)


class GateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "Cargo.lock").write_text("", encoding="utf-8")
        self.current = self.root / "target" / "doc" / "moirai_async.json"
        self.current.parent.mkdir(parents=True)
        self.current.write_text(placed(document(), self.root / "target"), encoding="utf-8")

    def gate(self, stdout, stderr, boundary="patch"):
        result = types.SimpleNamespace(returncode=100, stdout=stdout.encode(),
                                       stderr=stderr.encode())
        with mock.patch.object(atlas_semver_registry, "run", return_value=result) as run:
            atlas_semver_registry.compare_api(self.root / "Cargo.toml", "moirai-async",
                                              self.root / "baseline.json", self.current,
                                              boundary, {}, LIBRARIES)
        return run

    def test_release_gate_passes_a_patch_whose_removals_are_re_exports(self):
        self.assertEqual(self.gate(FUNCTIONS + STRUCTS, summary(2)).call_count, 1)

    def test_release_gate_still_fails_an_unresolved_removal(self):
        tree = document()
        del tree["paths"]["103"]
        self.current.write_text(placed(tree, self.root / "target"), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "patch-compatibility audit exited 100"):
            self.gate(FUNCTIONS + STRUCTS, summary(2))
        with self.assertRaisesRegex(RuntimeError, "minor version boundary did not pass"):
            self.gate(FUNCTIONS + STRUCTS, summary(2), boundary="minor")

    def test_pull_request_comparison_reports_accepted_re_exports_as_clean(self):
        crate = {"name": "moirai-async", "version": "0.12.1", "features": {},
                 "targets": [{"kind": ["lib"], "name": "moirai-async"}],
                 "workspace_root": str(self.root)}
        utils = {"name": "moirai-utils", "version": "0.12.1", "features": {},
                 "targets": [{"kind": ["lib"], "name": "moirai-utils"}],
                 "workspace_root": str(self.root)}
        tree = json.dumps(document())
        # The head's resolved package graph: (package, workspace member).
        graph = [(crate, True), (utils, True)]

        def fake(argv, cwd, env):
            if argv[1] == "metadata":
                listed = [dict(p, id=f"{p['name']}#{i}") for i, (p, _) in enumerate(graph)]
                members = [p["id"] for p, (_, member) in zip(listed, graph) if member]
                metadata = {"packages": listed, "workspace_members": members}
                return types.SimpleNamespace(returncode=0, stdout=json.dumps(metadata).encode(),
                                             stderr=b"")
            if argv[1] == "doc":
                out = Path(argv[argv.index("--target-dir") + 1]) / "doc"
                out.mkdir(parents=True)
                built = tree.replace(BUILD, str(out.parent))
                (out / "moirai_async.json").write_text(built, encoding="utf-8")
                return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            return types.SimpleNamespace(returncode=100, stdout=(FUNCTIONS + STRUCTS).encode(),
                                         stderr=summary(2).encode())

        packages = ({"moirai-async": dict(crate, version="0.12.0")},
                    {"moirai-async": crate, "moirai-utils": utils})
        with mock.patch.object(atlas_semver_pr, "run", fake):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "clean")
        self.assertIn("accepted 7", outcome.detail)
        broken = copy.deepcopy(document())
        broken["index"]["1"]["inner"]["module"]["items"].remove(4)
        tree = json.dumps(broken)
        with mock.patch.object(atlas_semver_pr, "run", fake):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc2", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
        # Without moirai-utils in the head workspace its items are not siblings.
        tree = json.dumps(document())
        graph = [(crate, True)]
        alone = (packages[0], {"moirai-async": crate})
        with mock.patch.object(atlas_semver_pr, "run", fake):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), alone,
                self.root / "doc3", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
        # A package outside the workspace with a member's library name (a renamed older
        # release of moirai-utils) could be the crate rustdoc names, so it is no sibling.
        graph = [(crate, True), (utils, True), (dict(utils, version="0.11.0"), False)]
        with mock.patch.object(atlas_semver_pr, "run", fake):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc4", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
        # An optional dependency counts too: cargo lists it only with --all-features.
        graph = [(crate, True), (utils, True)]
        optional = dict(utils, version="0.11.0")

        def featured(argv, cwd, env):
            if argv[1] == "metadata" and "--all-features" in argv:
                graph.append((optional, False))
                try:
                    return fake(argv, cwd, env)
                finally:
                    graph.pop()
            return fake(argv, cwd, env)

        with mock.patch.object(atlas_semver_pr, "run", featured):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc6", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
        # So does a proc-macro package outside the workspace that takes a member's name.
        macros = {"name": "moirai-utils-macros", "version": "0.1.0", "features": {},
                  "targets": [{"kind": ["proc-macro"], "name": "moirai_utils"}],
                  "workspace_root": str(self.root)}
        graph = [(crate, True), (utils, True), (macros, False)]
        with mock.patch.object(atlas_semver_pr, "run", fake):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc7", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
        graph = [(crate, True), (utils, True)]
        # A failed resolution names no siblings, so nothing is accepted.
        with mock.patch.object(atlas_semver_pr, "run", side_effect=lambda argv, cwd, env:
                               types.SimpleNamespace(returncode=101, stdout=b"", stderr=b"no")
                               if argv[1] == "metadata" else fake(argv, cwd, env)):
            outcome = atlas_semver_pr.compare_package(
                "moirai-async", (self.root / "b.toml", self.root / "h.toml"), packages,
                self.root / "doc5", {}, "nightly-pin", strict=True)
        self.assertEqual(outcome.status, "update-required")
