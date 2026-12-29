# Remeshing and export

## Choosing a preset

The `model` command defaults to Solid 512 with a 1,536 shape resolution, 60,000 target triangles, 4,096 base color, 2,048 normals, 1,024 AO, one pixel of UV padding and diagnostics off. Pixal3D uses Solid 512 with a 1,024 shape resolution, 28,000 target triangles, 2,048 base color, 1,024 normals, 512 AO, four pixels of padding and diagnostics on.

`solid-512`, `solid-384` and `udf` change only the remesh mode and grid. The `udf` preset selects UDF 512. Use `--mode udf --remesh 768` to reproduce the older UDF configuration.

| Preset | Shape / grid | Target triangles | Base / normal / AO | UV padding | Use |
| --- | --- | ---: | --- | ---: | --- |
| `preview` | 1024 / 256 | 12,000 | 1024 / 512 / 512 | 3 | Quick iterations |
| `game-ready` | 1024 / 384 | 28,000 | 2048 / 1024 / 512 | 4 | Starting point on a 16 GB GPU |
| `high-quality` | 1280 / 512 | 60,000 | 4096 / 2048 / 1024 | 8 | Close inspection |
| `animation-ready` | 1024 / 384 | 28,000 | 2048 / 1024 / 512 | 4 | AUTO with diagnostics before rigging |

All four presets enable validation. Only `animation-ready` changes the mode, selecting AUTO. `custom` inherits existing values. If GPU memory runs low, try `--upsample 1024 --texture 2048`. The driver keeps the requested resolution even when memory is tight.

## Configuration

Use `--config path.json` to supply a replacement for [remesh.json](../config/remesh.json). Put per-asset fields in the object's `trellis2` block in [level_objects.json](../examples/level_objects.json) or under `trellis2.<name>` in [subjects.json](../examples/subjects.json). An example override follows.

```json
{
  "category": "animal",
  "mode": "auto",
  "remesh": 384,
  "faces": 28000,
  "texture": 2048,
  "normal": 1024,
  "ao": 512,
  "padding": 4,
  "validate": true
}
```

Highest priority comes first.

1. Explicit CLI or review dialog values
2. CLI or review preset
3. Per-object fields
4. Per-object preset
5. Defaults

Select `--mode auto` to use category rules. Humans and animals use Solid 384, monsters use Solid 512 and other categories fall back to UDF. An explicit grid takes precedence. The `moving` category enables component preservation unless explicitly disabled. Only categories in `validated_solid` can use Solid through AUTO. In a review catalog, `remesh_categories` can assign categories to groups of object IDs.

| Option | Effect |
| --- | --- |
| `--remesh` | Voxel grid resolution. Memory demand can grow cubically. |
| `--solid-fill` | Closing cost from 0 to 1,000. Higher costs help retain wide openings. |
| `--qef` / `--no-qef` | Sharp feature placement, off by default. Check organic surfaces for creases. |
| `--smooth-iters` | Taubin smoothing from 0 to 20 iterations. |
| `--project-back` | Fraction projected back onto the original surface, from 0 to 1. |
| `--drop-small-components` | Size threshold relative to the largest component, from 0 to 0.5. |
| `--faces` | Decimation target. UV processing can change the final count. |
| `--texture`, `--normal`, `--ao` | Texture bake resolutions in pixels. |
| `--uv-padding` | Space between islands, from 0 to 16 pixels. |
| `--weld-distance` | Pre-unwrap tolerance. Zero selects the native automatic value. |
| `--preserve` / `--no-preserve` | Remesh connected components separately, distribute the budget and keep small parts. |
| `--validate` / `--no-validate` | Record topology, surface distances, UVs and exported texture checks. |

Component preservation can retain stray fragments. It cannot separate already fused joints. Output is one mesh with a shared atlas, without bones or per-part pivots.

## Materials and scale

Remeshing precedes decimation and UV unwrapping. Color, metallic and roughness come from the original PBR voxels and decoder mesh. Normals and ambient occlusion use the dense remesh. The GLB embeds sRGB base color, tangent-space +Y normals and a linear ORM map with occlusion in red, roughness in green and metallic in blue.

For a new scale and base pivot, run `uv run assetgen fit in.glb out.glb --height-cm 88`. Use `--largest-cm` for the longest dimension or `--anchor center` for a centered pivot. The tool expects a single root and packed float32 positions as exported by ComfyUI. It adjusts root transforms and preserves the binary payload.

Import the GLB with Blender's glTF importer. For Unreal Interchange, use the fitted GLB if scale and floor pivot matter. [The import script](../integrations/ue_import.py) reads a job from `ASSETGEN_IMPORT_JOB`. Use a fresh destination. Setting `"replace_existing": true` on an item explicitly allows deletion and replacement of conflicting assets.
