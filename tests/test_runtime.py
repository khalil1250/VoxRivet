"""Opt-in integration tests. Run after the benchmark, with the ComfyUI interpreter."""

import os
import unittest


@unittest.skipUnless(os.environ.get("ASSETGEN_TEST_GPU") == "1", "Set ASSETGEN_TEST_GPU=1 for CUDA")
class NativeGraph(unittest.TestCase):
    def test_components_and_resume(self):
        from benchmarks.run import ROOT, WORK, benchmark_server, digest, read, variant, wait_for_gpu

        wait_for_gpu(7500)
        with benchmark_server("integration") as server:
            for name in ("sana", "factory_arm", "desk_fan"):
                with self.subTest(name=name):
                    meta = read(ROOT / name / "source.json")
                    cache = WORK / "output/sources" / (meta["key"] + ".safetensors")
                    self.assertEqual(digest(cache), meta["sha256"])
                    options = dict(mode="solid", remesh=384, preserve=True, padding=4)
                    variant(server, meta, "Parts", options)
                    report = ROOT / name / "Parts/report.json"
                    data = read(report)
                    self.assertGreater(data["before"]["components"], 1)
                    self.assertGreaterEqual(data["after"]["components"], data["before"]["components"])
                    self.assertGreaterEqual(data["exported"]["components"], data["before"]["components"])
                    self.assertTrue(all(t["valid"] for t in data["exported"]["textures"].values()))
                    stamp = report.stat().st_mtime_ns
                    variant(server, meta, "Parts", options)
                    self.assertEqual(report.stat().st_mtime_ns, stamp)


if __name__ == "__main__":
    unittest.main()
