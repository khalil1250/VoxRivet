"""Private, local-only AssetGen helpers. No changes to ComfyUI or its model store."""

import re
from pathlib import Path


def cache_path(key):
    import folder_paths

    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Invalid cache ID")
    root = Path(folder_paths.get_output_directory()) / "sources"
    root.mkdir(exist_ok=True)
    return root / (key + ".safetensors")


class StoreSource:
    OUTPUT_NODE = True
    RETURN_TYPES = ()
    FUNCTION = "store"
    CATEGORY = "AssetGen"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": ("MESH",), "colors": ("VOXEL",), "key": ("STRING",)}}

    def store(self, mesh, colors, key):
        import torch
        from safetensors.torch import save_file

        path = cache_path(key)
        tmp = path.with_suffix(".part")
        tensors = {
            "vertices": mesh.vertices,
            "faces": mesh.faces,
            "coords": colors.data,
            "colors": colors.voxel_colors,
            "resolution": torch.tensor(colors.resolution),
        }
        save_file({k: t.cpu().contiguous() for k, t in tensors.items()}, str(tmp))
        tmp.replace(path)
        return ()


class LoadSource:
    RETURN_TYPES = ("MESH", "VOXEL")
    FUNCTION = "load"
    CATEGORY = "AssetGen"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"key": ("STRING",)}}

    def load(self, key):
        from comfy_api.latest import Types
        from safetensors.torch import load_file

        t = load_file(str(cache_path(key)))
        return (
            Types.MESH(t["vertices"], t["faces"]),
            Types.VOXEL(t["coords"], t["colors"], int(t["resolution"])),
        )


def arrays(mesh):
    return mesh.vertices[0].cpu().numpy(), mesh.faces[0].cpu().numpy()


def deviation(source, target):
    """Bidirectional area-weighted sampling with exact closest triangle queries."""
    import comfy.model_management as mm
    import torch
    from comfy_extras.nodes_mesh_postprocess import _build_triangle_bvh, _closest_points_on_mesh_bvh

    device = mm.get_torch_device()
    rng = torch.Generator(device=device).manual_seed(120)

    def measure(a, b):
        triangles = a.vertices[0].to(device)[a.faces[0].to(device).long()]
        x, y, z = triangles.unbind(1)
        areas = torch.linalg.vector_norm(torch.linalg.cross(y - x, z - x), dim=1)
        ids = torch.multinomial(areas, 8192, replacement=True, generator=rng)
        u, v = torch.rand((2, len(ids), 1), generator=rng, device=device).unbind()
        u = u.sqrt()
        q = (1 - u) * x[ids] + u * (1 - v) * y[ids] + u * v * z[ids]
        del triangles, x, y, z, areas
        tri = b.vertices[0].to(device)[b.faces[0].to(device).long()]
        closest = _closest_points_on_mesh_bvh(q, tri, _build_triangle_bvh(tri))
        d = torch.linalg.vector_norm(closest - q, dim=1)
        return dict(mean=float(d.mean()), p95=float(torch.quantile(d, 0.95)), max_sample=float(d.max()))

    return dict(
        samples_per_side=8192,
        source_to_final=measure(source, target),
        final_to_source=measure(target, source),
    )


class Inspect:
    RETURN_TYPES = ("MESH",)
    OUTPUT_NODE = True
    FUNCTION = "inspect"
    CATEGORY = "AssetGen"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": ("MESH",)},
            "optional": {"reference": ("MESH",), "remeshed": ("MESH",)},
        }

    def inspect(self, mesh, reference=None, remeshed=None):
        import json

        from .geometry import topology

        result = topology(*arrays(mesh))
        if reference is not None:
            result["deviation"] = deviation(reference, mesh)
            result["remeshed"] = topology(*arrays(remeshed))
        return {"ui": {"analysis": [json.dumps(result, allow_nan=False)]}, "result": (mesh,)}


class Parts:
    """Comfy maps native remesh and decimation over corresponding output lists."""

    RETURN_TYPES = ("MESH", "INT", "INT")
    OUTPUT_IS_LIST = (True, True, True)
    FUNCTION = "split"
    CATEGORY = "AssetGen"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": ("MESH",), "resolution": ("INT",), "budget": ("INT",)}}

    def split(self, mesh, resolution, budget):
        import numpy as np
        import torch
        from comfy_api.latest import Types

        from .geometry import components

        v, f = arrays(mesh)
        groups = components(len(v), f)[f[:, 0]]
        labels, counts = np.unique(groups, return_counts=True)
        if budget < 4 * len(labels):
            raise ValueError(f"Budget too small to keep {len(labels)} components")
        quota = (budget - 4 * len(labels)) * counts / counts.sum()
        budgets = 4 + quota.astype(int)
        budgets[np.argsort(-(quota % 1))[: budget - budgets.sum()]] += 1
        parts, resolutions = [], []
        for label in labels:
            ids, ix = np.unique(f[groups == label], return_inverse=True)
            part = v[ids]
            parts.append(
                Types.MESH(
                    torch.from_numpy(part[None]), torch.from_numpy(ix.reshape(1, -1, 3).astype("i4"))
                )
            )
            span = float(np.ptp(part, axis=0).max())
            resolutions.append(max(32, round(resolution * span)) if span < 0.5 else resolution)
        return parts, resolutions, budgets.tolist()


class Join:
    RETURN_TYPES = ("MESH",)
    INPUT_IS_LIST = True
    FUNCTION = "join"
    CATEGORY = "AssetGen"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": ("MESH",)}}

    def join(self, mesh):
        import torch
        from comfy_api.latest import Types

        verts, faces, offset = [], [], 0
        for part in mesh:
            if not part.faces.numel():
                raise ValueError("A remeshed component was empty. Try UDF or increase resolution.")
            verts.append(part.vertices)
            faces.append(part.faces + offset)
            offset += part.vertices.shape[1]
        return (Types.MESH(torch.cat(verts, 1), torch.cat(faces, 1)),)


NODE_CLASS_MAPPINGS = {
    "AssetGenStoreSource": StoreSource,
    "AssetGenLoadSource": LoadSource,
    "AssetGenInspect": Inspect,
    "AssetGenParts": Parts,
    "AssetGenJoin": Join,
}
