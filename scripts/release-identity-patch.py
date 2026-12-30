"""Print a new-file diff from a reviewed Atlas checkout. Never edit a member."""
import difflib
from pathlib import Path
import re
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
pin = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True, encoding="utf-8", errors="replace").strip()
if not re.fullmatch("[0-9a-f]{40}", pin):
    raise SystemExit("expected full reviewed Atlas commit")
template = subprocess.check_output(
    ["git", "-C", str(root), "show", f"{pin}:scripts/release-identity.yml.in"], text=True, encoding="utf-8", errors="replace")
source = template.replace("ATLAS_COMMIT", pin)
sys.stdout.writelines(difflib.unified_diff(
    [], source.splitlines(True), "/dev/null", "b/.github/workflows/release-identity.yml"))
