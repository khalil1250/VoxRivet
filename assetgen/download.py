"""Install the TRELLIS.2 weights without modifying ComfyUI's shared store."""

import hashlib
import json
import subprocess
from pathlib import Path

from assetgen import DATA
from assetgen.comfy_driver import PRIVATE_MODELS, SHARED_MODELS


def verify(path: Path, item: dict) -> None:
    if path.stat().st_size != item["bytes"]:
        raise ValueError(f"Unexpected size for {path}. Expected {item['bytes']} bytes.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"Checksum mismatch for {path}. Move it aside before retrying.")


def ensure_weight(item: dict, private: Path, shared: Path, *, check: bool) -> None:
    target = private / item["file"]
    for existing in (target, shared / item["file"]):
        if existing.is_file():
            verify(existing, item)
            print(f"Verified {existing}")
            return
    if check:
        raise FileNotFoundError(f"Missing {item['file']}. Run assetgen download.")

    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    if not partial.exists() or partial.stat().st_size < item["bytes"]:
        url = f"https://huggingface.co/{item['repo']}/resolve/main/{item['file']}"
        print(f"Downloading {item['file']}", flush=True)
        try:
            subprocess.run(
                ["curl", "-fL", "--retry", "5", "-C", "-", "-o", str(partial), url], check=True
            )
        except FileNotFoundError:
            raise RuntimeError("Install curl to download model weights.") from None
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"Download failed for {target.name}. Run again to resume.") from exc
    verify(partial, item)
    partial.replace(target)
    print(f"Verified {target}")


def command_download(args) -> int:
    manifest = json.loads((DATA / "config/trellis_manifest.json").read_text(encoding="utf-8"))
    for item in manifest:
        ensure_weight(item, PRIVATE_MODELS, SHARED_MODELS, check=args.check)
    return 0
