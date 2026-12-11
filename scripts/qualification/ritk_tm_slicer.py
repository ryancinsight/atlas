"""Run inside a fresh Slicer application; only synthetic fixtures are imported."""
import json
import os
from pathlib import Path
import sys
import traceback

import numpy as np
import slicer
import vtk
from DICOMLib import DICOMUtils


def qualify(folder):
    expected = np.arange(100, 160, dtype=np.uint16).reshape(3, 4, 5)
    expected_ras = np.diag([-0.75, -0.5, 2.0, 1.0])
    with DICOMUtils.TemporaryDICOMDatabase() as db:
        DICOMUtils.importDicom(str(folder), db)
        patients = db.patients()
        assert len(patients) == 1
        ids = DICOMUtils.loadPatientByUID(patients[0])
        nodes = [slicer.mrmlScene.GetNodeByID(node_id) for node_id in ids]
        volumes = [node for node in nodes if node and node.IsA("vtkMRMLScalarVolumeNode")]
        assert len(volumes) == 1, "expected exactly one acquired CT stack"
        volume = volumes[0]
        np.testing.assert_array_equal(slicer.util.arrayFromVolume(volume), expected)
        matrix = vtk.vtkMatrix4x4()
        volume.GetIJKToRASMatrix(matrix)
        observed = np.array([[matrix.GetElement(i, j) for j in range(4)] for i in range(4)])
        np.testing.assert_allclose(observed, expected_ras, rtol=0, atol=1e-6)
        assert volume.GetAttribute("DICOM.instanceUIDs").split() == [
            f"2.25.{1234600 + i}" for i in range(3)
        ]
        slicer.mrmlScene.RemoveNode(volume)
        return {"shape_zyx": list(expected.shape), "ijk_to_ras": observed.tolist()}


try:
    root = Path(os.environ["ATLAS_RITK_FIXTURES"])
    result = {"version": str(slicer.app.applicationVersion),
              "source": qualify(root / "source"), "repaired": qualify(root / "repaired")}
    (root / "slicer-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
except Exception:
    traceback.print_exc()
    sys.exit(1)
else:
    sys.exit(0)
