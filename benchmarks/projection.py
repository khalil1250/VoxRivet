"""Cross-check exported PBR samples against the closest original sparse voxel centres."""

import sys
from io import BytesIO

import numpy as np
from PIL import Image
from safetensors import safe_open
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

from assetgen import glb
from assetgen.diagnostics import seams
from benchmarks.run import CASES, ROOT, WORK, digest, read, write


def check(path, tree, colors):
    doc, blob = glb.read_glb(path)
    (prim,) = doc["meshes"][0]["primitives"]
    pbr = doc["materials"][prim["material"]]["pbrMetallicRoughness"]

    def attr(idx, w):
        a = doc["accessors"][idx]
        b = doc["bufferViews"][a["bufferView"]]
        dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[a["componentType"]]
        start = b.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(blob, dtype=dtype, count=w * a["count"], offset=start).reshape(-1, w)

    def texture(slot):
        i = doc["textures"][pbr[slot]["index"]]["source"]
        view = doc["bufferViews"][doc["images"][i]["bufferView"]]
        start = view.get("byteOffset", 0)
        with Image.open(BytesIO(blob[start : start + view["byteLength"]])) as image:
            return np.asarray(image.convert("RGB"))

    vertices = attr(prim["attributes"]["POSITION"], 3)
    uv = attr(prim["attributes"]["TEXCOORD_0"], 2)
    faces = attr(prim["indices"], 1).reshape(-1, 3)
    base = texture("baseColorTexture")
    orm = texture("metallicRoughnessTexture")
    tri = vertices[faces]
    # One point per GLB triangle. Include the same points with UV V reversed as a negative control.
    distance, index = tree.query(tri.mean(axis=1), k=1, workers=2)
    ref = colors[index, :5].astype(np.float32).clip(0, 1) * 255
    texel = uv[faces].mean(axis=1)[:, ::-1]

    def sample(image, coords, channels):
        ij = (coords * image.shape[:2] - 0.5).T
        return np.stack(
            [
                map_coordinates(image[:, :, ch], ij, output=np.float32, order=1, mode="nearest")
                for ch in channels
            ],
            axis=1,
        )

    actual = np.column_stack((sample(base, texel, (0, 1, 2)), sample(orm, texel, (2, 1))))
    error = np.abs(actual - ref)
    inverted = texel.copy()
    inverted[:, 0] = 1 - inverted[:, 0]
    wrong = np.abs(sample(base, inverted, (0, 1, 2)) - ref[:, :3])
    return dict(
        method="closest voxel centre to each GLB triangle centroid, absolute difference on 0..255",
        samples=len(index),
        nearest_distance_p95=float(np.percentile(distance, 95)),
        base_color=float(error[:, :3].mean()),
        metallic=float(error[:, 3].mean()),
        roughness=float(error[:, 4].mean()),
        flipped_v_control=float(wrong.mean()),
    ), seams(vertices, faces, uv, base)


def measure(name):
    folder = ROOT / name
    source = read(folder / "source.json")
    path = WORK / "output/sources" / (source["key"] + ".safetensors")
    if digest(path) != source["sha256"]:
        raise ValueError(f"{name}: source changed")
    with safe_open(str(path), framework="numpy") as data:
        points = data.get_tensor("coords")[:, -3:].astype(np.float64)
        points += 0.5
        points /= int(data.get_tensor("resolution"))
        points -= 0.5
        tree = cKDTree(points, leafsize=32)
        colors = data.get_tensor("colors")
        for receipt in folder.glob("*/report.json"):
            if receipt.parent.name == "E":  # Archived variant
                continue
            rec = read(receipt)
            if not rec.get("source_sha256"):
                continue
            model = receipt.with_name("model.glb")
            if source["sha256"] != rec["source_sha256"] or digest(model) != rec["sha256"]:
                raise ValueError(f"{receipt}: source or GLB changed")
            rec["projection"], rec["exported"]["uv"]["seam_rgb"] = check(model, tree, colors)
            write(receipt, rec)
    print("Checked PBR", name, flush=True)


if __name__ == "__main__":
    for case in CASES:
        if not sys.argv[1:] or case[0] in sys.argv[1:]:
            measure(case[0])
