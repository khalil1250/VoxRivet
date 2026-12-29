"""Run with the ComfyUI interpreter from AssetGen. Integration fixtures are actual TRELLIS.2 results."""

import argparse
import json
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

import level_objects
from assetgen import diagnostics, graphs, settings
from benchmarks.run import ROOT
from comfy_nodes.assetgen_nodes.geometry import topology


class GraphTests(unittest.TestCase):
    def test_remesh_choices(self):
        parser = argparse.ArgumentParser()
        settings.add_options(parser)
        for flags, mode, size in [
            ("", "solid", 512),
            ("--preset solid-512", "solid", 512),
            ("--preset solid-384", "solid", 384),
            ("--preset udf", "udf", 512),
            ("--mode udf --remesh 384", "udf", 384),
        ]:
            with self.subTest(flags=flags):
                cfg = settings.resolve({}, parser.parse_args(flags.split()))
                g = graphs.trellis2("x", "y", **cfg)
                params = g["remesh"]["inputs"]
                self.assertEqual((params["sign_mode"], params["resolution"]), (mode, size))
                self.assertFalse(params["sign_mode.qef"])
                if not flags:
                    self.assertEqual(g, graphs.trellis2("x", "y"))
        with self.assertRaisesRegex(ValueError, "Invalid remesh mode"):
            graphs.trellis2("x", "y", mode="sdf")
        self.assertNotIn("sdf", settings.MODE_CHOICES)

    def test_legacy(self):
        g = graphs.trellis2("x.png", "x", mode="udf", remesh=768)
        self.assertEqual(
            g["remesh"]["inputs"],
            dict(
                mesh=["info", 0],
                resolution=768,
                sign_mode="udf",
                band=1.0,
                project_back=0.0,
                fix_poles=False,
                smooth_iters=20,
                drop_small_components=0.01,
                precluster_max_verts=20000000,
                **{
                    "sign_mode.qef": False,
                    "sign_mode.drop_inverted_components": False,
                    "sign_mode.drop_enclosed_components": False,
                },
            ),
        )
        self.assertFalse(any(n["class_type"].startswith("AssetGen") for n in g.values()))
        self.assertEqual(g["unwrap"]["inputs"]["padding"], 1)
        self.assertEqual(g["unwrap"]["inputs"]["weld_distance"], 0.0002)
        self.assertEqual(g["up"]["inputs"]["target_resolution"], 1536)
        self.assertEqual(g["dec"]["inputs"]["target_face_count"], 60000)

    def test_native_options(self):
        for mode, keys in [
            ("udf", {"qef", "drop_inverted_components", "drop_enclosed_components"}),
            ("solid", {"qef", "fill"}),
        ]:
            g = graphs.trellis2("x", "y", mode=mode, remesh=384, validate=True, qef=True)
            params = g["remesh"]["inputs"]
            self.assertEqual({k.split(".")[1] for k in params if k.startswith("sign_mode.")}, keys)
            self.assertTrue(params["sign_mode.qef"])
            self.assertEqual(g["before"]["inputs"]["mesh"], ["info", 0])
            self.assertEqual(g["after"]["inputs"]["mesh"], ["dec", 0])
            self.assertEqual(g["smooth1"]["inputs"]["mesh"], ["after", 0])
            self.assertEqual(g["bake"]["inputs"]["reference_mesh"], ["mesh", 0])
            for i, slot in enumerate(["base_color", "metallic", "roughness"]):
                self.assertEqual(g["apply"]["inputs"][slot], ["bake", i])

    def test_cached_path(self):
        g = graphs.trellis2("", "model", mode="solid", source_key="a" * 64)
        self.assertNotIn("ks_tex", g)
        self.assertNotIn("img_crop", g)
        self.assertEqual(g["bake"]["inputs"]["voxel_colors"], ["mesh", 1])

    def test_preserve(self):
        g = graphs.trellis2("", "p", mode="auto", category="moving")
        self.assertEqual(g["remesh"]["inputs"]["drop_small_components"], 0)
        self.assertEqual(g["dec"]["inputs"]["target_face_count"], ["parts", 2])
        self.assertEqual(g["smooth1"]["inputs"]["mesh"], ["join_lo", 0])
        self.assertEqual(g["nrm"]["inputs"]["high_poly"], ["join_hi", 0])

    def test_auto_guard(self):
        cfg = settings.config()
        cfg["auto"]["untested"] = "solid"
        with self.assertRaises(ValueError):
            settings.resolve(dict(mode="auto", category="untested"), policy=cfg)
        self.assertEqual(settings.resolve(dict(mode="auto", category="new"))["mode"], "udf")
        self.assertEqual(settings.resolve(dict(mode="udf", category="human"), policy=cfg)["mode"], "udf")
        self.assertEqual(settings.resolve(dict(mode="auto", category="hollow"))["mode"], "udf")
        for category, size in (("animal", 384), ("human", 384), ("monster", 512)):
            auto = settings.resolve(dict(mode="auto", category=category))
            self.assertEqual((auto["mode"], auto["remesh"]), ("solid", size))
            self.assertEqual(settings.resolve(dict(category=category))["mode"], "solid")
        self.assertEqual(
            settings.resolve(dict(mode="auto", category="animal", remesh=512))["remesh"], 512
        )

    def test_cli_precedence(self):
        p = argparse.ArgumentParser()
        settings.add_options(p)
        args = p.parse_args(
            ["--preset", "game-ready", "--target-triangle-count", "24500", "--mode", "solid", "--no-qef"]
        )
        cfg = settings.resolve(dict(remesh=768, faces=3000), args)
        self.assertEqual(
            (cfg["remesh"], cfg["faces"], cfg["mode"], cfg["qef"]), (384, 24500, "solid", False)
        )
        for invalid in [
            dict(padding=17),
            dict(fill=float("nan")),
            dict(preserve="false"),
            dict(smooth_iters=21),
        ]:
            with self.assertRaises(ValueError):
                settings.resolve(invalid)

    def test_approval_token(self):
        catalog = level_objects.read_catalog(level_objects.EXAMPLE_MANIFEST)
        human = next(o for o in catalog["objects"] if o["id"] == "artist")
        auto = argparse.Namespace(mode="auto", preset="game-ready")
        self.assertEqual(level_objects.model_settings(human, auto)["mode"], "solid")
        for item in catalog["objects"]:
            cfg = level_objects.model_settings(item)
            self.assertEqual((cfg["mode"], cfg["remesh"]), ("solid", 512), item["id"])
        obj = catalog["objects"][0]
        old = level_objects.model_job(obj, "x")[1]
        new = level_objects.model_job(obj, "x", argparse.Namespace(mode="udf"))[1]
        self.assertNotEqual(old, new)
        self.assertEqual(old, level_objects.model_job(obj, "x")[1])

    def test_cases(self):
        cases = json.loads(
            (Path(__file__).resolve().parents[1] / "benchmarks/benchmark.json").read_text()
        )
        self.assertEqual(len(set(c[0] for c in cases)), 20)
        counts = Counter(c[1] for c in cases)
        self.assertEqual(sorted(counts.values()), [2] * 7 + [3, 3])

    def test_batch_dialog(self):
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError as exc:
            self.skipTest(str(exc))

        try:
            parent = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        parent.withdraw()
        parser = argparse.ArgumentParser()
        settings.add_options(parser)
        args = parser.parse_args([])
        choices = {}

        def apply_preset():
            (dialog,) = parent.winfo_children()
            (frame,) = dialog.winfo_children()
            controls = frame.winfo_children()
            presets = [w for w in controls if isinstance(w, ttk.Combobox)]
            choices["preset"] = presets[0]["values"]
            choices["mode"] = presets[1]["values"]
            presets[0].set("solid-384")
            next(w for w in controls if isinstance(w, ttk.Button)).invoke()

        try:
            parent.after(25, apply_preset)
            parent.after(3000, parent.destroy)
            level_objects.edit_settings(parent, args)
            cfg = settings.resolve({}, args)
            self.assertTrue({"solid-512", "solid-384", "udf"}.issubset(choices["preset"]))
            self.assertNotIn("sdf", choices["mode"])
            self.assertEqual((cfg["mode"], cfg["remesh"]), ("solid", 384))
        finally:
            parent.destroy()


class Measurements(unittest.TestCase):
    def test_seam_and_duplicates(self):
        # Small arrays exercise indexing only, never used as benchmark objects.
        v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]], dtype="f4")
        f = np.array([[0, 2, 1], [4, 1, 3], [1, 2, 3], [2, 4, 3]], dtype="i4")
        clean = topology(v, f, seams=True)
        self.assertEqual(clean["geometric_vertices"], 4)
        self.assertTrue(clean["watertight"] and clean["consistent_winding"])
        bad = topology(v, np.vstack((f, f[0], [1, 1, 3])), seams=True, markers=True)
        self.assertEqual(bad["duplicate_faces"], 1)
        self.assertEqual(bad["degenerate_faces"], 1)
        self.assertGreater(bad["non_manifold_edges"], 0)
        self.assertTrue(bad["defect_edges"])

    def test_uv_overlap(self):
        tri = np.array([[[0.0, 0.0], [8.0, 0.0], [0.0, 8.0]]])
        covered, overlap = diagnostics.coverage(tri, 8)
        self.assertGreater(covered, 0)
        self.assertEqual(overlap, 0)
        self.assertEqual(diagnostics.coverage(np.repeat(tri, 2, axis=0), 8), (covered, covered))

    @unittest.skipUnless((ROOT / "bunny/R2/model.glb").exists(), "Run rig6_audit.py first")
    def test_actual_glb(self):
        model = ROOT / "bunny/R2/model.glb"
        r = diagnostics.audit_glb(model)
        self.assertTrue(all(x["valid"] for x in r["textures"].values()))
        self.assertGreater(r["uv"]["seam_vertices"], 0)
        self.assertLess(r["geometric_vertices"], r["vertices"])
        self.assertGreater(r["uv"]["coverage"], 0)
        self.assertEqual(r["triangles"], 28000)


if __name__ == "__main__":
    unittest.main()
