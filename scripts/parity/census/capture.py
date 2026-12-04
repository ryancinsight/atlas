#!/usr/bin/env python3
"""Capture installed-wheel runtime censuses and write the committed join summaries.

Each ``--python FRAMEWORK=INTERPRETER`` names an isolated environment holding
exactly the frozen release (see docs/parity/reference/census/README.md). The
probe runs isolated (``python -I``) from an empty working directory, so no
checkout or sibling directory can shadow a framework import. Without any
``--python`` the command only recomputes the index summaries from the
committed census files, which is how a reviewer replays the join offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

from atlas_parity import DEFAULT, _read_program  # noqa: E402
from atlas_parity_census import (absent_everywhere, decode, encode, inventory_symbols,  # noqa: E402
                                 join, summary)
from atlas_parity_references import references  # noqa: E402

PROBE = Path(__file__).with_name("probe.py")
CENSUS_DIR = "reference/census"
# One census per (framework, runtime configuration). ``default`` is the
# installed release as imported; extra configurations change only documented
# switches of the same release (TensorFlow's legacy Keras routing).
TARGETS = {
    ("numpy", "default"): {"root": "numpy", "distributions": ["numpy"]},
    ("jax", "default"): {"root": "jax", "distributions": ["jax", "jaxlib"]},
    ("pytorch", "default"): {"root": "torch", "distributions": ["torch"]},
    ("tensorflow", "default"): {"root": "tensorflow", "display": "tf", "packages": ["keras"],
                                "distributions": ["tensorflow", "keras"]},
    ("tensorflow", "legacy-keras"): {"root": "tensorflow", "display": "tf",
                                     "packages": ["keras", "tf_keras"],
                                     "distributions": ["tensorflow", "keras", "tf_keras"],
                                     "environment": {"TF_USE_LEGACY_KERAS": "1"}},
}
PRIMARY = {"numpy": "numpy", "jax": "jax", "pytorch": "torch", "tensorflow": "tensorflow"}


def file_name(framework: str, configuration: str) -> str:
    return f"{framework}.json" if configuration == "default" else f"{framework}-{configuration}.json"


def run_probe(key: tuple[str, str], interpreter: str) -> dict:
    target = TARGETS[key]
    command = [interpreter, "-I", str(PROBE), target["root"], "--import-submodules"]
    if "display" in target:
        command += ["--display", target["display"]]
    for package in target.get("packages", []):
        command += ["--package", package]
    for name in target["distributions"]:
        command += ["--distribution", name]
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("TF_", "JAX_", "XLA_", "TORCH_", "NPY_", "NUMPY_"))}
    environment.update(TF_CPP_MIN_LOG_LEVEL="3", CUDA_VISIBLE_DEVICES="", JAX_PLATFORMS="cpu",
                       PYTHONHASHSEED="0", **target.get("environment", {}))
    with tempfile.TemporaryDirectory() as empty:
        result = subprocess.run(command, cwd=empty, env=environment, capture_output=True,
                                text=True, timeout=1800, check=False)
    if result.returncode:
        raise SystemExit(f"{key}: probe failed\n{result.stderr[-4000:]}")
    return json.loads(result.stdout)


def census_document(key: tuple[str, str], version: str, raw: dict) -> dict:
    framework, configuration = key
    rows = dict(raw.pop("rows"))
    aliases = dict(raw.pop("aliases"))
    errors = raw.pop("errors")
    raw["primary_distribution"] = PRIMARY[framework]
    raw["environment"] = TARGETS[key].get("environment", {})
    return {"schema_version": 1, "framework": framework, "configuration": configuration,
            "reference_version": version, "probe": raw, "errors": errors, **encode(rows, aliases)}


def write_json(path: Path, value: dict) -> str:
    data = (json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--python", action="append", default=[],
                        metavar="FRAMEWORK[:CONFIGURATION]=INTERPRETER")
    args = parser.parse_args()
    program = _read_program(args.root)
    versions = {row["framework"]: row["version"] for row in program["reference_snapshots"]}
    refs, _ = references(args.root, program["reference_snapshots"])
    symbols = inventory_symbols(refs)
    directory = args.root / CENSUS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    for item in args.python:
        name, _, interpreter = item.partition("=")
        framework, _, configuration = name.partition(":")
        key = (framework, configuration or "default")
        if key not in TARGETS or not interpreter:
            parser.error(f"expected FRAMEWORK[:CONFIGURATION]=INTERPRETER for one of {sorted(TARGETS)}")
        document = census_document(key, versions[framework], run_probe(key, interpreter))
        write_json(directory / file_name(*key), document)
    censuses = []
    for framework, configuration in sorted(TARGETS):
        relative = f"{CENSUS_DIR}/{file_name(framework, configuration)}"
        data = (args.root / relative).read_bytes()
        document = json.loads(data)
        rows, aliases = decode(document, relative)
        result = summary(join(framework, symbols[framework], rows, aliases))
        result["probe_errors"] = len(document["errors"])
        censuses.append({"framework": framework, "configuration": configuration, "path": relative,
                         "sha256": hashlib.sha256(data).hexdigest(), "summary": result})
    index = {"schema_version": 1, "public_surface_complete": False, "semantics_evidence": False,
             "censuses": censuses,
             "scope_residual": absent_everywhere(args.root, censuses, symbols)}
    # One line per census keeps the index reviewable without hiding any field.
    rows = ",\n  ".join(json.dumps(row, sort_keys=True) for row in censuses)
    head = {key: value for key, value in index.items() if key != "censuses"}
    text = json.dumps(head, sort_keys=True)[:-1] + f', "censuses": [\n  {rows}\n]}}\n'
    json.loads(text)
    (directory / "index.json").write_text(text, encoding="utf-8")
    for row in censuses:
        s = row["summary"]
        print(f"{row['framework']}:{row['configuration']}: present {s['present']}, foreign {s['foreign']}, "
              f"outside rule {s['outside_rule']}, absent {s['absent']}, runtime-only {s['runtime_only']}")
    print("scope residual:", index["scope_residual"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
