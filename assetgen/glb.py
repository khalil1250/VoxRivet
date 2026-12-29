"""GLB helpers, standard library only: read, summarise, and bake real-world size and a floor pivot.

TRELLIS.2 returns every object normalised to about one unit and centred on the origin. Unreal's
Interchange glTF import bakes node transforms into the mesh, so a uniform scale and a translation
written on the root node give a mesh that is the right size in centimetres with its pivot at the
centre of the base.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path


def read_glb(path: Path) -> tuple[dict, bytes]:
    data = Path(path).read_bytes()
    if len(data) < 12:
        raise ValueError(f"Truncated GLB header: {path}")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if length != len(data):
        raise ValueError(f"GLB length mismatch: {path}")
    if magic != b"glTF" or version != 2:
        raise ValueError(f"{path} is not a glTF 2.0 binary")
    offset, doc, blob = 12, None, b""
    while offset < len(data):
        if len(data) - offset < 8:
            raise ValueError(f"Truncated GLB chunk header: {path}")
        size, kind = struct.unpack_from("<I4s", data, offset)
        if size % 4 or size > len(data) - offset - 8:
            raise ValueError(f"Invalid GLB chunk length: {path}")
        chunk = data[offset + 8 : offset + 8 + size]
        if kind == b"JSON":
            doc = json.loads(chunk.decode("utf-8"))
        elif kind == b"BIN\x00":
            blob = chunk
        offset += 8 + size
    if doc is None:
        raise ValueError(f"{path} has no JSON chunk")
    return doc, blob


def write_glb(path: Path, doc: dict, blob: bytes) -> None:
    payload = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    blob += b"\x00" * (-len(blob) % 4)
    total = 12 + 8 + len(payload) + 8 + len(blob)
    with Path(path).open("wb") as handle:
        handle.write(struct.pack("<4sII", b"glTF", 2, total))
        handle.write(struct.pack("<I4s", len(payload), b"JSON") + payload)
        handle.write(struct.pack("<I4s", len(blob), b"BIN\x00") + blob)


def bounds(doc: dict) -> tuple[list[float], list[float]]:
    """Axis-aligned bounds of every primitive's POSITION accessor, in glTF units (metres, +Y up)."""
    lo, hi = [1e30] * 3, [-1e30] * 3
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            accessor = doc["accessors"][prim["attributes"]["POSITION"]]
            lo = [min(a, b) for a, b in zip(lo, accessor["min"], strict=True)]
            hi = [max(a, b) for a, b in zip(hi, accessor["max"], strict=True)]
    return lo, hi


def _image_size(buf: bytes) -> tuple[int, int] | None:
    if buf[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", buf[16:24])
    if buf[:2] == b"\xff\xd8":
        i = 2
        while i < len(buf):
            if buf[i] != 0xFF:
                i += 1
                continue
            if buf[i + 1] in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", buf[i + 5 : i + 9])
                return width, height
            i += 2 + struct.unpack(">H", buf[i + 2 : i + 4])[0]
    return None


def summarise(path: Path) -> list[str]:
    doc, blob = read_glb(path)
    lines = [
        f"{Path(path).name}: {Path(path).stat().st_size / 1e6:.2f} MB, generator {doc['asset'].get('generator')}"
    ]
    accessors = doc.get("accessors", [])
    triangles = vertices = 0
    for index, mesh in enumerate(doc.get("meshes", [])):
        for sub, prim in enumerate(mesh["primitives"]):
            count = accessors[prim["attributes"]["POSITION"]]["count"]
            tris = accessors[prim["indices"]]["count"] // 3 if "indices" in prim else count // 3
            triangles, vertices = triangles + tris, vertices + count
            lines.append(
                f"  mesh {index}.{sub}: {tris:,} triangles, {count:,} vertices, "
                f"attributes {sorted(prim['attributes'])}, material {prim.get('material')}"
            )
    if triangles:
        root = doc["nodes"][doc["scenes"][doc.get("scene", 0)]["nodes"][0]]
        scale = root.get("scale", [1, 1, 1])[0]
        points = positions(doc, blob)
        qx, qy, qz, qw = root.get("rotation", [0.0, 0.0, 0.0, 1.0])
        if (qx, qy, qz) != (0.0, 0.0, 0.0):

            def turn(p):  # v' = v + 2w(q x v) + 2 q x (q x v)
                cx, cy, cz = qy * p[2] - qz * p[1], qz * p[0] - qx * p[2], qx * p[1] - qy * p[0]
                return (
                    p[0] + 2 * (qw * cx + qy * cz - qz * cy),
                    p[1] + 2 * (qw * cy + qz * cx - qx * cz),
                    p[2] + 2 * (qw * cz + qx * cy - qy * cx),
                )

            points = [turn(p) for p in points]
        size = [(max(p[i] for p in points) - min(p[i] for p in points)) * scale * 100 for i in range(3)]
        lines.append(
            f"  {triangles:,} triangles in total, size {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} cm "
            f"(width x height x depth), root scale {scale:.4f}"
        )
    views = doc.get("bufferViews", [])
    for index, material in enumerate(doc.get("materials", [])):
        pbr = material.get("pbrMetallicRoughness", {})
        slots = [
            name
            for name, value in (
                ("baseColor", pbr.get("baseColorTexture")),
                ("metallicRoughness", pbr.get("metallicRoughnessTexture")),
                ("normal", material.get("normalTexture")),
                ("occlusion", material.get("occlusionTexture")),
                ("emissive", material.get("emissiveTexture")),
            )
            if value
        ]
        lines.append(f"  material {index}: {', '.join(slots) or 'no textures'}")
    for index, image in enumerate(doc.get("images", [])):
        if "bufferView" in image:
            view = views[image["bufferView"]]
            start = view.get("byteOffset", 0)
            lines.append(
                f"  image {index}: {image.get('mimeType')}, "
                f"{view['byteLength'] / 1e6:.2f} MB, {_image_size(blob[start : start + view['byteLength']])}"
            )
    return lines


def positions(doc: dict, blob: bytes) -> list[tuple[float, float, float]]:
    """Every POSITION of every primitive. Assumes tightly packed float32 vec3, which ComfyUI's exporter writes."""
    out: list[tuple[float, float, float]] = []
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            accessor = doc["accessors"][prim["attributes"]["POSITION"]]
            view = doc["bufferViews"][accessor["bufferView"]]
            if accessor["componentType"] != 5126 or view.get("byteStride", 12) != 12:
                raise ValueError("unsupported POSITION layout")
            start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
            values = struct.unpack_from(f"<{accessor['count'] * 3}f", blob, start)
            out.extend(zip(values[0::3], values[1::3], values[2::3], strict=True))
    return out


def upright_angle(points: list[tuple[float, float, float]]) -> float:
    """Roll about glTF Z, in radians, that stands the longest axis of the front view vertical, heavy end down."""
    count = len(points)
    mx = sum(p[0] for p in points) / count
    my = sum(p[1] for p in points) / count
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    phi = 0.5 * math.atan2(2 * sxy, sxx - syy)
    axis = (math.cos(phi), math.sin(phi))
    projected = [p[0] * axis[0] + p[1] * axis[1] for p in points]
    heavy_on_positive = (sum(projected) / count) > (min(projected) + max(projected)) / 2
    # Send the heavy end to -Y: +axis goes down when it is heavy, up when it is light.
    return (-math.pi / 2 - phi) if heavy_on_positive else (math.pi / 2 - phi)


def fit(
    src: Path,
    dst: Path,
    *,
    height_cm: float | None = None,
    largest_cm: float | None = None,
    anchor: str = "base",
    upright: bool = False,
) -> dict:
    """Write dst with a root-node rotation, scale and translation.

    anchor base puts the bottom centre at the origin. upright first rolls the model about glTF Z so its longest
    axis is vertical with the heavy end down, for long props such as a blade that were drawn at an angle.
    """
    if (height_cm is None) == (largest_cm is None):
        raise ValueError("give exactly one of height_cm and largest_cm")
    target = height_cm if height_cm is not None else largest_cm
    if not math.isfinite(target) or target <= 0:
        raise ValueError("Target size must be finite and positive")
    doc, blob = read_glb(src)
    roots = doc["scenes"][doc.get("scene", 0)]["nodes"]
    if len(roots) != 1:
        raise ValueError(f"expected one root node, found {len(roots)}")
    node = doc["nodes"][roots[0]]
    points = positions(doc, blob)
    if not points:
        raise ValueError("Cannot fit an empty mesh")
    roll = upright_angle(points) if upright else 0.0
    cos, sin = math.cos(roll), math.sin(roll)
    rotated = (
        [(p[0] * cos - p[1] * sin, p[0] * sin + p[1] * cos, p[2]) for p in points] if upright else points
    )
    lo = [min(p[i] for p in rotated) for i in range(3)]
    hi = [max(p[i] for p in rotated) for i in range(3)]
    extent = [h - low for h, low in zip(hi, lo, strict=True)]
    reference = extent[1] if height_cm is not None else max(extent)
    if not math.isfinite(reference) or reference <= 0:
        raise ValueError("Mesh has no usable extent on the requested axis")
    scale = target / 100.0 / reference
    centre = [(h + low) / 2 for h, low in zip(hi, lo, strict=True)]
    floor = lo[1] if anchor == "base" else centre[1]
    node["scale"] = [scale, scale, scale]
    if upright:
        node["rotation"] = [0.0, 0.0, round(math.sin(roll / 2), 8), round(math.cos(roll / 2), 8)]
    node["translation"] = [round(v, 6) for v in (-centre[0] * scale, -floor * scale, -centre[2] * scale)]
    write_glb(dst, doc, blob)
    return {
        "scale": scale,
        "size_cm": [round(e * scale * 100, 1) for e in extent],
        "anchor": anchor,
        "roll_deg": round(math.degrees(roll), 1),
    }
