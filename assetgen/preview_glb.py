"""Software preview of a textured GLB: four orthographic views on one sheet.

A quick look at geometry and baked color in about ten seconds, before an Unreal import. Lambert shading with
a fixed key light, two-sided, base color sampled from the first texture, vertex normals interpolated. It does
not show metallic or roughness, so metals look matte here. Requires NumPy and Pillow.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from assetgen.glb import read_glb

DTYPES = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def accessor(doc: dict, blob: bytes, index: int) -> np.ndarray:
    spec = doc["accessors"][index]
    view = doc["bufferViews"][spec["bufferView"]]
    dtype, width = DTYPES[spec["componentType"]], WIDTH[spec["type"]]
    offset = view.get("byteOffset", 0) + spec.get("byteOffset", 0)
    flat = np.frombuffer(blob, dtype=dtype, count=spec["count"] * width, offset=offset)
    return flat.reshape(spec["count"], width)


def load(path: Path):
    doc, blob = read_glb(path)
    prim = doc["meshes"][0]["primitives"][0]
    pos = accessor(doc, blob, prim["attributes"]["POSITION"]).astype(np.float64)
    nrm = accessor(doc, blob, prim["attributes"]["NORMAL"]).astype(np.float64)
    uv = accessor(doc, blob, prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
    idx = accessor(doc, blob, prim["indices"]).reshape(-1, 3).astype(np.int64)
    texture = None
    base = doc["materials"][prim["material"]]["pbrMetallicRoughness"].get("baseColorTexture")
    if base is not None:
        image = doc["images"][doc["textures"][base["index"]]["source"]]
        view = doc["bufferViews"][image["bufferView"]]
        start = view.get("byteOffset", 0)
        picture = Image.open(io.BytesIO(blob[start : start + view["byteLength"]])).convert("RGB")
        picture.thumbnail((1024, 1024))
        texture = np.asarray(picture, dtype=np.float64) / 255.0
    return pos, nrm, uv, idx, texture


def render(pos, nrm, uv, idx, texture, yaw_deg: float, pitch_deg: float, size: int = 512) -> np.ndarray:
    yaw, pitch = np.radians(yaw_deg), np.radians(pitch_deg)
    ry = np.array([[np.cos(yaw), 0, np.sin(yaw)], [0, 1, 0], [-np.sin(yaw), 0, np.cos(yaw)]])
    rx = np.array([[1, 0, 0], [0, np.cos(pitch), -np.sin(pitch)], [0, np.sin(pitch), np.cos(pitch)]])
    rot = rx @ ry
    centre = (pos.min(0) + pos.max(0)) / 2
    p = (pos - centre) @ rot.T
    n = nrm @ rot.T
    scale = 0.9 * size / max(np.ptp(p[:, 0]), np.ptp(p[:, 1]))
    sx = size / 2 + p[:, 0] * scale
    sy = size / 2 - p[:, 1] * scale
    image = np.full((size, size, 3), 0.36)
    zbuf = np.full((size, size), -1e9)
    light = np.array([0.35, 0.65, 0.68])
    light /= np.linalg.norm(light)
    h, w = (texture.shape[0], texture.shape[1]) if texture is not None else (1, 1)
    for a, b, c in idx:
        x0, x1 = (
            int(max(0, np.floor(min(sx[a], sx[b], sx[c])))),
            int(min(size - 1, np.ceil(max(sx[a], sx[b], sx[c])))),
        )
        y0, y1 = (
            int(max(0, np.floor(min(sy[a], sy[b], sy[c])))),
            int(min(size - 1, np.ceil(max(sy[a], sy[b], sy[c])))),
        )
        if x1 < x0 or y1 < y0:
            continue
        denom = (sy[b] - sy[c]) * (sx[a] - sx[c]) + (sx[c] - sx[b]) * (sy[a] - sy[c])
        if abs(denom) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        l1 = ((sy[b] - sy[c]) * (gx - sx[c]) + (sx[c] - sx[b]) * (gy - sy[c])) / denom
        l2 = ((sy[c] - sy[a]) * (gx - sx[c]) + (sx[a] - sx[c]) * (gy - sy[c])) / denom
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        if not inside.any():
            continue
        depth = l1 * p[a, 2] + l2 * p[b, 2] + l3 * p[c, 2]
        sub = zbuf[y0 : y1 + 1, x0 : x1 + 1]
        win = inside & (depth > sub)
        if not win.any():
            continue
        sub[win] = depth[win]
        normal = (l1[..., None] * n[a] + l2[..., None] * n[b] + l3[..., None] * n[c])[win]
        normal /= np.linalg.norm(normal, axis=1, keepdims=True) + 1e-12
        diffuse = np.clip(np.abs(normal @ light), 0, 1)
        if texture is not None:
            u = (l1 * uv[a, 0] + l2 * uv[b, 0] + l3 * uv[c, 0])[win]
            v = (l1 * uv[a, 1] + l2 * uv[b, 1] + l3 * uv[c, 1])[win]
            colour = texture[
                np.clip((v * (h - 1)).astype(int), 0, h - 1),
                np.clip((u * (w - 1)).astype(int), 0, w - 1),
            ]
        else:
            colour = np.full((win.sum(), 3), 0.7)
        image[y0 : y1 + 1, x0 : x1 + 1][win] = colour * (0.30 + 0.80 * diffuse[:, None])
    return np.clip(image, 0, 1)


def main(path: Path, out: Path) -> None:
    mesh = load(path)
    sheet = np.concatenate([render(*mesh, yaw, 14) for yaw in (0, 50, 110, 200)], axis=1)
    Image.fromarray((sheet * 255).astype(np.uint8)).save(out)
    print("wrote", out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
