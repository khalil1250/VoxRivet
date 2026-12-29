"""One source of parameter ranges and descriptions for CLI, catalog and review UI."""

import argparse
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "config/remesh.json"
MODES = ("solid", "udf")
# default, minimum, maximum, description (native units)
FIELDS = {
    "upsample": (1536, 1024, 2048, "TRELLIS.2 shape resolution. Reduce to 1024 on a busy GPU."),
    "remesh": (512, 32, 2048, "Voxel grid resolution (default 512). Choose 384 for a smaller grid."),
    "fill": (20.0, 0.0, 1000.0, "Solid only. Higher costs discourage closing wide openings."),
    "qef": (False, None, None, "Sharp feature placement. Disabled by default."),
    "smooth_iters": (20, 0, 20, "Taubin iterations. Fewer preserve edges and fine features."),
    "project_back": (0.0, 0.0, 1.0, "Fraction projected back onto the TRELLIS surface."),
    "drop_small_components": (
        0.01,
        0.0,
        0.5,
        "Discard parts below this fraction of the largest. Zero keeps all.",
    ),
    "faces": (60000, 1, 50000000, "Target triangle count after decimation."),
    "texture": (4096, 64, 8192, "Base color and metallic/roughness texture size in pixels."),
    "padding": (1, 0, 16, "Space between UV charts in atlas pixels."),
    "weld_distance": (
        0.0002,
        0.0,
        1.0,
        "UV weld tolerance relative to extent. Zero selects native auto.",
    ),
    "normal": (2048, 64, 8192, "Tangent normal map resolution in pixels."),
    "ao": (1024, 64, 8192, "Ambient occlusion bake resolution before ORM packing."),
    "preserve": (False, None, None, "Remesh disconnected components separately and keep small parts."),
    "validate": (False, None, None, "Measure topology, projection, UV and GLB material quality."),
}
ALIASES = {
    "mode": "remesh-mode",
    "remesh": "remesh-resolution",
    "fill": "solid-fill",
    "smooth_iters": "smooth-iterations",
    "faces": "target-triangle-count",
    "texture": "texture-resolution",
    "padding": "uv-padding",
    "normal": "normal-map-resolution",
    "ao": "ambient-occlusion-resolution",
    "preserve": "preserve-separate-components",
    "validate": "enable-mesh-validation",
}
DEFAULTS = {k: v[0] for k, v in FIELDS.items()} | {"mode": "solid", "category": "unknown"}
MODE_CHOICES = (*MODES, "auto")


def config(path=CONFIG):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def add_options(parser):
    parser.add_argument(
        "--config", type=Path, default=CONFIG, help="Remesh presets and AUTO rules (JSON)"
    )
    parser.add_argument("--preset", help="Preset from remesh.json, e.g. solid-512, solid-384 or udf")
    parser.add_argument("--category", help="Category used by AUTO, e.g. human, hollow or moving")
    parser.add_argument(
        "--mode",
        "--remesh-mode",
        choices=MODE_CHOICES,
        help="Default Solid 512. Use auto for category rules.",
    )
    for key, (default, lo, _hi, help_text) in FIELDS.items():
        flags = ["--" + key.replace("_", "-")]
        if key in ALIASES:
            flags.append("--" + ALIASES[key])
        kwargs = dict(action=argparse.BooleanOptionalAction) if lo is None else dict(type=type(default))
        parser.add_argument(*flags, dest=key, default=None, help=help_text, **kwargs)


def resolve(base, args=None, policy=None):
    """Defaults < catalog preset < catalog fields < CLI preset < explicit CLI options."""
    opts = vars(args) if args else {}
    cfg = policy if policy is not None else config(opts.get("config", CONFIG))

    def preset(name):
        if name not in cfg["presets"]:
            raise ValueError(f"Unknown preset {name!r}, choose from {list(cfg['presets'])}")
        return cfg["presets"][name]

    base_preset = preset(base.get("preset", "custom"))
    cli_preset = preset(opts["preset"]) if opts.get("preset") else {}
    values = DEFAULTS | base_preset
    values.update({k: base[k] for k in DEFAULTS if k in base})
    values.update(cli_preset)
    values.update({k: opts[k] for k in DEFAULTS if opts.get(k) is not None})
    mode, category = values["mode"], values["category"]
    if mode == "auto":
        mode = cfg["auto"].get(category, "udf")
        if mode == "solid" and category not in cfg["validated_solid"]:
            raise ValueError(f"Solid AUTO requires experimental validation for {category}")
        if (
            "remesh" not in base
            and opts.get("remesh") is None
            and "remesh" not in base_preset
            and "remesh" not in cli_preset
        ):
            values["remesh"] = cfg.get("auto_resolution", {}).get(category, values["remesh"])
        if category == "moving" and opts.get("preserve") is None:
            values["preserve"] = True
    if mode not in MODES:
        raise ValueError(f"Invalid remesh mode {mode!r}")
    values["mode"] = mode
    for key, (default, lo, hi, _) in FIELDS.items():
        x = values[key]
        if lo is None:
            if type(x) is not bool:
                raise ValueError(f"Invalid boolean {key}={x!r}")
        elif type(x) not in ((int, float) if type(default) is float else (int,)) or not lo <= x <= hi:
            raise ValueError(f"{key} must be in [{lo}, {hi}]")
    if values["preserve"]:
        values["drop_small_components"] = 0.0
        values["weld_distance"] = 1.0e-9
    return values
