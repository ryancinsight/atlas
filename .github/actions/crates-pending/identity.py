"""Read-only PR validation. Locally, --diff prints a proposed version-only patch."""
import argparse
import difflib
from pathlib import Path
import re
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crates_pending as cp  # noqa: E402

CALL = "ryancinsight/atlas/.github/workflows/crates-publish-pending.yml@"


class Workflow(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise SystemExit("duplicate workflow key")
        return result


def automatic_route(source, branch):
    """Opt-in check for automatic callers only. Manual and maintenance routes stay separate."""
    workflow = yaml.load(source, Loader=Workflow)
    events = workflow.get("on", workflow.get(True, {}))
    if isinstance(events, str):
        events = [events]
    if isinstance(events, list):
        events = dict.fromkeys(events)
    if not events.get("schedule"):
        push = events.get("push") or {}
        if ("push" not in events or ("tags" in push and "branches" not in push)
                or branch in push.get("branches-ignore", [])
                or branch not in push.get("branches", [branch])):
            raise SystemExit("missing default branch push or scheduled release trigger")
    if not any(job.get("uses", "").lower().startswith(CALL)
               and not job.get("with", {}).get("maintenance-branch")
               for job in workflow["jobs"].values()):
        raise SystemExit("missing default branch pending publisher")


def declarations(source):
    jobs = yaml.load(source, Loader=Workflow)["jobs"]
    for name, job in jobs.items():
        if not job.get("uses", "").lower().startswith(CALL):
            continue
        inputs = job.get("with", {})
        if "cohort-json" not in inputs:
            yield name, None
            continue
        raw = inputs["cohort-json"]
        if not isinstance(raw, str):
            raise SystemExit("expected literal cohort-json string")
        yield name, cp.parse_cohort(raw)


def proposal(source, changes):
    # Only touch unambiguous literal pairs. Preserve YAML anchors, comments,
    # folding, order and formatting. Refuse to rewrite shared or escaped pairs.
    updated = source
    expected = dict(declarations(source))
    for job, name, old, new in changes:
        pattern = rf'("{re.escape(name)}"\s*:\s*"){re.escape(old)}"'
        updated, count = re.subn(pattern, lambda m: m[1] + new + '"', updated)
        if count != 1:
            raise SystemExit(f"review {job}/{name} manually: ambiguous source")
        expected[job][name] = new
    if dict(declarations(updated)) != expected:
        raise SystemExit("unexpected cohort change")
    return updated


def check(source, metadata=cp.metadata, diff=False, require_explicit=False):
    jobs = list(declarations(source))
    if not jobs:
        raise SystemExit("missing pending release caller")
    packages = None
    changes = []
    for job, cohort in jobs:
        if cohort is None and require_explicit:
            raise SystemExit(f"{job}: refusing implicit workspace selection")
        if not cohort:
            print(job, "legacy omission" if cohort is None else "unarmed", file=sys.stderr)
            continue
        if packages is None:
            packages = metadata()["packages"]
        try:
            cp.cohort_packages(packages, cohort)
        except SystemExit:
            versions = {p["name"]: p["version"] for p in packages}
            candidate = {n: versions.get(n, v) for n, v in cohort.items()}
            cp.cohort_packages(packages, candidate)  # unknown/private must still fail
            for name, old in cohort.items():
                if old != candidate[name]:
                    print(f"{job}: {name} {old!r} -> {candidate[name]}", file=sys.stderr)
                    changes.append((job, name, old, candidate[name]))
    if changes and not diff:
        raise SystemExit("stale release identities: review identity.py --diff")
    return proposal(source, changes) if changes else source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diff", action="store_true")
    parser.add_argument("--require-explicit", action="store_true")
    parser.add_argument("--default-branch")
    args = parser.parse_args()
    path = Path(".github/workflows/rust-release.yml")
    source = path.read_text(encoding="utf-8")
    if args.default_branch:
        automatic_route(source, args.default_branch)
    result = check(source, diff=args.diff, require_explicit=args.require_explicit)
    if args.diff:
        sys.stdout.writelines(difflib.unified_diff(
            source.splitlines(True), result.splitlines(True), f"a/{path}", f"b/{path}"))
