"""Add timing observations to the synthetic verifier without changing assertions."""
from pathlib import Path

path = Path("ritk/scripts/qualify_study/viewer.py")
source = path.read_text(encoding="utf-8")
marker = "            self.last = frame\n"
assert source.count(marker) == 1
source = source.replace(marker, marker + '''            # Only measure the synthetic client's status and assigned panes.
            import hashlib
            prefix, status = (hashlib.sha256(frame.crop((12, 678, edge, 704)).tobytes()).hexdigest()[:12]
                              for edge in (52, 410))
            sample = (description, prefix, status,
                      frame.getpixel((84, 444)) == (38, 45, 54),
                      frame.getpixel((380, 326))[0], frame.getpixel((780, 326))[0])
            if sample != getattr(self, "prior", None):
                self.prior = sample
                print("client", time.monotonic_ns() // 1000000, *sample, flush=True)
''')
path.write_text(source,encoding="utf-8")
