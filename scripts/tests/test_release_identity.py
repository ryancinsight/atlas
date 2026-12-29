"""PR validation uses the planner's policy without its registry or release path."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".github/actions/crates-pending"))
import identity as guard  # noqa: E402

FIXTURE = (ROOT / "scripts/tests/fixtures/electra-285.yml").read_text()
JOB = "publish-cohort"


def caller(text):
    return FIXTURE.split("      cohort-json:")[0] + text


class Identity(unittest.TestCase):
    def setUp(self):
        self.packages = [{"name": name, "version": version} for name, version in
                         dict(guard.declarations(FIXTURE))[JOB].items()]
        self.packages.append({"name": "electra-review", "version": "0.2.0"})

    def metadata(self):
        return {"packages": self.packages}

    def test_automatic_route(self):
        guard.automatic_route(FIXTURE, "main")
        with self.assertRaisesRegex(SystemExit, "trigger"):
            guard.automatic_route(FIXTURE.replace("push:", "workflow_dispatch:"), "main")
        with self.assertRaisesRegex(SystemExit, "trigger"):
            guard.automatic_route(FIXTURE, "master")
        with self.assertRaisesRegex(SystemExit, "publisher"):
            guard.automatic_route(FIXTURE.replace("crates-publish-pending", "semver-gate"), "main")
        guard.automatic_route(FIXTURE.replace("  push:", "  schedule: [{cron: '0 2 * * *'}]\n  push:"), "master")

    def test_subset(self):
        with patch.object(guard.cp, "select", side_effect=AssertionError):
            self.assertEqual(guard.check(FIXTURE, self.metadata), FIXTURE)
        self.assertEqual(len(self.packages), 7)
        self.assertNotIn("electra-review", FIXTURE)

    def test_nested_only_then_reviewable_fix(self):
        source = FIXTURE.replace("0.13.0", "0.12.6")
        self.packages[0]["version"] = "0.12.6"
        guard.check(source, self.metadata)
        self.packages[0]["version"] = "0.12.7"
        with self.assertRaisesRegex(SystemExit, "stale"):
            guard.check(source, self.metadata)
        fixed = guard.check(source, self.metadata, diff=True)
        self.assertEqual(fixed, source.replace("0.12.6", "0.12.7"))
        guard.check(fixed, self.metadata)

    def test_legacy_and_unarmed(self):
        for text, expected in [("", None), ("      cohort-json: '{}'", {})]:
            source = caller(text)
            self.assertEqual(dict(guard.declarations(source))[JOB], expected)
            guard.check(source, self.fail)

    def test_explicit_cannot_silently_become_legacy(self):
        with self.assertRaisesRegex(SystemExit, "implicit workspace"):
            guard.check(caller(""), self.fail, require_explicit=True)

    def test_malformed_or_unsafe(self):
        self.packages[0]["publish"] = []
        for value in ['null', '[]', '{', '{"x":2}', '{"x":"1","x":"2"}',
                      '{"missing":"1"}', '{"electra-ac":"0.13.0"}',
                      '${{ needs.route.outputs.cohort }}']:
            with self.subTest(value=value), self.assertRaises(SystemExit):
                guard.check(caller(f"      cohort-json: '{value}'"), self.metadata, True)
        with self.assertRaises(SystemExit):
            guard.check(caller("      cohort-json: '{}'\n      cohort-json: '{}'"), self.fail)

    def test_all_jobs_and_anchor(self):
        source = FIXTURE.replace(">-", "&selected >-")
        source += "  second:\n" + FIXTURE.split("  publish-cohort:\n")[1].split("      cohort-json:")[0]
        source += """      cohort-json: '{"electra-review":"0.1.0"}'\n"""
        with self.assertRaises(SystemExit):
            guard.check(source, self.metadata)
        self.assertEqual(guard.check(source, self.metadata, True), source.replace("0.1.0", "0.2.0"))

    def test_workflow_boundary(self):
        source = (ROOT / "scripts/release-identity.yml.in").read_text()
        doc = yaml.safe_load(source)
        self.assertEqual(doc[True], {"pull_request": None, "merge_group": None})
        self.assertEqual(doc["permissions"], {"contents": "read"})
        steps = doc["jobs"]["identity"]["steps"]
        self.assertFalse(steps[0]["with"]["persist-credentials"])
        action = (ROOT / ".github/actions/crates-identity/action.yml").read_text()
        for marker in ("secrets.", "GH_TOKEN", "github.token", "id-token", "environment:",
                       "write", "crates-io-auth", "pull_request_target", "cargo publish"):
            self.assertNotIn(marker, source + action)
