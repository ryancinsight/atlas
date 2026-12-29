"""Measure ordered prefix probes including file-open and full-file access."""
import os
from pathlib import Path
import sys
import time
import tempfile
from concurrent.futures import ThreadPoolExecutor
from collections import deque

sys.path.insert(0, str(Path("ritk/scripts/qualify_study").resolve()))
import fixtures

def open_file(path):
    return path.open('rb', buffering=0)

def run(tail, n):
    pending = deque()
    start = time.monotonic()
    waits = 0.
    total = 0
    with ThreadPoolExecutor(n) as pool:
        paths = iter(tail)
        for _ in range(2*n):
            pending.append(pool.submit(open_file, next(paths)))
        for path in tail:
            tick = time.monotonic()
            with pending.popleft().result() as f:
                waits += time.monotonic()-tick
                if (later := next(paths, None)) is not None:
                    pending.append(pool.submit(open_file,later))
                if f.read(132)[128:] != b'DICM':
                    raise ValueError('invalid preamble')
            size = path.stat().st_size
            with path.open('rb',buffering=0) as src:
                data = src.read()
                if size != len(data) or Path(src.name).resolve().stat().st_size!=size:
                    raise ValueError('size changed')
            total += len(data)
    print('ordered',n,len(tail),total,round(time.monotonic()-start,3),round(waits,3),flush=True)

with tempfile.TemporaryDirectory(dir=os.environ["CHECK_DIR"]) as tmp:
    root = Path(tmp)
    fixtures.generate(root)
    tail = sorted((root / "Add B and C/C").iterdir())
    assert len(tail) == fixtures.TAIL
    for _ in range(2):
        run(tail,os.cpu_count())
