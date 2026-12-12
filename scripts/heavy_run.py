#!/usr/bin/env python3
"""delegate's heavy_run.py under this path, run or imported. A regular file: Codex loads no hook from a plugin that
holds a symlink."""
import importlib.util
from pathlib import Path
import runpy
import sys

TARGET = Path(__file__).resolve().parent.parent / "skills" / "delegate" / "scripts" / "heavy_run.py"

if __name__ == "__main__":
    sys.argv[0] = str(TARGET)
    runpy.run_path(str(TARGET), run_name="__main__")
else:
    spec = importlib.util.spec_from_file_location(__name__, TARGET)
    sys.modules[__name__] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules[__name__])
