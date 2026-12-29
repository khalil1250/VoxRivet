"""ComfyUI API graphs: Z-Image-Turbo concepts, TRELLIS.2 and multi-view Pixal3D.

The TRELLIS.2 graph reproduces the TRELLIS.2 branch of ComfyUI's own workflow template
(Pixal3D and TRELLIS.2: Image to Model) so the settings match what its authors tested. The knobs
that matter on a 16 GB card are the upsample target, the texture size and the final face count.
"""

from __future__ import annotations

from assetgen import settings
from assetgen.comfy_driver import node

# Pixal3D and Z-Image use the shared store. DownloadTrellisModels.ps1 supplies the TRELLIS.2 files.
Z_UNET, Z_TEXT, Z_VAE = "z_image_turbo_bf16.safetensors", "qwen_3_4b.safetensors", "ae.safetensors"
TRELLIS_UNET = "trellis_2_int8_convrot.safetensors"
PIXAL_UNET = "pixal3d_multiview_int8_convrot.safetensors"
PIXAL_DINO = "dino_v3_L_naf_fp32.safetensors"
TRELLIS_DINO = "dino_v3_vit_l.safetensors"
TRELLIS_SHAPE_VAE = "trellis_2_shape_vae_bf16.safetensors"
TRELLIS_TEXTURE_VAE = "trellis_2_texture_vae_bf16.safetensors"
BACKGROUND_MODEL = "birefnet.safetensors"


def z_image(
    prompt: str, seed: int, prefix: str, size: tuple[int, int] = (1024, 1024), steps: int = 8
) -> dict:
    """Z-Image-Turbo text to image. Eight steps at guidance 1 is the model's intended setting."""
    return {
        "1": node("UNETLoader", unet_name=Z_UNET, weight_dtype="default"),
        "2": node("CLIPLoader", clip_name=Z_TEXT, type="lumina2", device="default"),
        "3": node("VAELoader", vae_name=Z_VAE),
        "4": node("CLIPTextEncode", text=prompt, clip=["2", 0]),
        "5": node("CLIPTextEncode", text="blurry, low quality, text, watermark", clip=["2", 0]),
        "6": node("EmptySD3LatentImage", width=size[0], height=size[1], batch_size=1),
        "7": node("ModelSamplingAuraFlow", model=["1", 0], shift=3.0),
        "8": node(
            "KSampler",
            model=["7", 0],
            positive=["4", 0],
            negative=["5", 0],
            latent_image=["6", 0],
            seed=seed,
            steps=steps,
            cfg=1.0,
            sampler_name="res_multistep",
            scheduler="simple",
            denoise=1.0,
        ),
        "9": node("VAEDecode", samples=["8", 0], vae=["3", 0]),
        "10": node("SaveImage", images=["9", 0], filename_prefix=prefix),
    }


def inference(image_name: str, *, upsample: int = 1536, seed: int = 56) -> dict:
    """Only TRELLIS.2, including both decoders and the original PBR volume."""
    g: dict = {}
    # Input: remove the background, crop square on black, read DINOv3 features.
    g["load"] = node("LoadImage", image=image_name)
    g["bgm"] = node("LoadBackgroundRemovalModel", bg_removal_name=BACKGROUND_MODEL)
    g["rm"] = node("RemoveBackground", bg_removal_model=["bgm", 0], image=["load", 0])
    g["crop"] = node(
        "ImageCropToMask",
        images=["load", 0],
        masks=["rm", 0],
        width=1024,
        height=1024,
        pad_factor=1.1,
        grow_mask=0,
        background="#000000",
    )
    g["clipv"] = node("CLIPVisionLoader", clip_name=TRELLIS_DINO)
    g["cond"] = node("Trellis2Conditioning", clip_vision_model=["clipv", 0], image=["crop", 0])
    g["unet"] = node("UNETLoader", unet_name=TRELLIS_UNET, weight_dtype="default")
    return _cascade(g, upsample, seed)


def pixal_inference(views, upsample, seed):
    """All images condition one structure, shape and texture latent."""
    g = {}
    inputs = {}
    for side, item in views["images"].items():
        load, crop = f"load_{side}", f"crop_{side}"
        g[load] = node("LoadImage", image=item["staged"])
        if views["framed"]:
            g[crop] = node("JoinImageWithAlpha", image=[load, 0], alpha=[load, 1])
        else:
            mask = f"mask_{side}"
            if item["alpha"]:
                g[mask] = node("InvertMask", mask=[load, 1])
            else:
                g["bgm"] = node("LoadBackgroundRemovalModel", bg_removal_name=BACKGROUND_MODEL)
                g[mask] = node("RemoveBackground", bg_removal_model=["bgm", 0], image=[load, 0])
            g[crop] = node(
                "ImageCropToMask",
                images=[load, 0],
                masks=[mask, 0],
                width=1024,
                height=1024,
                pad_factor=1.1,
                grow_mask=0,
                background="#000000",
            )
        inputs[side] = [crop, 0]
    g["clipv"] = node("CLIPVisionLoader", clip_name=PIXAL_DINO)
    g["cond"] = node(
        "Pixal3DMultiViewConditioning", clip_vision_model=["clipv", 0], fov=views["fov"], **inputs
    )
    g["unet"] = node("UNETLoader", unet_name=PIXAL_UNET, weight_dtype="default")
    return _cascade(g, upsample, seed)


def _cascade(g, upsample, seed):
    g["vae_s"] = node("VAELoader", vae_name=TRELLIS_SHAPE_VAE)
    g["vae_t"] = node("VAELoader", vae_name=TRELLIS_TEXTURE_VAE)
    # Stage 1: sparse structure.
    g["lat0"] = node("EmptyTrellis2LatentStructure", batch_size=1)
    g["cfg_a"] = node("CFGOverride", model=["unet", 0], cfg=1.0, start_percent=0.667, end_percent=1.0)
    g["resc_a"] = node("RescaleCFG", model=["cfg_a", 0], multiplier=0.7)
    g["msd"] = node("ModelSamplingSD3", model=["resc_a", 0], shift=5.0)
    g["ks_struct"] = node(
        "KSampler",
        model=["msd", 0],
        seed=seed,
        steps=12,
        cfg=7.5,
        sampler_name="euler",
        scheduler="normal",
        positive=["cond", 0],
        negative=["cond", 1],
        latent_image=["lat0", 0],
        denoise=1.0,
    )
    g["vox"] = node(
        "VaeDecodeStructureTrellis2", samples=["ks_struct", 0], vae=["vae_s", 0], resolution="32"
    )
    # Stage 2: coarse shape, upsample, fine shape.
    g["shape"] = node("Trellis2ShapeStage", positive=["cond", 0], negative=["cond", 1], voxel=["vox", 0])
    g["cfg_b"] = node("CFGOverride", model=["unet", 0], cfg=1.0, start_percent=0.769, end_percent=1.0)
    g["resc_b"] = node("RescaleCFG", model=["cfg_b", 0], multiplier=0.5)
    g["ks_shape"] = node(
        "KSampler",
        model=["resc_b", 0],
        seed=42,
        steps=20,
        cfg=7.5,
        sampler_name="euler",
        scheduler="normal",
        positive=["shape", 0],
        negative=["shape", 1],
        latent_image=["shape", 2],
        denoise=1.0,
    )
    g["up"] = node(
        "Trellis2UpsampleStage",
        positive=["shape", 0],
        negative=["shape", 1],
        shape_latent=["ks_shape", 0],
        vae=["vae_s", 0],
        target_resolution=upsample,
    )
    g["ks_up"] = node(
        "KSampler",
        model=["resc_b", 0],
        seed=42,
        steps=12,
        cfg=7.5,
        sampler_name="euler",
        scheduler="simple",
        positive=["up", 0],
        negative=["up", 1],
        latent_image=["up", 2],
        denoise=1.0,
    )
    g["mesh"] = node("VaeDecodeShapeTrellis", samples=["ks_up", 0], vae=["vae_s", 0])
    # Stage 3: texture voxels.
    g["tex"] = node(
        "Trellis2TextureStage", positive=["up", 0], negative=["up", 1], shape_latent=["ks_up", 0]
    )
    g["ks_tex"] = node(
        "KSampler",
        model=["unet", 0],
        seed=43,
        steps=12,
        cfg=1.0,
        sampler_name="euler",
        scheduler="normal",
        positive=["tex", 0],
        negative=["tex", 1],
        latent_image=["tex", 2],
        denoise=1.0,
    )
    g["colors"] = node(
        "VaeDecodeTextureTrellis", samples=["ks_tex", 0], vae=["vae_t", 0], shape_subdivides=["mesh", 1]
    )
    return g


def trellis2(
    image_name: str,
    prefix: str,
    *,
    seed: int = 56,
    source_key: str | None = None,
    multiview: dict | None = None,
    **options,
) -> dict:
    """Shared mesh, UV and PBR pipeline for either generator or a cached source."""
    unknown = options.keys() - settings.DEFAULTS.keys() - {"preset"}
    if unknown:
        raise ValueError(f"Unknown settings: {unknown}")
    cfg = settings.resolve(options)
    if multiview is not None and source_key:
        raise ValueError("A cached source cannot be combined with Pixal3D views")
    if source_key:
        g = {"mesh": node("AssetGenLoadSource", key=source_key)}
        colors = ["mesh", 1]
    else:
        g = (
            pixal_inference(multiview, cfg["upsample"], seed)
            if multiview is not None
            else inference(image_name, upsample=cfg["upsample"], seed=seed)
        )
        colors = ["colors", 0]
    mode, texture = cfg["mode"], cfg["texture"]
    params = {"sign_mode.qef": cfg["qef"]}
    if mode == "udf":
        params.update(
            {"sign_mode.drop_inverted_components": False, "sign_mode.drop_enclosed_components": False}
        )
    elif mode == "solid":
        params["sign_mode.fill"] = cfg["fill"]

    g["info"] = node("GetMeshInfo", mesh=["mesh", 0])
    src, resolution, budget = ["info", 0], cfg["remesh"], cfg["faces"]
    if cfg["validate"]:
        g["before"] = node("AssetGenInspect", mesh=src)
        src = ["before", 0]
    if cfg["preserve"]:
        g["parts"] = node("AssetGenParts", mesh=src, resolution=resolution, budget=budget)
        src, resolution, budget = ["parts", 0], ["parts", 1], ["parts", 2]
    g["remesh"] = node(
        "RemeshMesh",
        mesh=src,
        resolution=resolution,
        sign_mode=mode,
        **params,
        band=1.0,
        project_back=cfg["project_back"],
        fix_poles=False,
        smooth_iters=cfg["smooth_iters"],
        drop_small_components=cfg["drop_small_components"],
        precluster_max_verts=20000000,
    )
    high = ["remesh", 0]
    g["dec"] = node("DecimateMesh", mesh=high, target_face_count=budget, placement_mode="midpoint")
    low = ["dec", 0]
    if cfg["preserve"]:
        g["join_hi"] = node("AssetGenJoin", mesh=high)
        g["join_lo"] = node("AssetGenJoin", mesh=low)
        high, low = ["join_hi", 0], ["join_lo", 0]
    if cfg["validate"]:
        g["after"] = node("AssetGenInspect", mesh=low, reference=["mesh", 0], remeshed=high)
        low = ["after", 0]
    g["smooth1"] = node("MeshSmoothNormals", mesh=low, crease_angle=180.0)
    g["unwrap"] = node(
        "UnwrapMesh",
        mesh=["smooth1", 0],
        segmenter="pec",
        resolution=texture,
        padding=cfg["padding"],
        weld_distance=cfg["weld_distance"],
    )
    g["bake"] = node(
        "BakeTextureFromVoxel",
        mesh=["unwrap", 0],
        voxel_colors=colors,
        texture_size=texture,
        reference_mesh=["mesh", 0],
    )
    g["nrm"] = node(
        "BakeNormalMapFromMesh",
        low_poly=["unwrap", 0],
        high_poly=high,
        resolution=cfg["normal"],
        cage_distance=0.05,
        ignore_backfaces=True,
    )
    g["ao"] = node(
        "BakeAmbientOcclusion",
        low_poly=["unwrap", 0],
        high_poly=high,
        resolution=cfg["ao"],
        samples=64,
        max_distance=0.71,
        strength=1.0,
        bias=0.01,
    )
    g["apply"] = node(
        "ApplyTextureToMesh",
        mesh=["unwrap", 0],
        base_color=["bake", 0],
        metallic=["bake", 1],
        roughness=["bake", 2],
        occlusion=["ao", 0],
        normal_map=["nrm", 0],
    )
    g["smooth2"] = node("MeshSmoothNormals", mesh=["apply", 0], crease_angle=180.0)
    g["glb"] = node("MeshToFile3D", mesh=["smooth2", 0])
    g["save"] = node(
        "Save3DAdvanced",
        model_3d=["glb", 0],
        filename_prefix=f"3d/{prefix}",
        viewport_state="",
        width=1024,
        height=1024,
    )
    # The maps a game artist would inspect, saved as plain images.
    g["img_color"] = node("SaveImage", images=["bake", 0], filename_prefix=f"{prefix}_basecolor")
    g["img_normal"] = node("SaveImage", images=["nrm", 0], filename_prefix=f"{prefix}_normal")
    g["img_ao"] = node("SaveImage", images=["ao", 0], filename_prefix=f"{prefix}_ao")
    if multiview is not None:
        for side in multiview["images"]:
            g[f"img_{side}"] = node(
                "SaveImage", images=[f"crop_{side}", 0], filename_prefix=f"{prefix}_{side}"
            )
    elif not source_key:
        g["img_crop"] = node("SaveImage", images=["crop", 0], filename_prefix=f"{prefix}_input")
    return g
