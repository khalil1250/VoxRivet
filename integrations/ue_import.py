"""Import generated GLB files into Unreal, apply standard asset names and report the results.

Runs inside the Unreal editor commandlet. The job file path comes
from the ASSETGEN_IMPORT_JOB environment variable:
  {"report": "path.json", "items": [{"glb": "...", "dest": "/Game/Folder", "name": "Cafe_Chair_Trial", "non_metal": true}]}
For each item Interchange imports the mesh, the material instance and the textures, then this script
renames them SM_<name>, MI_<name>, T_<name>_BaseColor, T_<name>_ORM and T_<name>_Normal directly in dest, sets the texture colour spaces and compression, and removes the import folder.
non_metal forces MetallicFactor to 0, for wood, velvet, stone and porcelain props.
"""

import json
import os
import traceback
from uuid import uuid4

import unreal

ROLES = {  # material parameter name -> (texture suffix, srgb, compression)
    "BaseColorTexture": ("BaseColor", True, unreal.TextureCompressionSettings.TC_DEFAULT),
    "MetallicRoughnessTexture": ("ORM", False, unreal.TextureCompressionSettings.TC_MASKS),
    "NormalTexture": ("Normal", False, unreal.TextureCompressionSettings.TC_NORMALMAP),
}

with open(
    os.getenv("ASSETGEN_IMPORT_JOB") or os.environ["FORCAFE_IMPORT_JOB"], encoding="utf-8"
) as handle:
    job = json.load(handle)

library = unreal.EditorAssetLibrary
tools = unreal.AssetToolsHelpers.get_asset_tools()
report = {
    "items": [],
    "engine": {
        "mesh_editor_apis": sorted(
            n for n in dir(unreal) if "StaticMeshEditor" in n or "EditorStaticMesh" in n
        )
    },
}


def import_one(item):
    entry = {"name": item["name"], "glb": item["glb"]}
    staging = f"{item['dest']}/_import_{uuid4().hex}"
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", item["glb"])
    task.set_editor_property("destination_path", staging)
    task.set_editor_property("automated", True)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("replace_existing_settings", True)
    task.set_editor_property("save", False)
    tools.import_asset_tasks([task])
    objects = [library.load_asset(str(p)) for p in task.get_editor_property("imported_object_paths")]
    mesh = next((o for o in objects if isinstance(o, unreal.StaticMesh)), None)
    material = next((o for o in objects if isinstance(o, unreal.MaterialInstanceConstant)), None)
    if mesh is None or material is None:
        raise RuntimeError(f"Interchange returned {[type(o).__name__ for o in objects]}")

    # Textures first, found through the material's parameters so the right role gets the right name.
    renames = []
    slots = {}
    for parameter in material.texture_parameter_values:
        role = str(parameter.parameter_info.name)
        texture = parameter.parameter_value
        if role in ROLES and texture:
            suffix, srgb, compression = ROLES[role]
            texture.set_editor_property("srgb", srgb)
            texture.set_editor_property("compression_settings", compression)
            slots[role] = f"{item['dest']}/T_{item['name']}_{suffix}"
            renames.append((texture.get_path_name().split(".")[0], slots[role]))
    renames.append((material.get_path_name().split(".")[0], f"{item['dest']}/MI_{item['name']}"))
    renames.append((mesh.get_path_name().split(".")[0], f"{item['dest']}/SM_{item['name']}"))
    if item.get("replace_existing") is not True:
        conflicts = [new for _, new in renames if library.does_asset_exist(new)]
        if conflicts:
            library.delete_directory(staging)
            raise FileExistsError(f"Destination already contains assets: {conflicts}")
    for old, new in renames:
        if library.does_asset_exist(new) and (
            item.get("replace_existing") is not True or not library.delete_asset(new)
        ):
            raise RuntimeError(f"Cannot replace {new}")
        if not library.rename_asset(old, new):
            raise RuntimeError(f"could not rename {old} to {new}")
    library.delete_directory(staging)

    mesh = library.load_asset(f"{item['dest']}/SM_{item['name']}")
    material = library.load_asset(f"{item['dest']}/MI_{item['name']}")
    if item.get("non_metal"):
        # TRELLIS bakes a predicted metallic value that greys wood, velvet, stone and porcelain. Force it off.
        unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(
            material, "MetallicFactor", 0.0
        )
    entry["metallic_factor"] = (
        unreal.MaterialEditingLibrary.get_material_instance_scalar_parameter_value(
            material, "MetallicFactor"
        )
    )
    bounds = mesh.get_bounds()
    entry["mesh"] = f"{item['dest']}/SM_{item['name']}"
    entry["size_cm"] = [
        round(bounds.box_extent.x * 2, 1),
        round(bounds.box_extent.y * 2, 1),
        round(bounds.box_extent.z * 2, 1),
    ]
    entry["origin_cm"] = [
        round(bounds.origin.x, 1),
        round(bounds.origin.y, 1),
        round(bounds.origin.z, 1),
    ]
    entry["pivot_to_bottom_cm"] = round(bounds.origin.z - bounds.box_extent.z, 1)
    entry["nanite"] = bool(mesh.get_editor_property("nanite_settings").enabled)
    entry["material_parent"] = material.parent.get_path_name() if material.parent else None
    entry["textures"] = {}
    for parameter in material.texture_parameter_values:
        texture = parameter.parameter_value
        if texture:
            entry["textures"][str(parameter.parameter_info.name)] = {
                "asset": texture.get_path_name(),
                "size": [texture.blueprint_get_size_x(), texture.blueprint_get_size_y()],
                "srgb": bool(texture.get_editor_property("srgb")),
                "compression": str(texture.get_editor_property("compression_settings")),
            }
    for path in [entry["mesh"], f"{item['dest']}/MI_{item['name']}", *slots.values()]:
        library.save_asset(path)
    return entry


for item in job["items"]:
    try:
        report["items"].append(import_one(item))
    except Exception:
        report["items"].append({"name": item["name"], "error": traceback.format_exc()})

with open(job["report"], "w", encoding="utf-8") as handle:
    json.dump(report, handle, indent=2)
unreal.log("AssetGen import report written to " + job["report"])
