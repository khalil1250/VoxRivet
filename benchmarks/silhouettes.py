"""Compare projected occupancy of the original decoder mesh and actual GLB triangles."""

import sys

import numpy as np
from numba import njit
from safetensors import safe_open

from assetgen import glb
from benchmarks.run import CASES, ROOT, WORK, digest, read, write

# Y-up glTF. Blender's vertical camera rolls 180 degrees at the pole.
VIEWS = ("front", "back", "left", "right", "three_quarter", "top")
SIZE = 768
SPAN = 1.48


def basis():
    radius = np.hypot(0.74, 1)
    right = np.array([1.0, 0, -0.74]) / radius
    camera = np.array([0.74, 0.35, 1.0])
    up = np.cross(camera / np.linalg.norm(camera), right)
    x, y, z = np.eye(3)
    return np.array([(x, y), (-x, y), (z, y), (-z, y), (right, up), (-x, z)], dtype=np.float32)


@njit(cache=True)
def raster(v, f, frame):
    mask = np.zeros((SIZE, SIZE), np.uint8)
    xy = np.empty((len(v), 2), np.float32)
    for i in range(len(v)):
        for k in range(2):
            xy[i, k] = (SIZE - 1) * 0.5 + (
                v[i, 0] * frame[k, 0] + v[i, 1] * frame[k, 1] + v[i, 2] * frame[k, 2]
            ) * SIZE / SPAN
    for face in f:
        ax, ay = xy[face[0]]
        bx, by = xy[face[1]]
        cx, cy = xy[face[2]]
        x0 = max(0, int(np.ceil(min(ax, bx, cx))))
        x1 = min(SIZE, int(np.floor(max(ax, bx, cx))) + 1)
        if x1 <= x0:
            continue
        y0 = max(0, int(np.ceil(min(ay, by, cy))))
        y1 = min(SIZE, int(np.floor(max(ay, by, cy))) + 1)
        for j in range(y0, y1):
            for i in range(x0, x1):
                if mask[j, i]:
                    continue
                d1 = (bx - ax) * (j - ay) - (by - ay) * (i - ax)
                d2 = (cx - bx) * (j - by) - (cy - by) * (i - bx)
                d3 = (ax - cx) * (j - cy) - (ay - cy) * (i - cx)
                if min(d1, d2, d3) >= 0 or max(d1, d2, d3) <= 0:
                    mask[j, i] = 1
    return mask


def project(v, f):
    return np.stack([raster(v, f, frame) for frame in basis()]).astype(bool)


def glb_masks(path):
    doc, buf = glb.read_glb(path)
    (prim,) = doc["meshes"][0]["primitives"]

    def array(i):
        item = doc["accessors"][i]
        view = doc["bufferViews"][item["bufferView"]]
        dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[item["componentType"]]
        return np.frombuffer(
            buf,
            dtype=dtype,
            offset=view.get("byteOffset", 0) + item.get("byteOffset", 0),
            count=view["byteLength"] // 4 if dtype != "<u2" else view["byteLength"] // 2,
        ).reshape(-1, 3)

    return project(array(prim["attributes"]["POSITION"]), array(prim["indices"]))


def evaluate(name):
    folder = ROOT / name
    meta = read(folder / "source.json")
    cache = WORK / "output/sources" / (meta["key"] + ".safetensors")
    if digest(cache) != meta["sha256"]:
        raise ValueError(f"{name}: invalid source")
    masks = folder / ("silhouettes-" + meta["sha256"][:12] + ".npz")
    if not masks.exists():
        with safe_open(str(cache), framework="numpy") as src:
            ref = project(src.get_tensor("vertices")[0], src.get_tensor("faces")[0])
        np.savez_compressed(masks, ref=ref)
    else:
        with np.load(masks) as saved:
            ref = saved["ref"]
    for path in folder.glob("*/report.json"):
        if path.parent.name == "E":  # Archived variant
            continue
        rec = read(path)
        if not rec.get("source_sha256"):
            continue
        if rec["source_sha256"] != meta["sha256"] or rec["sha256"] != digest(
            path.with_name("model.glb")
        ):
            raise ValueError(f"{path}: mismatched inputs")
        result = glb_masks(path.with_name("model.glb"))
        areas = ref.sum(axis=(1, 2))
        if not areas.all():
            raise ValueError(f"{path}: empty reference silhouette")
        iou = (ref & result).sum(axis=(1, 2)) / (ref | result).sum(axis=(1, 2))
        lost = (ref & ~result).sum(axis=(1, 2)) / areas
        added = (result & ~ref).sum(axis=(1, 2)) / areas
        rec["silhouette"] = dict(
            grid=SIZE,
            span=SPAN,
            mean_iou=float(iou.mean()),
            minimum_iou=float(iou.min()),
            views={
                k: dict(iou=float(i), lost=float(missing), added=float(a))
                for k, i, missing, a in zip(VIEWS, iou, lost, added, strict=True)
            },
        )
        write(path, rec)
    print("Projected", name, flush=True)


if __name__ == "__main__":
    for case in CASES:
        if not sys.argv[1:] or case[0] in sys.argv[1:]:
            evaluate(case[0])
