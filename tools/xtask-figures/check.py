"""Compare member snapshots and independently verify their committed SVG inventory."""

import argparse
import hashlib
import json
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "src"


def verify(root: Path) -> None:
    for source in sorted(SOURCE.rglob("*.rs")):
        snapshot = root / "xtask/src" / source.relative_to(SOURCE)
        if snapshot.read_bytes() != source.read_bytes():
            raise ValueError(f"{snapshot} differs from {source}")

    fixture = SOURCE.parents[1] / "xtask-policy/src/fixture.rs"
    if fixture.read_bytes() != (root / "xtask/src/fixture.rs").read_bytes():
        raise ValueError(f"{root} differs from {fixture}")

    directory = root / "docs/book/figures"
    files = {}
    for path in directory.iterdir():
        if path.suffix.lower() == ".svg":
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"{path} must be a regular file")
            payload = path.read_bytes()
            files[path.name] = (len(payload), hashlib.sha256(payload).hexdigest())
    entries = json.loads((directory / "MANIFEST.json").read_bytes())
    recorded = {row["name"]: (row["bytes"], row["sha256"]) for row in entries}
    if not files or len(entries) != len(recorded) or recorded != files:
        raise ValueError(f"{directory} inventory or content mismatch")
    print(f"{root}: verified {len(files)} SVGs and shared Rust sources")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cfdrs", type=Path)
    parser.add_argument("helios", type=Path)
    args = parser.parse_args()
    verify(args.cfdrs)
    verify(args.helios)
