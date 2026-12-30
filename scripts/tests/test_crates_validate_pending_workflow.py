"""The manual Cargo route validates a named cohort and cannot publish it."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


class PendingValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manual = yaml.safe_load(
            (WORKFLOWS / "crates-validate-pending.yml").read_text(encoding="utf-8"))
        cls.automatic = yaml.safe_load(
            (WORKFLOWS / "crates-publish-pending.yml").read_text(encoding="utf-8"))
        cls.plan = cls.manual["jobs"]["plan"]
        (cls.guard, cls.checkout, cls.toolchain, cls.selection,
         cls.completeness) = cls.plan["steps"]

    def test_manual_route_is_callable_only_and_accepts_exact_cohort(self) -> None:
        self.assertEqual(set(self.manual[True]), {"workflow_call"})
        inputs = self.manual[True]["workflow_call"]["inputs"]
        self.assertEqual(set(inputs), {"rust-toolchain", "cohort-json"})
        for spec in inputs.values():
            self.assertTrue(spec["required"])
            self.assertEqual(spec["type"], "string")
            self.assertNotIn("default", spec)
        self.assertEqual(self.guard["env"], {"COHORT_JSON": "${{ inputs.cohort-json }}"})

    @unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
    def test_guard_rejects_unbounded_or_invalid_cohorts(self) -> None:
        for raw, accepted in (("", False), ("{}", False), ("null", False), ("[]", False),
                              ("not JSON", False), ('{"coeus-core":"0.16.0"}', True)):
            with self.subTest(raw=raw):
                result = subprocess.run(
                    ["bash", "-ec", self.guard["run"]],
                    env=dict(os.environ, COHORT_JSON=raw), capture_output=True)
                self.assertEqual(result.returncode == 0, accepted)

    @unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
    def test_only_the_entire_named_pending_set_can_receive_a_verdict(self) -> None:
        cohort = '{"coeus-core":"0.16.0","coeus-cpu":"0.16.0"}'
        self.assertEqual(self.completeness["env"], {
            "COHORT_JSON": "${{ inputs.cohort-json }}",
            "PLANNED_PACKAGES": "${{ steps.plan.outputs.packages }}",
            "PLANNED_COUNT": "${{ steps.plan.outputs.count }}"})
        for names, count, accepted in (
            ("coeus-cpu,coeus-core", "2", True), ("coeus-core", "1", False),
            ("", "0", False), ("coeus-core,coeus-core", "2", False),
            ("coeus-core,coeus-cpu", "1", False), ("coeus-core,coeus-tensor", "2", False),
        ):
            with self.subTest(names=names, count=count):
                result = subprocess.run(
                    ["bash", "-ec", self.completeness["run"]],
                    env=dict(os.environ, COHORT_JSON=cohort, PLANNED_PACKAGES=names,
                             PLANNED_COUNT=count), capture_output=True)
                self.assertEqual(result.returncode == 0, accepted)

    def test_same_compiling_plan_pin_and_locked_semver_inputs(self) -> None:
        auto_plan = self.automatic["jobs"]["plan"]
        auto_gate = self.automatic["jobs"]["semver"]
        self.assertEqual(self.checkout["uses"], auto_plan["steps"][0]["uses"])
        self.assertEqual(self.checkout["with"], {"persist-credentials": False})
        self.assertEqual(self.toolchain, auto_plan["steps"][2])
        self.assertEqual(self.selection["uses"], auto_plan["steps"][-1]["uses"])
        self.assertEqual(self.selection["id"], "plan")
        self.assertEqual(self.selection["with"], {
            "command": "plan", "owner": "${{ github.repository_owner }}",
            "cohort-json": "${{ inputs.cohort-json }}"})
        self.assertEqual(self.plan["outputs"], auto_plan["outputs"])
        self.assertEqual(self.manual["jobs"]["semver"], dict(auto_gate, **{"with": {
            "release-gate": True, "baseline-source": "locked-registry",
            "package": "${{ needs.plan.outputs.packages }}",
            "rust-toolchain": "${{ needs.plan.outputs.toolchain }}",
            "atlas-ref": auto_gate["with"]["atlas-ref"],
        }}))

    def test_planner_requests_the_release_toolchain(self) -> None:
        self.assertEqual(self.selection["env"], {
            "RUSTUP_TOOLCHAIN": "${{ steps.toolchain.outputs.name }}"})

    @unittest.skipUnless(shutil.which("rustup"), "needs rustup")
    def test_requested_toolchain_overrides_a_different_repository_pin(self) -> None:
        installed = subprocess.check_output(["rustup", "toolchain", "list"], text=True)
        tools = [line.split()[0] for line in installed.splitlines() if line.strip()]
        if len(tools) < 2:
            self.skipTest("needs two installed Rust toolchains")
        repository_pin, requested = tools[:2]
        env = dict(os.environ, RUSTUP_AUTO_INSTALL="0")
        env.pop("RUSTUP_TOOLCHAIN", None)
        env.pop("RUSTUP_OVERRIDE_HOST_TRIPLE", None)
        with tempfile.TemporaryDirectory(prefix="atlas-cargo-toolchain-") as tmp:
            (Path(tmp) / "rust-toolchain.toml").write_text(
                f'[toolchain]\nchannel = "{repository_pin}"\n', encoding="utf-8")

            def active_toolchain(environment: dict[str, str]) -> str:
                output = subprocess.check_output(
                    ["rustup", "show", "active-toolchain"], cwd=tmp,
                    env=environment, text=True)
                return output.split()[0]

            self.assertEqual(active_toolchain(env), repository_pin)
            selection_env = {
                key: requested if value == "${{ steps.toolchain.outputs.name }}" else value
                for key, value in self.selection.get("env", {}).items()}
            self.assertEqual(active_toolchain(dict(env, **selection_env)), requested)

    def test_validation_has_no_write_scope_or_release_job(self) -> None:
        jobs = self.manual["jobs"]
        self.assertEqual(set(jobs), {"plan", "semver"})
        self.assertEqual(self.manual["permissions"], {"contents": "read"})
        for job in jobs.values():
            self.assertEqual(job["permissions"], {"contents": "read"})
            self.assertFalse({"secrets", "environment", "continue-on-error"} & job.keys())


if __name__ == "__main__":
    unittest.main()
