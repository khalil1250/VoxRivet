"""Run AssetGen with the isolated ComfyUI interpreter."""

import sys
from pathlib import Path

if __name__ == "__main__":
    # Python -I omits the script directory from the module search path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from assetgen.cli import main

    raise SystemExit(main())
