"""Audit AssetGen's single-primitive GLBs. Never repair the geometry being measured."""

import json
from io import BytesIO

import numpy as np
from numba import njit
from PIL import Image

from assetgen import glb
from comfy_nodes.assetgen_nodes.geometry import rows, topology


@njit(cache=True)
def coverage(triangles, size):
    """Count strict triangle interiors at texel centres, excluding coincident borders."""
    mask = np.zeros((size, size), np.uint8)
    for t in triangles:
        ax, ay = t[0]
        bx, by = t[1]
        cx, cy = t[2]
        for j in range(max(0, int(min(ay, by, cy))), min(size, int(max(ay, by, cy)) + 1)):
            for i in range(max(0, int(min(ax, bx, cx))), min(size, int(max(ax, bx, cx)) + 1)):
                x, y = i + 0.5, j + 0.5
                d1 = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
                d2 = (cx - bx) * (y - by) - (cy - by) * (x - bx)
                d3 = (ax - cx) * (y - cy) - (ay - cy) * (x - cx)
                if min(d1, d2, d3) > 0 or max(d1, d2, d3) < 0:
                    mask[j, i] = min(2, mask[j, i] + 1)
    return int(np.count_nonzero(mask)), int(np.count_nonzero(mask == 2))


def seams(vertices, faces, uv, image):
    """Bilinear sRGB differences across pairs of split UV edge midpoints."""
    from scipy.ndimage import map_coordinates

    _, weld = np.unique(rows(vertices + 0.0), return_inverse=True)
    a, b = faces.ravel(), faces[:, [1, 2, 0]].ravel()
    x, y = weld.ravel()[a], weld.ravel()[b]
    edge = np.minimum(x, y).astype(np.int64) * len(vertices) + np.maximum(x, y)
    order = edge.argsort()
    _, first, counts = np.unique(edge[order], return_index=True, return_counts=True)
    ix = first[counts == 2]
    i, j = order[ix], order[ix + 1]
    midpoint = (uv[a] + uv[b]) * 0.5
    split = np.linalg.norm(midpoint[i] - midpoint[j], axis=1) > 1e-6
    if not split.any():
        return dict(samples=0, mean=None, p95=None)

    def sample(k, flip=False, pixels=image):
        p = midpoint[k[split]].copy()
        if flip:
            p[:, 1] = 1 - p[:, 1]
        coords = (p[:, ::-1] * pixels.shape[:2] - 0.5).T
        return np.array(
            [
                map_coordinates(pixels[:, :, ch], coords, output=np.float32, order=1, mode="nearest")
                for ch in range(3)
            ]
        )

    d = np.abs(sample(i) - sample(j)).mean(0)
    result = dict(
        samples=len(d),
        mean=float(d.mean()),
        p95=float(np.percentile(d, 95)),
        flipped_v_control=float(np.abs(sample(i, True) - sample(j, True)).mean()),
    )
    for level in (2, 3):
        mip = np.asarray(Image.fromarray(image).reduce(2**level))
        result[f"mip{level}_mean"] = float(np.abs(sample(i, pixels=mip) - sample(j, pixels=mip)).mean())
    return result


def audit_glb(path):
    doc, blob = glb.read_glb(path)
    (mesh,) = doc["meshes"]
    (prim,) = mesh["primitives"]
    attrs = prim["attributes"]

    def attr(index, width):
        a = doc["accessors"][index]
        view = doc["bufferViews"][a["bufferView"]]
        dtype = np.dtype({5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]])
        return np.ndarray(
            (a["count"], width),
            dtype,
            blob,
            offset=view.get("byteOffset", 0) + a.get("byteOffset", 0),
            strides=(view.get("byteStride", width * dtype.itemsize), dtype.itemsize),
        )

    v = attr(attrs["POSITION"], 3)
    f = attr(prim["indices"], 1).reshape(-1, 3)
    metrics = topology(v, f, seams=True, markers=True)
    warnings = []
    if "NORMAL" in attrs:
        normals = attr(attrs["NORMAL"], 3)
        metrics["invalid_normals"] = int(
            (~np.isclose(np.linalg.norm(normals, axis=1), 1.0, atol=0.01)).sum()
        )
    else:
        metrics["invalid_normals"] = None
        warnings.append("NORMAL missing")
    material = doc.get("materials", [])[prim["material"]] if "material" in prim else {}
    pbr = material.get("pbrMetallicRoughness", {})
    textures, decoded = {}, {}
    for key in ("baseColor", "metallicRoughness", "normal", "occlusion"):
        try:
            slot = (pbr if key in ("baseColor", "metallicRoughness") else material)[key + "Texture"]
            i = doc["textures"][slot["index"]]["source"]
            if i not in decoded:
                view = doc["bufferViews"][doc["images"][i]["bufferView"]]
                start = view.get("byteOffset", 0)
                with Image.open(BytesIO(blob[start : start + view["byteLength"]])) as image:
                    image.load()
                    decoded[i] = image.convert("RGB")
            img = decoded[i]
            valid = slot.get("texCoord", 0) == 0 and "TEXCOORD_0" in attrs
            textures[key] = dict(
                valid=valid,
                size=list(img.size),
                ranges=img.getextrema(),
                space="sRGB" if key == "baseColor" else "linear",
            )
            if key == "baseColor":
                base = np.asarray(img)
        except (IndexError, KeyError, ValueError, OSError) as exc:
            textures[key] = dict(valid=False, error=str(exc))
        if not textures[key]["valid"]:
            warnings.append("Missing or invalid PBR texture: " + key)
    metrics.update(textures=textures, uv=None, warnings=warnings)
    if "TEXCOORD_0" in attrs:
        uv = attr(attrs["TEXCOORD_0"], 2)
        if not np.isfinite(uv).all():
            warnings.append("Non-finite UVs")
            return metrics
        size = min(2048, textures["baseColor"].get("size", [1024])[0])
        occupied, overlap = coverage(uv[f].astype(np.float64) * size, size)
        seam_count = len(np.unique(rows(np.column_stack((v, uv)) + 0.0))) - metrics["geometric_vertices"]
        metrics["uv"] = dict(
            coverage=occupied / size**2,
            overlap=overlap / size**2,
            sample_grid=size,
            out_of_range=int(((uv < 0) | (uv > 1)).any(1).sum()),
            seam_vertices=seam_count,
        )
        if textures["baseColor"]["valid"]:
            metrics["uv"]["seam_rgb"] = seams(v, f, uv, base)
        if overlap or metrics["uv"]["out_of_range"]:
            warnings.append("UV overlap or out-of-range coordinates")
    for key in (
        "duplicate_faces",
        "non_manifold_edges",
        "degenerate_faces",
        "invalid_normals",
        "inconsistent_edges",
    ):
        if metrics[key]:
            warnings.append(f"{key} = {metrics[key]}")
    if metrics["internal_surfaces"]["detected"]:
        warnings.append("Possible nested shell. Check whether intentional.")
    return metrics


def from_history(entry):
    return {k: json.loads(entry["outputs"][k]["analysis"][0]) for k in ("before", "after")}


def report(path, stages, params):
    exported = audit_glb(path)
    warnings = exported.pop("warnings")
    source = stages["before"]
    change = [
        (new / old - 1) * 100 if old else None
        for old, new in zip(source["dimensions"], exported["dimensions"], strict=True)
    ]
    if any(x is not None and abs(x) > 2 for x in change):
        warnings.append("Dimension change exceeds 2%")
    if params["padding"] < 2:
        warnings.append("Less than two texels of UV padding. Inspect mip levels.")
    if params["preserve"] and exported["components"] < source["components"]:
        warnings.append("Component count decreased despite preservation")
    return dict(**stages, exported=exported, dimension_change_pct=change, warnings=warnings)
