"""Compare the head-case executable with the published MCML three-layer sample."""
import argparse
import csv
import json
import math
import subprocess
import tempfile
from pathlib import Path

# Wang, Jacques and Zheng, sample.mco, https://omlc.org/software/mc/mcml/mcml-src/sample.mco
REFERENCE = {"diffuse_reflectance": 0.237544, "absorption": 0.641594, "transmission": 0.0964896}
WAVELENGTHS = (680, 808, 1064)


def prepare(root):
    results, work = root / "results", root / "work"
    results.mkdir()
    work.mkdir()
    # Layer widths of 1, 1 and 2 mm. Lossless, air-index detector planes score
    # reflected and transmitted packets separately with the two first-entry tallies.
    column = bytearray(208)
    column[4:10] = bytes([6 | 16, 1, 2, 3, 3, 4])
    with (work / "labels.bin").open("wb") as volume:
        for _ in range(512):
            volume.write(column * 512)
    with (work / "depth.bin").open("wb") as depth:
        depth.truncate(512 * 512 * 208)
    # MCML tabulates inverse centimetres. Atlas accepts inverse millimetres.
    tissues = [[0.1, 10, 0.9], [0.1, 1, 0], [0.2, 1, 0.7]] + [[0, 0, 0]] * 3
    model = {"coefficients": [tissues] * 3, "refractive_indices": [1.37] * 3 + [1.] * 3}
    (results / "model.json").write_text(json.dumps(model))
    with (results / "contacts.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow("fit_deg panel nm sim_x_mm sim_y_mm sim_z_mm dx dy dz".split())
        for i in range(228):
            # A laterally uniform slab is invariant under a transverse translation.
            writer.writerow([68, i // 6 + 1, WAVELENGTHS[(i // 2) % 3],
                             128 + (i % 16) / 32, 128 + (i // 16) / 32, 5, 0, 0, 1])


def compare(binary):
    packets_per_source = 4400
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        prepare(root)
        subprocess.run([binary, "68", "1", str(packets_per_source)], cwd=root, check=True)
        counts = dict.fromkeys(REFERENCE, 0)
        for wavelength in WAVELENGTHS:
            data = json.loads((root / f"results/fit68_{wavelength}.json").read_text())
            escape, absorbed, transmitted, reflected = data["batches"][0]["counts"][:4]
            assert escape == transmitted + reflected, "escape bypassed a detector plane"
            assert absorbed + escape == data["emitters_per_band"] * packets_per_source
            counts["diffuse_reflectance"] += reflected
            counts["absorption"] += absorbed
            counts["transmission"] += transmitted
    launched = sum(counts.values())
    # Atlas launches inside the first layer. MCML reports fractions per packet
    # incident from air, including the loss at the initial normal-incidence face.
    specular = ((1.37 - 1) / (1.37 + 1)) ** 2
    print(f"{launched:,} packets, entry specular fraction {specular:.7f}")
    # Treat the printed MCML fractions as fixed nominal regression targets.
    # A Hoeffding bound per binary outcome plus a union bound over three scores
    # gives a simultaneous 99.9% sampling allowance for the Atlas analog run.
    # MCML does not publish its sample variances; this is a regression screen.
    allowance = (1 - specular) * math.sqrt(math.log(2 * len(counts) / 0.001) / (2 * launched))
    for name, count in counts.items():
        value = (1 - specular) * count / launched
        print(f"{name}: Atlas {value:.7f}, MCML {REFERENCE[name]:.7f}, "
              f"difference {100 * (value - REFERENCE[name]):+.4f} percentage points")
        if abs(value - REFERENCE[name]) > allowance:
            raise ValueError(f"{name} differs from the MCML nominal by more than {allowance:.7f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compare(parser.parse_args().binary.resolve())
