"""Blender background import and contact checks. Usage: blender -b -t 6 -P ... -- <root> [object ...]"""

import hashlib
import json
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

VIEWS = {
    "front": (0, -1, 0),
    "back": (0, 1, 0),
    "left": (-1, 0, 0),
    "right": (1, 0, 0),
    "three_quarter": (0.74, -1, 0.35),
    "top": (0, 0, 1),
}
VERSION = 1


def intersects(mesh):
    # Build on raw Blender geometry. Ignore pairs sharing a position across UV seams.
    v = [tuple(x.co) for x in mesh.vertices]
    f = [tuple(x.vertices) for x in mesh.polygons]
    tree = BVHTree.FromPolygons(v, f, all_triangles=True, epsilon=0.0)
    return sum(
        1
        for i, j in tree.overlap(tree)
        if i < j and not {v[k] for k in f[i]}.intersection(v[k] for k in f[j])
    )


def render(folder):
    src = folder / "model.glb"
    report = folder / "blender.json"
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    if report.exists():
        previous = json.loads(report.read_text())
        if (
            previous["sha256"] == sha
            and previous.get("version") == VERSION
            and all((folder / (view + ".png")).exists() for view in VIEWS)
        ):
            return
    print("IMPORT", folder, flush=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src), merge_vertices=False)
    scene = bpy.context.scene
    (obj,) = [o for o in scene.objects if o.type == "MESH"]
    mesh = obj.data
    mat = mesh.materials[0]
    nodes = mat.node_tree.nodes
    images = [
        dict(
            size=list(n.image.size),
            color_space=n.image.colorspace_settings.name,
            loaded=n.image.has_data,
            connected=any(s.is_linked for s in n.outputs),
        )
        for n in nodes
        if n.type == "TEX_IMAGE" and n.image
    ]
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    links = {k: shader.inputs[k].is_linked for k in ("Base Color", "Roughness", "Metallic", "Normal")}
    data = dict(
        version=VERSION,
        blender=bpy.app.version_string,
        sha256=sha,
        images=images,
        triangles=len(mesh.polygons),
        uv_layers=len(mesh.uv_layers),
        shader_links=links,
        self_intersection_pairs=intersects(mesh),
        views=VIEWS,
        method="BVH intersections excluding pairs sharing a vertex position",
    )
    if (
        not mesh.uv_layers
        or not all(links.values())
        or len(images) < 3
        or not all(x["loaded"] for x in images)
    ):
        raise ValueError(f"Incomplete imported material: {data}")
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.seed = 56
    scene.cycles.max_bounces = 2
    scene.cycles.use_denoising = True
    scene.render.use_persistent_data = True
    scene.render.resolution_x = scene.render.resolution_y = 448
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.55, 0.55, 0.55)
    scene.view_settings.view_transform = "AgX"
    for xyz, energy in [((-2, -3, 4), 340), ((2, 1, 2), 120)]:
        light = bpy.data.lights.new("Softbox", type="AREA")
        light.energy = energy
        light.size = 3
        lamp = bpy.data.objects.new("Softbox", light)
        scene.collection.objects.link(lamp)
        lamp.location = xyz
        lamp.rotation_euler = (-Vector(xyz)).to_track_quat("-Z", "Y").to_euler()
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Review"))
    scene.collection.objects.link(camera)
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 1.48
    scene.camera = camera
    for name, direction in VIEWS.items():
        camera.location = Vector(direction).normalized() * 3
        camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(folder / (name + ".png"))
        bpy.ops.render.render(write_still=True)
    tmp = report.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(report)


def main():
    root, *names = sys.argv[sys.argv.index("--") + 1 :]
    failed = []
    for path in sorted(Path(root).resolve().glob("*/*/report.json")):
        if path.parent.name == "E" or (names and path.parent.parent.name not in names):
            continue
        try:
            render(path.parent)
        except Exception:
            failed.append(str(path))
            traceback.print_exc()
    if failed:
        raise RuntimeError(f"Failed imports/renders: {failed}")


if __name__ == "__main__":
    main()
