"""Reuse the landed release identity and strict checkout providers."""
from pathlib import Path
from atlas_stack import load_sibling

_directory = Path(__file__).resolve().parents[1] / ".github/actions/crate-release-identity"
identity = load_sibling("atlas_receipt_identity", _directory / "release_identity.py")
strict = load_sibling("atlas_receipt_strict_checkout", _directory / "strict_checkout.py")
