"""Profile the synthetic run after reporting any failed transfer deadline."""
import os
from pathlib import Path
import sys
import time
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path("ritk/scripts/qualify_study").resolve()))
import fixtures
import verify
import viewer

work = Path(os.environ["CHECK_DIR"])
def bench():
    # Use the same real files and verify each preamble. Compare an ordered
    # cold pass with a repeat over the identical paths in the same process.
    def probe(path):
        with path.open("rb", buffering=0) as src:
            raw = src.read(132)
            if raw[128:] != b"DICM":
                raise ValueError("unexpected synthetic header")
            return len(raw)
    for n in (min(os.cpu_count(), 32), 1):
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            root = Path(tmp)
            start = time.monotonic()
            fixtures.generate(root)
            tail = sorted((root / "Add B and C/C").iterdir())
            print('generated', n, len(tail), round(time.monotonic()-start, 3), flush=True)
            for run in (1, 2):
                start = time.monotonic()
                with ThreadPoolExecutor(n) as pool:
                    total = sum(pool.map(probe, tail))
                elapsed = time.monotonic() - start
                if total != 132*fixtures.TAIL:
                    raise ValueError('incomplete probes')
                print('prefix', n, run, total, round(elapsed,3), flush=True)
if sys.argv[1] == "prefix":
    bench()
else:
    path = Path("ritk/scripts/qualify_study/viewer.py")
    text = path.read_text(encoding="utf-8")
    marker = "        return wait(description, probe)"
    assert text.count(marker) == 1
    path.write_text(text.replace(marker, '''        start = time.monotonic()
        if description != "third-arrived":
            result = wait(description, probe)
            print("frame", description, round(time.monotonic()-start,3),flush=True)
            return result
        # Keep the original failure. Continue passively recording whether the
        # program completes and exercise the remaining assertions for diagnosis.
        for _ in range(36):
            try:
                result = wait(description, probe)
                print("frame", description, round(time.monotonic()-start,3),flush=True)
                return result
            except TimeoutError:
                (self.folder / "deadline.failed").write_text(description)
                print("missed deadline", description, round(time.monotonic()-start,3),flush=True)
        raise TimeoutError(description)'''), encoding="utf-8")
