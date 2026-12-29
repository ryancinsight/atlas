"""Add timing observations to the synthetic verifier without changing assertions."""
from pathlib import Path

path = Path("ritk/scripts/qualify_study/viewer.py")
source = path.read_text(encoding="utf-8")
marker = "            self.last = frame\n"
assert source.count(marker) == 1
source = source.replace(marker, marker + '''            # Only measure the synthetic client's status and assigned panes.
            import hashlib
            if description == "next-headers" and time.monotonic() >= getattr(self, "next_sample", 0):
                self.next_sample = time.monotonic() + 0.5
                import ctypes as c
                kernel = c.WinDLL("kernel32",use_last_error=True)
                kernel.OpenProcess.restype = c.c_void_p
                # PROCESS_QUERY_LIMITED_INFORMATION for the synthetic viewer only.
                process = c.c_void_p(kernel.OpenProcess(0x1000,False,self.pid))
                if process:
                    io = (c.c_ulonglong * 6)()
                    start, end, sys, cpu = (c.c_ulonglong() for _ in range(4))
                    try:
                        if (kernel.GetProcessIoCounters(process,c.byref(io))
                            and kernel.GetProcessTimes(process,c.byref(start),c.byref(end),c.byref(sys),c.byref(cpu))):
                            print("work",time.monotonic_ns() // 1000000,io[0],io[3],(cpu.value+sys.value)//10000,flush=True)
                    finally:
                        kernel.CloseHandle(process)
            prefix, status = (hashlib.sha256(frame.crop((12, 678, edge, 704)).tobytes()).hexdigest()[:12]
                              for edge in (52, 410))
            sample = (description, prefix, status,
                      frame.getpixel((84, 444)) == (38, 45, 54),
                      frame.getpixel((380, 326))[0], frame.getpixel((780, 326))[0])
            if sample != getattr(self, "prior", None):
                self.prior = sample
                print("client", time.monotonic_ns() // 1000000, *sample, flush=True)
''')
# Keep the original timeout failure. Observe the passive state before
# sending a single probe to the owned window, and still raise the timeout.
marker = "        return wait(description, probe)"
assert source.count(marker) == 1
source = source.replace(marker, """        try:
            return wait(description, probe)
        except TimeoutError:
            if description == 'next-headers':
                for i in range(60):
                    if i == 40 and owned_by(self.hwnd,self.pid):
                        print("post-timeout event",flush=True)
                        gui.PostMessage(self.hwnd, wc.WM_MOUSEMOVE, 0, (300 << 16) | 300)
                    probe()
                    time.sleep(0.25)
            raise""")
path.write_text(source,encoding="utf-8")
