"""Run Unreal's Python commandlet in a new disposable content-only project."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from benchmarks.run import ROOT

HERE = Path(__file__).resolve().parents[1] / "integrations"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path, required=True, help="Path to UnrealEditor-Cmd.exe")
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="ue_", dir=ROOT))
    (folder / "Content").mkdir()
    (folder / "Config").mkdir()
    project = folder / "AssetCheck.uproject"
    project.write_text(
        json.dumps(
            dict(
                FileVersion=3,
                Plugins=[
                    dict(Name=n, Enabled=True)
                    for n in (
                        "PythonScriptPlugin",
                        "EditorScriptingUtilities",
                        "Interchange",
                        "InterchangeEditor",
                    )
                ],
            )
        )
    )
    report = folder / "result.json"
    job = folder / "job.json"
    items = [
        dict(
            name=name.title().replace("_", ""),
            glb=str(ROOT / name / label / "model.glb"),
            dest="/Game/Check/" + name,
            non_metal=False,
        )
        for name, label in [("bunny", "C"), ("cup", "D"), ("factory_arm", "Parts")]
    ]
    job.write_text(json.dumps(dict(report=str(report), items=items)))
    print("Unreal", project, flush=True)
    env = dict(os.environ, ASSETGEN_IMPORT_JOB=str(job), PYTHONDONTWRITEBYTECODE="1")
    with (folder / "commandlet.log").open("w", encoding="utf-8") as log:
        proc = subprocess.run(
            [
                str(args.editor),
                str(project),
                "-run=pythonscript",
                f"-script={HERE / 'ue_import.py'}",
                "-unattended",
                "-nullrhi",
                "-nop4",
                "-nosplash",
                "-nosound",
                "-stdout",
                "-FullStdOutLogOutput",
                "-NoAnalytics",
            ],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=folder,
            timeout=900,
        )
    if not report.exists():
        raise RuntimeError(f"No report from UE, exit {proc.returncode}. See {folder / 'commandlet.log'}")
    data = json.loads(report.read_text())
    print(json.dumps(data, indent=2))
    if (
        proc.returncode
        or len(data["items"]) != len(items)
        or any(
            "error" in row
            or not {"BaseColorTexture", "MetallicRoughnessTexture", "NormalTexture"}
            <= row["textures"].keys()
            for row in data["items"]
        )
    ):
        raise RuntimeError(f"Unreal checks failed. See {folder}")
    (ROOT / "unreal.json").write_text(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
