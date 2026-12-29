"""Assemble the offline comparison, using only existing, verified outputs."""

import base64
import csv
import json
import shutil

from benchmarks.run import CASES, HERE, PROBES, ROOT, VARIANTS, digest, read, write

SUFFIX = dict(
    P4="padding 4",
    P8="padding 8",
    T1="1K · padding 4",
    F80="fill 80",
    S4="smoothing 4",
    Q="QEF",
    PB="projection 0.35",
    W="minimal UV weld",
    Parts="separate parts",
    R1="rig6",
    R2="rig6",
)
SHEETS = (
    "Animals and monsters",
    "People and furniture",
    "Vehicles and machinery",
    "Plants and hollow objects",
)


def package(folder):
    report = folder / "report.json"
    r = read(report)
    glb = folder / "model.glb"
    if digest(glb) != r["sha256"] or digest(folder.parent / "reference.png") != r["image_sha256"]:
        raise ValueError(f"Hash mismatch: {folder}")
    e = r["exported"]
    weights = folder / "weights.json"
    if weights.exists():
        r["weights"] = read(weights)
        if r["weights"]["sha256"] != r["sha256"]:
            raise ValueError(f"Stale weights test: {folder}")
    blender = folder / "blender.json"
    if blender.is_file():
        b = read(blender)
        if b["sha256"] != r["sha256"] or any(not (folder / (v + ".png")).is_file() for v in b["views"]):
            raise ValueError(f"Stale render: {folder}")
        r["blender"] = b
        e.update(self_intersections=b["self_intersection_pairs"], self_intersection_note=b["method"])
        if e["self_intersections"] and "Intersections detected on Blender import" not in r["warnings"]:
            r["warnings"].append("Intersections detected on Blender import")
        if b["triangles"] != e["triangles"]:
            msg = "Blender changed triangle count at import"
            if msg not in r["warnings"]:
                r["warnings"].append(msg)
        write(report, r)
    edges = e.pop("defect_edges")
    payload = folder / "payload.js"
    if not payload.exists() or payload.stat().st_mtime < glb.stat().st_mtime:
        key = folder.relative_to(ROOT).as_posix()
        tmp = payload.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as file:
            file.write(f'registerGLB("{key}","')
            file.write(base64.b64encode(glb.read_bytes()).decode())
            file.write('",' + json.dumps(edges, separators=(",", ":")) + ");")
        tmp.replace(payload)
    p = r["params"]
    label = r["label"]
    title = f"{label} · {p['mode'].upper()} {p['remesh']}"
    if label in SUFFIX:
        title += " · " + SUFFIX[label]
    return dict(
        title=title,
        label=label,
        e=e,
        params=p,
        source=r.get("source_sha256"),
        silhouette=r.get("silhouette"),
        projection=r.get("projection"),
        before=r["before"],
        after=r["after"],
        weights=r.get("weights"),
        dev=(r["after"] or {}).get("deviation"),
        change=r.get("dimension_change_pct"),
        seconds=r["seconds"],
        source_seconds=r.get("source_seconds"),
        gpu_peak_mib=r["gpu_peak_mib"],
        source_peak_mib=r.get("source_peak_mib"),
        intersections=e["self_intersections"],
        warnings=r["warnings"],
        rendered=blender.exists(),
    )


def main():
    catalog = []
    for name, category, seed, _ in CASES:
        display = name.replace("_", " ").title()
        results = [
            package(ROOT / name / label)
            for label in [*VARIANTS, *PROBES, "Parts", "R1", "R2"]
            if (ROOT / name / label / "report.json").is_file()
        ]
        if results:
            catalog.append(
                dict(id=name, name=display, category=category.title(), seed=seed, results=results)
            )
    if not catalog:
        raise RuntimeError("No verified GLB files found")
    (ROOT / "catalog.js").write_text(
        "const catalog=" + json.dumps(catalog, ensure_ascii=False) + ";", encoding="utf-8"
    )
    links = " ".join(
        f'<a href="sheet-{index}.png">{title}</a>'
        for index, title in enumerate(SHEETS, 1)
        if (ROOT / f"sheet-{index}.png").is_file()
    )
    template = (HERE / "viewer/compare.html").read_text(encoding="utf-8")
    (ROOT / "index.html").write_text(template.replace("<!-- sheets -->", links), encoding="utf-8")
    shutil.copyfile(HERE / "viewer/viewer.js", ROOT / "viewer.js")
    with (ROOT / "metrics.csv").open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "id",
                "category",
                "variant",
                "triangles",
                "nonmanifold",
                "open",
                "duplicates",
                "components",
                "intersections",
                "coverage",
                "overlap",
                "seam_rgb",
                "p95_to_source",
                "p95_from_source",
                "source_seconds",
                "source_mib",
                "processing_seconds",
                "processing_mib",
                "mean_iou",
                "minimum_iou",
                "watertight",
                "seam_mip3",
                "base_error",
                "metallic_error",
                "roughness_error",
                "flipped_v_error",
            ]
        )
        for obj in catalog:
            for r in obj["results"]:
                e, d = r["e"], r["dev"]
                writer.writerow(
                    [
                        obj["id"],
                        obj["category"],
                        r["label"],
                        e["triangles"],
                        e["non_manifold_edges"],
                        e["open_edges"],
                        e["duplicate_faces"],
                        e["components"],
                        r["intersections"],
                        e["uv"]["coverage"],
                        e["uv"]["overlap"],
                        e["uv"]["seam_rgb"]["mean"],
                        d and d["final_to_source"]["p95"],
                        d and d["source_to_final"]["p95"],
                        r["source_seconds"],
                        r["source_peak_mib"],
                        r["seconds"],
                        r["gpu_peak_mib"],
                        (r["silhouette"] or {}).get("mean_iou"),
                        (r["silhouette"] or {}).get("minimum_iou"),
                        e["watertight"],
                        e["uv"]["seam_rgb"].get("mip3_mean"),
                        *(
                            (r["projection"] or {}).get(key)
                            for key in ("base_color", "metallic", "roughness", "flipped_v_control")
                        ),
                    ]
                )
    print(len(catalog), "subjects,", sum(len(c["results"]) for c in catalog), "models")


if __name__ == "__main__":
    main()
