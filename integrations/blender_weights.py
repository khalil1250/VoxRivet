"""Controlled Blender automatic weights experiment, in memory. Leaves original GLBs unchanged."""

import hashlib
import json
import math
import sys
import traceback
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

# Hand-placed leg landmarks in normalized glTF space, fixed across all five variants per subject.
# x midline, hip spread, knee spread, ankle spread, knee height and ankle depth.
LANDMARKS = {
    "sana": (0.0, 0.05, 0.064, 0.08, -0.225, -0.022),
    "leo": (0.0, 0.057, 0.085, 0.12, -0.235, -0.035),
    "mei": (-0.018, 0.06, 0.085, 0.115, -0.23, -0.025),
}


def coordinates(mesh):
    a = np.empty(3 * len(mesh.vertices), np.float32)
    mesh.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def run(folder):
    src = folder / "model.glb"
    name = folder.parent.name
    print("BIND", name, folder.name, flush=True)
    mid, hip, knee, ankle, height, depth = LANDMARKS[name]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src), merge_vertices=False)
    (obj,) = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    mesh = obj.data
    # Merge UV splits on a working copy. No decimation or hole repair.
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1.0e-8)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    original = coordinates(mesh)
    armature = bpy.data.armatures.new("Lower body test")
    rig = bpy.data.objects.new("Rig", armature)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(key, a, b, parent=None):
        ed = armature.edit_bones.new(key)
        ed.head, ed.tail = a, b
        if parent:
            ed.parent = parent
        return ed

    main = bone("body", (mid, 0.01, -0.015), (mid, 0.01, 0.42))
    for sign, side in ((1, "L"), (-1, "R")):
        thigh = bone(
            "thigh." + side, (mid + hip * sign, 0.005, -0.015), (mid + knee * sign, 0.005, height), main
        )
        shin = bone("shin." + side, thigh.tail, (mid + ankle * sign, -depth, -0.43), thigh)
        bone("foot." + side, shin.tail, (mid + ankle * sign, -0.067, -0.47), shin)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    rig.select_set(True)
    status = bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    bpy.context.view_layer.update()
    weights = np.array([sum(g.weight for g in v.groups) for v in mesh.vertices])
    zeros = int((weights < 1.0e-6).sum())
    shin = rig.pose.bones["shin.L"]
    pivot = Matrix.Translation(shin.head)
    shin.matrix = pivot @ Matrix.Rotation(math.radians(45), 4, "X") @ pivot.inverted() @ shin.matrix
    bpy.context.view_layer.update()
    posed = coordinates(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data)
    displacement = np.linalg.norm(posed - original, axis=1)
    near = (original[:, 2] < -0.4) & (original[:, 0] > mid)
    opposite = (original[:, 2] < -0.4) & (original[:, 0] < mid)
    edges = np.empty(len(mesh.edges) * 2, np.int32)
    mesh.edges.foreach_get("vertices", edges)
    a, b = edges.reshape(-1, 2).T
    length = np.linalg.norm(original[a] - original[b], axis=1)
    ratio = np.linalg.norm(posed[a] - posed[b], axis=1) / np.maximum(length, 1.0e-8)
    data = dict(
        sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
        blender=bpy.app.version_string,
        vertices=len(original),
        unweighted=zeros,
        operator_status=sorted(status),
        lower_body_bones=7,
        knee_angle=45,
        landmarks=LANDMARKS[name],
        edges=len(length),
        moving_foot_median=float(np.median(displacement[near])),
        static_foot_median=float(np.median(displacement[opposite])),
        stretched_edges=int(((ratio > 2) & (length > 1e-6)).sum()),
        collapsed_edges=int(((ratio < 0.5) & (length > 1e-6)).sum()),
    )
    target = folder / "weights.json"
    target.write_text(json.dumps(data, indent=2, allow_nan=False))
    print(
        "RESULT",
        name,
        folder.name,
        zeros,
        data["moving_foot_median"],
        data["stretched_edges"],
        flush=True,
    )


if __name__ == "__main__":
    root = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    errors = []
    for subject in LANDMARKS:
        for label in "ABCD":
            try:
                run(root / subject / label)
            except Exception:
                errors.append((subject, label))
                traceback.print_exc()
    if errors:
        raise RuntimeError(f"Failed weight trials: {errors}")
