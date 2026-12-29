"""Render the visual inventory in a Markdown table using local Z-Image-Turbo."""

import argparse
import hashlib
import io
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ATLAS = HERE / "examples/production.md"
DEFAULT_OUT = HERE / "Saved/AssetInbox/ProductionConcepts"
STYLE = (
    "Original alternate Paris circa 1900. Belle Epoque craft, Art Nouveau curves, "
    "painted realism with broad restrained colour masses and visible wear where hands touch. "
)
VIEWS = {
    "object": (
        (1024, 1024),
        "One complete item in a three-quarter front view. Neutral grey background, even soft light, margin all around, clear contact points. No lettering.",
    ),
    "person": (
        (768, 1280),
        "One full figure in three-quarter view with a clear silhouette. Show the full height and separate the visible limbs. Plain grey background, even studio lighting.",
    ),
    "module": (
        (1024, 1024),
        "One buildable architectural module seen nearly straight on, side thickness visible, plain backdrop, square ends and clear joins. No neighbouring buildings.",
    ),
    "scene": (
        (1280, 768),
        "Landscape gameplay view from shoulder height. Readable foreground route, middle-distance landmark, restrained distant detail, no UI or lettering.",
    ),
    "detail": (
        (1024, 1024),
        "Flat front-facing material or graphic design study, even light, repeated motif at a consistent scale. No text, perspective or painted cast shadows.",
    ),
    "screen": (
        (1280, 768),
        "Readable game interface layout study, one focal area, simple icons and blank spaces reserved for real localized text. No fake lettering.",
    ),
    "beat": (
        (1280, 768),
        "Single decisive storyboard frame seen from the player's approach. Emphasize pose, contact, direction and value contrast. No text or overlays.",
    ),
}
PASSES = ("slice", "route", "pitch")


def inventory(path):
    rows = []
    seen = set()
    active = False
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line.startswith("|"):
            active = False
            continue
        fields = [v.strip() for v in line.strip("|").split("|")]
        if fields[:3] == ["ID", "Pass", "View"]:
            active = True
            continue
        if not active or all(re.fullmatch(r":?-{3,}:?", v) for v in fields):
            continue
        if len(fields) != 5 or not all(fields):
            raise ValueError(f"{path}:{number}: expected five nonempty cells")
        key, stage, view, brief, handoff = fields
        if (
            not re.fullmatch("[a-z][a-z0-9_]*", key)
            or key in seen
            or stage not in PASSES
            or view not in VIEWS
        ):
            raise ValueError(f"{path}:{number}: invalid or duplicate inventory entry {key!r}")
        seen.add(key)
        rows.append((key, stage, view, brief, handoff))
    if not rows:
        raise ValueError(f"No inventory rows in {path}")
    return rows


def valid_output(image, receipt, signature, size):
    from PIL import Image

    try:
        data = json.loads(receipt.read_text(encoding="utf-8"))
        if data["settings_sha256"] != signature:
            return False
        if data["png_sha256"] != hashlib.sha256(image.read_bytes()).hexdigest():
            return False
        with Image.open(image) as png:
            png.verify()
            return png.format == "PNG" and png.size == size
    except (OSError, ValueError, TypeError, KeyError, SyntaxError):
        return False


def render_reference(server, image, size, record):
    from PIL import Image

    entry = server.run(record["graph"])
    error = server.error_of(entry)
    if error:
        raise RuntimeError(f"{record['id']}: {error}")
    results = entry.get("outputs", {}).get("10", {}).get("images", [])
    if len(results) != 1:
        raise RuntimeError(f"{record['id']}: expected one image from the SaveImage node")
    content = server.view(results[0])
    with Image.open(io.BytesIO(content)) as png:
        if png.format != "PNG" or png.size != size:
            raise ValueError(f"Unexpected output for {record['id']}")
        png.verify()

    image.parent.mkdir(parents=True, exist_ok=True)
    temp = image.with_suffix(".png.part")
    temp.write_bytes(content)
    temp.replace(image)
    record.update(png_sha256=hashlib.sha256(content).hexdigest(), seconds=entry["_seconds"])
    receipt = image.with_suffix(".json")
    temp = receipt.with_suffix(".json.part")
    temp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(receipt)
    print(image, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_ATLAS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--pass", dest="stage", choices=PASSES)
    parser.add_argument("--item", action="append", help="exact ID; repeat to select several")
    parser.add_argument("--list", action="store_true", help="validate and list without loading a model")
    parser.add_argument("--limit", type=int, help="maximum number of missing images to generate")
    parser.add_argument(
        "--take", type=int, default=1, help="positive take number; earlier takes are preserved"
    )
    args = parser.parse_args()
    if args.take < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--take and --limit must be positive")
    rows = inventory(args.manifest)
    unknown = set(args.item or ()) - {r[0] for r in rows}
    if unknown:
        parser.error(f"unknown IDs: {sorted(unknown)}")
    rows = [
        r
        for r in rows
        if (not args.stage or r[1] == args.stage) and (not args.item or r[0] in args.item)
    ]
    rows.sort(key=lambda row: PASSES.index(row[1]))
    if not rows:
        parser.error("no rows match these filters")
    if args.list:
        for key, stage, view, brief, _ in rows:
            print(f"{stage:5} {view:7} {key:28} {brief}")
        print(f"{len(rows)} references")
        return

    sys.path.insert(0, str(HERE))
    work = HERE / "Saved/ProductionConceptRuntime"
    os.environ.setdefault("COMFYUI_PORT", "18417")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(work / "numba-cache"))
    os.environ.setdefault("MPLCONFIGDIR", str(work / "mpl"))
    from assetgen import graphs
    from assetgen.comfy_driver import PYTHON, SHARED_MODELS, ComfyServer

    pending = []
    for key, stage, view, brief, handoff in rows:
        size, framing = VIEWS[view]
        seed = int.from_bytes(hashlib.sha256(f"{key}:{args.take}".encode()).digest()[:4], "big")
        prompt = STYLE + brief + " " + framing
        graph = graphs.z_image(prompt, seed, key, size)
        signature = hashlib.sha256(json.dumps(graph, sort_keys=True).encode()).hexdigest()
        folder = args.out / stage / key
        image = folder / f"take-{args.take}-{signature[:12]}.png"
        receipt = image.with_suffix(".json")
        if valid_output(image, receipt, signature, size):
            continue
        record = dict(
            id=key,
            stage=stage,
            view=view,
            handoff=handoff,
            prompt=prompt,
            seed=seed,
            take=args.take,
            settings_sha256=signature,
            graph=graph,
        )
        pending.append((image, size, record))
    pending = pending[: args.limit]
    if not pending:
        print("All selected references verified.")
        return
    for path in (
        PYTHON,
        SHARED_MODELS / "diffusion_models" / graphs.Z_UNET,
        SHARED_MODELS / "text_encoders" / graphs.Z_TEXT,
        SHARED_MODELS / "vae" / graphs.Z_VAE,
    ):
        if not path.is_file():
            parser.error(f"Missing {path}. Check COMFYUI_ROOT and COMFYUI_MODELS.")
    with ComfyServer("z_production", tools=work) as server:
        for index, (image, size, record) in enumerate(pending, 1):
            print(f"[{index}/{len(pending)}] {record['id']}", flush=True)
            render_reference(server, image, size, record)


if __name__ == "__main__":
    main()
