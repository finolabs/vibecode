#!/usr/bin/env python3
"""Detect a repository's CSS layout framework and print the grid profile for one viewport width.

Read-only, standard library only, no network. It walks the repository without following symbolic links, skips
dependency and build folders, reads at most MAX_FILES small files (package.json, Tailwind and Bootstrap sources)
and prints one JSON object: the framework found, the file that showed it, and for --width the profile that
grid.js and grid-overlay.js read from globalThis.__fnlGrid. Values come from each framework's primary
documentation (docs/specs/ui-review-grid.md, "Framework research", read 2026-12-10); a value the repository
overrides in a form this script cannot read is marked uncertain.

Exit 0 with the JSON, or 2 with {"ok": false, "reason": ...}.
"""
import argparse
import json
import os
import re
import stat
import sys

MAX_FILES = 400
MAX_ENTRIES = 20000
MAX_BYTES = 512 * 1024
MAX_DEPTH = 6
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".next", ".nuxt", "out", "vendor", "coverage", ".cache",
             ".venv", "venv", "__pycache__", ".finolabs"}
ROOT_PX = 16

# Framework facts, each from the primary documentation named in the spec's "Framework research" table.
FRAMEWORKS = {
    "tailwind": {
        "base": 4,  # --spacing: 0.25rem
        "breakpoints": [("base", 0), ("sm", 640), ("md", 768), ("lg", 1024), ("xl", 1280), ("2xl", 1536)],
        "columns": None,  # Tailwind ships no column grid: majors come from the product's own tokens (Q2)
        "gutter": None,
        "containers": {"sm": 640, "md": 768, "lg": 1024, "xl": 1280, "2xl": 1536},  # .container max-width
        "padding": None,  # .container adds no padding and does not centre
        "scale": None,  # every multiple of the 4 px step
    },
    "bootstrap": {
        "base": 4,
        "breakpoints": [("xs", 0), ("sm", 576), ("md", 768), ("lg", 992), ("xl", 1200), ("xxl", 1400)],
        "columns": 12,
        "gutter": 24,  # $grid-gutter-width: 1.5rem
        "containers": {"sm": 540, "md": 720, "lg": 960, "xl": 1140, "xxl": 1320},
        "padding": 12,  # half a gutter on each side of .container and of each column
        "scale": [4, 8, 16, 24, 48],  # $spacers 1..5 with $spacer 1rem
    },
    "carbon": {
        "base": 8,  # 2x grid mini unit
        "breakpoints": [("sm", 320), ("md", 672), ("lg", 1056), ("xlg", 1312), ("max", 1584)],
        "columns": {"sm": 4, "md": 8, "lg": 16, "xlg": 16, "max": 16},
        "margins": {"sm": 0, "md": 16, "lg": 16, "xlg": 16, "max": 24},
        "padding": 16,
        "gutter": 32,
        "containers": {"max": 1584},
        "scale": [2, 4, 8, 12, 16, 24, 32, 40, 48, 64, 80, 96, 160],
    },
    "atlassian": {
        "base": 8,  # space.100
        "breakpoints": [("base", 0)],
        "columns": None,
        "gutter": None,
        "containers": {},
        "padding": None,
        "scale": [2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80],
    },
}
DEPENDENCIES = {
    "tailwindcss": "tailwind", "@tailwindcss/vite": "tailwind", "@tailwindcss/postcss": "tailwind",
    "bootstrap": "bootstrap",
    "@carbon/react": "carbon", "@carbon/styles": "carbon", "@carbon/grid": "carbon", "carbon-components": "carbon",
    "@atlaskit/tokens": "atlassian", "@atlaskit/primitives": "atlassian",
}
TAILWIND_CONFIG = re.compile(r"tailwind\.config\.(js|cjs|mjs|ts)$")
TAILWIND_IMPORT = re.compile(r"""@import\s+["']tailwindcss["']""")
BOOTSTRAP_IMPORT = re.compile(r"""@(?:import|use|forward)\s+["'][^"']*bootstrap(?:/scss)?(?:/bootstrap)?["']""")
THEME_BLOCK = re.compile(r"@theme\b[^{]*\{([^}]*)\}")
LENGTH = r"(-?\d+(?:\.\d+)?)(px|rem)"


class Refused(Exception):
    pass


def px(number, unit):
    value = float(number) * (ROOT_PX if unit == "rem" else 1)
    return int(value) if value == int(value) else round(value, 3)


def read_small(path):
    """The text of a regular file no larger than MAX_BYTES, opened without following a symbolic link."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        data = b""
        while len(data) <= MAX_BYTES:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
        return data[:MAX_BYTES].decode("utf-8", "replace")
    finally:
        os.close(fd)


def candidates(repo):
    """Paths worth reading, found by a bounded walk that never follows a symbolic link."""
    found, entries = [], 0
    base_depth = repo.rstrip(os.sep).count(os.sep)
    for folder, dirs, files in os.walk(repo, followlinks=False):
        depth = folder.count(os.sep) - base_depth
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(folder, d))
                         and depth < MAX_DEPTH)
        for name in sorted(files):
            entries += 1
            if entries > MAX_ENTRIES or len(found) >= MAX_FILES:
                return found
            if name == "package.json" or TAILWIND_CONFIG.search(name) or name.endswith((".css", ".scss")):
                path = os.path.join(folder, name)
                if not os.path.islink(path):
                    found.append(path)
    return found


def detect(repo):
    """Each framework the repository shows, with the first file that showed it and any overrides read."""
    seen, overrides, uncertain = {}, {}, []

    def mark(name, path):
        seen.setdefault(name, os.path.relpath(path, repo))

    for path in candidates(repo):
        text = read_small(path)
        if text is None:
            continue
        name = os.path.basename(path)
        if name == "package.json":
            try:
                data = json.loads(text)
            except ValueError:
                continue
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                for dep in (data.get(key) or {}) if isinstance(data, dict) else {}:
                    if dep in DEPENDENCIES:
                        mark(DEPENDENCIES[dep], path)
        elif TAILWIND_CONFIG.search(name):
            mark("tailwind", path)
            if re.search(r"\b(screens|spacing|container)\s*:", text):
                uncertain.append("tailwind config overrides screens, spacing or container in JavaScript; "
                                 "the defaults are used")
        else:
            if TAILWIND_IMPORT.search(text):
                mark("tailwind", path)
            for block in THEME_BLOCK.findall(text):
                t = overrides.setdefault("tailwind", {})
                for key, number, unit in re.findall(r"--breakpoint-([a-z0-9]+)\s*:\s*" + LENGTH, block):
                    t.setdefault("breakpoints", {})[key] = px(number, unit)
                m = re.search(r"--spacing\s*:\s*" + LENGTH, block)
                if m:
                    t["base"] = px(*m.groups())
            if name.endswith(".scss") and BOOTSTRAP_IMPORT.search(text):
                mark("bootstrap", path)
            b = overrides.setdefault("bootstrap", {}) if "$grid-" in text or "$container-max-widths" in text else None
            if b is not None:
                m = re.search(r"\$grid-columns\s*:\s*(\d+)", text)
                if m:
                    b["columns"] = int(m.group(1))
                m = re.search(r"\$grid-gutter-width\s*:\s*" + LENGTH, text)
                if m:
                    b["gutter"] = px(*m.groups())
                for var, key in (("$grid-breakpoints", "breakpoints"), ("$container-max-widths", "containers")):
                    m = re.search(re.escape(var) + r"\s*:\s*\(([^)]*)\)", text)
                    if m:
                        pairs = re.findall(r"([a-z0-9]+)\s*:\s*" + LENGTH, m.group(1))
                        if pairs:
                            b[key] = {k: px(n, u) for k, n, u in pairs}
                        else:
                            uncertain.append(var + " is set in a form this script cannot read")
    return seen, {k: v for k, v in overrides.items() if v}, uncertain


def framework_data(name, override):
    data = json.loads(json.dumps(FRAMEWORKS[name]))
    data["breakpoints"] = [list(bp) for bp in data["breakpoints"]]
    if name == "tailwind":
        if "base" in override:
            data["base"] = override["base"]
        if "breakpoints" in override:
            known = dict(data["breakpoints"])
            known.update(override["breakpoints"])
            data["breakpoints"] = sorted(([k, v] for k, v in known.items()), key=lambda bp: bp[1])
            data["containers"] = {k: v for k, v in known.items() if v}
    if name == "bootstrap":
        for key in ("columns", "gutter"):
            if key in override:
                data[key] = override[key]
        if "gutter" in override:
            data["padding"] = override["gutter"] / 2
        if "breakpoints" in override:
            data["breakpoints"] = sorted(([k, v] for k, v in override["breakpoints"].items()), key=lambda bp: bp[1])
        if "containers" in override:
            data["containers"] = override["containers"]
    return data


def profile_for(name, data, width):
    """The grid profile at one viewport width: breakpoint, columns, container and the majors in page pixels."""
    active = data["breakpoints"][0][0]
    for bp, minimum in data["breakpoints"]:
        if width >= minimum:
            active = bp
    columns = data["columns"].get(active) if isinstance(data["columns"], dict) else data["columns"]
    container = data["containers"].get(active)
    for bp, minimum in data["breakpoints"]:
        if minimum <= width and bp in data["containers"]:
            container = data["containers"][bp]
    if name == "carbon":
        margin = data["margins"][active]
        container = min(width, data["containers"]["max"])
        left = (width - container) / 2 + margin
        inner = container - 2 * margin
    elif name == "bootstrap":
        container = min(width, container) if container else width
        left = (width - container) / 2
        inner = container
        margin = data["padding"]
    else:
        container = min(width, container) if container else None
        left, inner, margin = 0, None, None
    majors = None
    if columns and inner:
        step = inner / columns
        majors = [round(left + data["padding"] + i * step, 2) for i in range(columns)]
    return {
        "root": "html", "base": data["base"], "lineStep": 4, "majors": majors,
        "margin": round(left + (data["padding"] or 0), 2) if majors else None,
        "scale": data["scale"] or [], "frameworkBase": data["base"],
        "container": container, "breakpoint": active, "columns": columns, "gutter": data["gutter"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="the repository folder to read")
    parser.add_argument("--width", type=int, help="the viewport width in CSS px to build the profile for")
    parser.add_argument("--framework", choices=sorted(FRAMEWORKS), help="use this framework, found or not")
    args = parser.parse_args(argv)
    try:
        repo = os.path.realpath(args.repo)
        if not os.path.isdir(repo):
            raise Refused("--repo is not a folder")
        if args.width is not None and not 200 <= args.width <= 8192:
            raise Refused("--width must be between 200 and 8192 CSS px")
        seen, overrides, uncertain = detect(repo)
        name = args.framework
        if name is None and len(seen) == 1:
            name = next(iter(seen))
        out = {"ok": True, "found": seen, "framework": name, "uncertain": uncertain}
        if name is None and len(seen) > 1:
            out["reason"] = "more than one framework found; pass --framework"
        if name:
            data = framework_data(name, overrides.get(name, {}))
            out["source"] = seen.get(name, "--framework")
            out["overrides"] = overrides.get(name, {})
            if args.width is not None:
                out["profile"] = profile_for(name, data, args.width)
                if out["profile"]["majors"] is None:
                    out["uncertain"].append(name + " has no column grid: majors come from the product's grid tokens, "
                                            "or the text-edge check is skipped")
        print(json.dumps(out, sort_keys=True))
        return 0
    except (Refused, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "reason": str(exc) if isinstance(exc, Refused) else exc.__class__.__name__}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
