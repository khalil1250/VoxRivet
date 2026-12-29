"""Import paired historical TRELLIS.2 results from a read-only rig6 directory."""

import argparse
import shutil
from pathlib import Path

from assetgen import diagnostics
from benchmarks.run import CASES, ROOT, digest, read, write

RIG_SUBJECTS = {"bunny", "sana", "leo", "mei", "bengal", "zebra"}


def collect(rig):
    for name, category, seed, _ in CASES:
        if name not in RIG_SUBJECTS:
            continue
        dest = ROOT / name
        dest.mkdir(exist_ok=True, parents=True)
        image = rig / "concepts" / f"{name}_s.png"
        ref = dest / "reference.png"
        if not ref.exists():
            shutil.copyfile(image, ref)
        for label, src in [("R1", "bengal_b" if name == "bengal" else name), ("R2", name + "_s")]:
            original = rig / "meshes" / src / (src + ".glb")
            meta = read(original.with_suffix(".receipt.json"))
            params = meta["settings"]
            if (
                params["concept"] != digest(ref)
                or params["seed"] != seed
                or digest(original) != meta["sha256"]
            ):
                raise ValueError(f"{name} incompatible rig6 receipt: {src}")
            folder = dest / label
            folder.mkdir(exist_ok=True)
            out = folder / "model.glb"
            if not out.exists():
                shutil.copyfile(original, out)
            if digest(out) != meta["sha256"]:
                raise ValueError(f"{out} was changed")
            exported = diagnostics.audit_glb(out)
            data = dict(
                name=name,
                category=category,
                label=label,
                provenance="rig6/" + src,
                seed=seed,
                params=params | {"mode": params.get("surface", "udf"), "padding": 1},
                image_sha256=params["concept"],
                sha256=meta["sha256"],
                seconds=meta["seconds"],
                gpu_peak_mib=None,
                before=None,
                after=None,
                dimension_change_pct=None,
                unavailable="No dense mesh. Historical VRAM peaks are cumulative.",
                warnings=exported.pop("warnings"),
                exported=exported,
            )
            print(name, label, exported["non_manifold_edges"], exported["uv"]["seam_rgb"], flush=True)
            write(folder / "report.json", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rig", type=Path)
    collect(parser.parse_args().rig)
