"""End-to-end audit of generated files, with no inference and no write access to the sources."""

import json
import tempfile
import unittest
from pathlib import Path

from assetgen import glb
from benchmarks.run import CASES, PROBES, ROOT, VARIANTS, WORK, digest, read, variant


@unittest.skipUnless((ROOT / "sword/D/report.json").exists(), "Run python -m benchmarks.run all first")
class Results(unittest.TestCase):
    def test_matched_variants(self):
        for case in CASES:
            name, category, seed, _ = case
            with self.subTest(name=name):
                meta = read(ROOT / name / "source.json")
                self.assertEqual(digest(ROOT / name / "reference.png"), meta["image_sha256"])
                self.assertEqual(meta["seed"], seed)
                cache = WORK / "output/sources" / (meta["key"] + ".safetensors")
                self.assertEqual(digest(cache), meta["sha256"])
                variants = VARIANTS.copy()
                if name in ("bunny", "cup", "factory_arm"):
                    variants.update({k: variants["C"] | params for k, params in PROBES.items()})
                for k, params in variants.items():
                    r = read(ROOT / name / k / "report.json")
                    self.assertEqual(r["source_sha256"], meta["sha256"])
                    self.assertEqual(r["seed"], seed)
                    self.assertEqual(r["image_sha256"], meta["image_sha256"])
                    self.assertEqual(r["graph"]["mesh"]["inputs"]["key"], meta["key"])
                    self.assertEqual(r["params"]["category"], category)
                    self.assertEqual(r["params"]["faces"], 28000)
                    self.assertEqual(r["params"]["texture"], params.get("texture", 2048))
                    self.assertTrue(0 < r["silhouette"]["mean_iou"] <= 1)
                    self.assertEqual(len(r["silhouette"]["views"]), 6)
                    self.assertGreater(r["projection"]["samples"], 0)
                    self.assertGreater(r["seconds"], 0)
                    # A matching output must take the verification path without a live server.
                    variant(None, meta, k, params)

    def test_import_and_publication(self):
        from PIL import Image

        catalog = json.loads(
            (ROOT / "catalog.js")
            .read_text(encoding="utf-8")
            .removeprefix("const catalog=")
            .removesuffix(";")
        )
        self.assertEqual(len(catalog), 20)
        self.assertEqual(set(VARIANTS), {"A", "B", "C", "D"})
        for obj in catalog:
            self.assertNotIn("E", {row["label"] for row in obj["results"]})
            for row in obj["results"]:
                folder = ROOT / obj["id"] / row["label"]
                with self.subTest(path=folder):
                    r = read(folder / "report.json")
                    model = folder / "model.glb"
                    self.assertEqual(digest(model), r["sha256"])
                    self.assertEqual(r["blender"]["sha256"], r["sha256"])
                    self.assertTrue(all(r["blender"]["shader_links"].values()))
                    self.assertEqual(
                        {i["color_space"] for i in r["blender"]["images"]}, {"sRGB", "Non-Color"}
                    )
                    self.assertTrue(all(x["valid"] for x in r["exported"]["textures"].values()))
                    self.assertEqual(len(r["blender"]["views"]), 6)
                    for view in r["blender"]["views"]:
                        with Image.open(folder / (view + ".png")) as im:
                            self.assertEqual(im.size, (448, 448))
                            self.assertIsNotNone(im.getchannel("A").getbbox())
                    doc, _ = glb.read_glb(model)
                    attrs = doc["meshes"][0]["primitives"][0]["attributes"]
                    self.assertTrue({"TEXCOORD_0", "POSITION", "NORMAL", "TANGENT"} <= attrs.keys())
                    self.assertGreater((folder / "payload.js").stat().st_size, model.stat().st_size)

    def test_fit_and_pbr(self):
        src = ROOT / "cup/D/model.glb"
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "fitted.glb"
            fit = glb.fit(src, dst, largest_cm=15)
            self.assertEqual(max(fit["size_cm"]), 15)
            original, buffer = glb.read_glb(src)
            doc, blob = glb.read_glb(dst)
            self.assertEqual(doc["materials"], original["materials"])
            self.assertEqual(blob, buffer)

    def test_automatic_weights(self):
        for name in ("sana", "leo", "mei"):
            for k in VARIANTS:
                r = read(ROOT / name / k / "report.json")
                w = r["weights"]
                self.assertEqual(w["sha256"], r["sha256"])
                self.assertEqual(w["operator_status"], ["FINISHED"])
                self.assertGreater(w["moving_foot_median"], w["static_foot_median"])

    @unittest.skipUnless((ROOT / "unreal.json").exists(), "Run check_unreal.py first")
    def test_unreal(self):
        items = read(ROOT / "unreal.json")["items"]
        self.assertEqual(len(items), 3)
        for item in items:
            self.assertNotIn("error", item)
            tex = item["textures"]
            self.assertTrue(tex["BaseColorTexture"]["srgb"])
            self.assertFalse(tex["NormalTexture"]["srgb"])
            self.assertFalse(tex["MetallicRoughnessTexture"]["srgb"])
            self.assertEqual(tex["OcclusionTexture"]["asset"], tex["MetallicRoughnessTexture"]["asset"])


if __name__ == "__main__":
    unittest.main()
