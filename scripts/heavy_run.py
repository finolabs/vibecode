#!/usr/bin/env python3
"""Run delegate's heavy_run.py under this path. A regular file: Codex loads no hook from a plugin that holds a symlink."""
from pathlib import Path
import runpy
import sys

TARGET = Path(__file__).resolve().parent.parent / "skills" / "delegate" / "scripts" / "heavy_run.py"

if __name__ == "__main__":
    sys.argv[0] = str(TARGET)
    runpy.run_path(str(TARGET), run_name="__main__")
