"""Synthetic-only viewer interoperability qualification on owner-controlled runners.

No application installation, clinical-file discovery, patient database changes, or
RadiAnt GUI launch. The Slicer test uses a temporary database in a new instance.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

CT = "1.2.840.10008.5.1.4.1.1.2"
TS = "1.2.840.10008.1.2.1"
STUDY = "2.25.1234568"
SERIES = "2.25.1234567"
FRAME = "2.25.1234569"
CASES = (
    ("z.dcm", "12:00:00.5", "120000.5"),
    ("m.dcm", "1:2:3.", "010203"),
    ("a.dcm", "120001.1234560", "120001.123456"),
)


def element(group, tag, vr, value):
    if isinstance(value, str):
        value = value.encode("ascii")
        if len(value) % 2:
            value += b"\0" if vr == "UI" else b" "
    if vr in ("OB", "OW", "SQ", "UN"):
        return struct.pack("<HH2s2xI", group, tag, vr.encode(), len(value)) + value
    return struct.pack("<HH2sH", group, tag, vr.encode(), len(value)) + value


def make_slice(index, clock):
    sop = f"2.25.{1234600 + index}"
    meta = b"".join(
        element(2, tag, vr, value)
        for tag, vr, value in [
            (1, "OB", b"\0\1"), (2, "UI", CT), (3, "UI", sop),
            (0x10, "UI", TS), (0x12, "UI", "2.25.1234599"),
            (0x13, "SH", "ATLAS_TEST"),
        ]
    )
    ds = [
        (8, 8, "CS", "ORIGINAL\\PRIMARY\\AXIAL"),
        (8, 0x16, "UI", CT), (8, 0x18, "UI", sop),
        (8, 0x20, "DA", "20260101"), (8, 0x21, "DA", "20260101"),
        (8, 0x23, "DA", "20260101"), (8, 0x30, "TM", "102030"),
        (8, 0x31, "TM", "102031"), (8, 0x33, "TM", clock),
        (8, 0x50, "SH", ""), (8, 0x60, "CS", "CT"),
        (8, 0x70, "LO", "ATLAS_SYNTHETIC"),
        (8, 0x90, "PN", ""), (8, 0x1030, "LO", "Synthetic TM study"),
        (8, 0x103E, "LO", "Synthetic axial CT"),
        (0x10, 0x10, "PN", "Synthetic^Fixture"),
        (0x10, 0x20, "LO", "SYNTHETIC"),
        (0x10, 0x30, "DA", ""), (0x10, 0x40, "CS", ""),
        (0x18, 0x50, "DS", "2"), (0x18, 0x60, "DS", "120"),
        (0x18, 0x5100, "CS", "HFS"),
        (0x20, 0xD, "UI", STUDY), (0x20, 0xE, "UI", SERIES),
        (0x20, 0x10, "SH", "1"), (0x20, 0x11, "IS", "1"),
        (0x20, 0x13, "IS", str(index + 1)),
        (0x20, 0x32, "DS", f"0\\0\\{2 * index}"),
        (0x20, 0x37, "DS", "1\\0\\0\\0\\1\\0"),
        (0x20, 0x52, "UI", FRAME), (0x20, 0x1040, "LO", ""),
        (0x28, 4, "CS", "MONOCHROME2"), (0x28, 0x30, "DS", "0.5\\0.75"),
        (0x28, 0x1052, "DS", "0"), (0x28, 0x1053, "DS", "1"),
        (0x28, 0x1054, "LO", "HU"),
    ]
    for tag, value in [(2, 1), (0x10, 4), (0x11, 5),
                       (0x100, 16), (0x101, 16), (0x102, 15), (0x103, 0)]:
        ds.append((0x28, tag, "US", struct.pack("<H", value)))
    pixels = struct.pack("<20H", *range(100 + index * 20, 120 + index * 20))
    ds.append((0x7FE0, 0x10, "OW", pixels))
    return (
        bytes(128) + b"DICM" + element(2, 0, "UL", struct.pack("<I", len(meta)))
        + meta + b"".join(element(*row) for row in sorted(ds))
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def installed_apps():
    slicer_candidates = []
    radiant_candidates = []
    for name in ("Slicer", "Slicer.exe"):
        found = shutil.which(name)
        if found:
            slicer_candidates.append(Path(found))
    if sys.platform == "darwin":
        slicer_candidates.extend(Path("/Applications").glob("Slicer*.app/Contents/MacOS/Slicer"))
    elif os.name == "nt":
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            root = os.environ.get(key)
            if not root:
                continue
            root = Path(root)
            for pattern in ("Slicer*/Slicer.exe", "slicer.org/Slicer*/Slicer.exe"):
                slicer_candidates.extend(root.glob(pattern))
            for pattern in ("RadiAntViewer*/RadiAntViewer.exe", "RadiAnt DICOM Viewer*/RadiAntViewer.exe"):
                radiant_candidates.extend(root.glob(pattern))
        found = shutil.which("RadiAntViewer.exe")
        if found:
            radiant_candidates.append(Path(found))
    return (
        next((p for p in slicer_candidates if p.is_file()), None),
        any(p.is_file() for p in radiant_candidates),
    )


def main():
    ritk = Path(sys.argv[1]).resolve()
    root = Path(sys.argv[2]).resolve()
    root.mkdir(exist_ok=False)
    source, repaired = root / "source", root / "repaired"
    source.mkdir()
    for index, (name, raw, _) in enumerate(CASES):
        (source / name).write_bytes(make_slice(index, raw))
    original = {name: digest(source / name) for name, _, _ in CASES}
    target = Path(json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"],
        cwd=ritk, text=True
    ))["target_directory"])
    executable = target / "release" / "examples" / (
        "repair_dicom_study.exe" if os.name == "nt" else "repair_dicom_study"
    )
    result = subprocess.run(
        [str(executable), str(source), str(repaired)],
        check=True, capture_output=True, text=True,
    )
    print(result.stdout)
    assert "instances=3 repaired=3 rewritten_times=3 unresolved_times=0" in result.stdout
    for name, _, expected in CASES:
        assert digest(source / name) == original[name]
        assert element(8, 0x33, "TM", expected) in (repaired / name).read_bytes()
    (root / "fixture-manifest.json").write_text(json.dumps({
        "synthetic": True, "series_uid": SERIES, "shape_zyx": [3, 4, 5],
        "spacing_xyz_mm": [0.75, 0.5, 2.0], "pixel_range": [100, 159],
        "cases": CASES, "source_sha256": original,
    }, indent=2), encoding="utf-8")
    slicer_exe, radiant = installed_apps()
    status = {"slicer_detected": slicer_exe is not None,
              "radiant_detected": radiant, "slicer_result": "not-installed"}
    try:
        if slicer_exe:
            env = dict(os.environ, ATLAS_RITK_FIXTURES=str(root))
            script = Path(__file__).with_name("ritk_tm_slicer.py").resolve()
            status["slicer_result"] = "not-qualified"
            result = subprocess.run([
                str(slicer_exe), "--disable-settings", "--testing",
                "--no-splash", "--no-main-window", "--python-script", str(script)
            ], env=env, timeout=240, capture_output=True, text=True)
            status["slicer_exit_code"] = result.returncode
            # Application startup logs may include local paths. Retain only
            # the synthetic result, exit status and capability flag.
            if result.returncode or not (root / "slicer-result.json").is_file():
                raise RuntimeError("Slicer did not complete the synthetic volume assertions")
            status["slicer_result"] = "passed"
    finally:
        (root / "viewer-capabilities.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
        print(json.dumps(status))
    # RadiAnt is not launched on an unattended desktop. The artifact provides
    # actual original and RITK-repaired files for manual visual verification.


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        slicer_exe, radiant = installed_apps()
        print(json.dumps({"slicer_detected": slicer_exe is not None,
                          "radiant_detected": radiant}))
    else:
        main()
