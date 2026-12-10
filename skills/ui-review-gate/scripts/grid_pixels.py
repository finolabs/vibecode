#!/usr/bin/env python3
"""ui-review-gate screenshot analyser: find the painted edges in a PNG capture and measure them against the grid.

Usage:
  python3 -I grid_pixels.py --png <capture.png> --grid <grid.js output.json>
  python3 -I grid_pixels.py --png <export.png> --profile <profile.json>

The capture is the viewport with the grid overlay off, taken at the width and scroll position of the grid.js run.
With --grid, the saved grid.js output gives the profile, the grid root's box and scale and the device pixel ratio,
and every pixel edge is cross-checked against the code's boxes and text edges. With --profile (a native export, such
as a slide deck exported to PNG), a JSON object gives the profile itself: base, majors, margin, lineStep, and
canvasWidth (or dpr), origin and scale.

Python standard library only: a PNG decoder over zlib and projection profiles over the decoded rows. Reads its inputs
only: no network, no write, no child process. Bounded: a regular file of at most 32 MiB, at most 16,384 px a side and
25 million pixels, inflated data exactly the size the header implies, JSON inputs at most 4 MiB. Prints one JSON
object and exits 0, or prints {"ok": false, "reason": ...} and exits 2. It never prints pixel values.
"""
import argparse
import bisect
import json
import math
import os
import stat
import struct
import sys
import zlib

MAX_FILE = 32 * 1024 * 1024
MAX_JSON = 4 * 1024 * 1024
MAX_SIDE = 16384
MAX_PIXELS = 25_000_000
LIMIT = 300
SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class Refused(Exception):
    """An input the analyser will not read, with the reason."""


def read_bounded(path, limit):
    """Read a regular file of at most limit bytes, without following it into a FIFO or a device."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0))
    except OSError as error:
        raise Refused(f"cannot open {os.path.basename(path)}: {error.strerror}")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Refused(f"{os.path.basename(path)} is not a regular file")
        if info.st_size > limit:
            raise Refused(f"{os.path.basename(path)} is larger than {limit} bytes")
        chunks, total = [], 0
        while True:
            chunk = os.read(fd, min(1 << 20, limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > limit:
                raise Refused(f"{os.path.basename(path)} is larger than {limit} bytes")
        return b"".join(chunks)
    finally:
        os.close(fd)


_MASKS = {}


def _add_bytes(a, b):
    """Bytewise (a + b) mod 256 over two equal-length byte strings, without a Python loop."""
    n = len(a)
    if n not in _MASKS:
        _MASKS[n] = (int.from_bytes(b"\x7f" * n, "big"), int.from_bytes(b"\x80" * n, "big"))
    low, high = _MASKS[n]
    x, y = int.from_bytes(a, "big"), int.from_bytes(b, "big")
    return bytearray((((x & low) + (y & low)) ^ ((x ^ y) & high)).to_bytes(n, "big"))


def decode_png(data, max_pixels=MAX_PIXELS):
    """Decode an 8-bit, non-interlaced PNG into (width, height, rows); each row is (red, green, blue) bytes,
    with any alpha composed on white."""
    if data[:8] != SIGNATURE:
        raise Refused("not a PNG file")
    pos, header, palette, transparency, parts, ended = 8, None, None, None, [], False
    while pos + 12 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 8 + length
        if end + 4 > len(data):
            raise Refused("truncated chunk")
        body = data[pos + 8:end]
        if zlib.crc32(kind + body) & 0xFFFFFFFF != struct.unpack(">I", data[end:end + 4])[0]:
            raise Refused("bad CRC in a %s chunk" % kind.decode("latin-1", "replace"))
        pos = end + 4
        if kind == b"IHDR":
            if len(body) != 13 or header is not None:
                raise Refused("bad IHDR chunk")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            transparency = body
        elif kind == b"IDAT":
            parts.append(body)
        elif kind == b"IEND":
            ended = True
            break
    if header is None or not ended or not parts:
        raise Refused("missing IHDR, IDAT or IEND chunk")
    width, height, depth, colour, method, filtering, interlace = header
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE) or width * height > max_pixels:
        raise Refused(f"image of {width} by {height} px is over the size limit")
    if colour not in CHANNELS or method != 0 or filtering != 0:
        raise Refused(f"colour type {colour} or method is not supported")
    if depth != 8:
        raise Refused(f"bit depth {depth} is not supported; capture at 8 bits per channel")
    if interlace != 0:
        raise Refused("interlaced PNG is not supported")
    if colour == 3 and (not palette or len(palette) % 3):
        raise Refused("palette image without a valid palette")
    bpp = CHANNELS[colour]
    stride = width * bpp
    expected = height * (stride + 1)
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(b"".join(parts), expected + 1)
    except zlib.error:
        raise Refused("corrupt image data")
    if len(raw) != expected:
        raise Refused("image data size does not match the header")
    rows, prev = [], bytearray(stride)
    for y in range(height):
        at = y * (stride + 1)
        kind, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            line = _add_bytes(line, prev)
        elif kind == 3:
            for i in range(stride):
                line[i] = (line[i] + (((line[i - bpp] if i >= bpp else 0) + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise Refused(f"unknown row filter {kind}")
        rows.append(_to_rgb(bytes(line), colour, width, palette, transparency))
        prev = line
    return width, height, rows


def _over_white(channel, alpha):
    return bytes((c * a + 255 * (255 - a) + 127) // 255 for c, a in zip(channel, alpha))


def _to_rgb(line, colour, width, palette, transparency):
    if colour == 2:
        return line[0::3], line[1::3], line[2::3]
    if colour == 0:
        return line, line, line
    if colour == 4:
        grey, alpha = line[0::2], line[1::2]
        grey = grey if alpha == b"\xff" * width else _over_white(grey, alpha)
        return grey, grey, grey
    if colour == 6:
        red, green, blue, alpha = line[0::4], line[1::4], line[2::4], line[3::4]
        if alpha != b"\xff" * width:
            red, green, blue = (_over_white(c, alpha) for c in (red, green, blue))
        return red, green, blue
    tables = []
    for k in range(3):
        entries = bytearray(256)
        for i in range(len(palette) // 3):
            value = palette[3 * i + k]
            a = transparency[i] if transparency and i < len(transparency) else 255
            entries[i] = (value * a + 255 * (255 - a) + 127) // 255
        tables.append(bytes(entries))
    return tuple(line.translate(t) for t in tables)


def load_json(path):
    try:
        value = json.loads(read_bounded(path, MAX_JSON).decode("utf-8"))
        if isinstance(value, str):
            value = json.loads(value)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise Refused(f"{os.path.basename(path)} is not JSON")
    if not isinstance(value, dict):
        raise Refused(f"{os.path.basename(path)} does not hold a JSON object")
    return value


def _number(value, name, low, high, default=None):
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise Refused(f"{name} must be a number from {low} to {high}")
    return float(value)


def _profile(source):
    majors = source.get("majors")
    if majors is not None:
        if not isinstance(majors, list) or len(majors) > 400:
            raise Refused("majors must be a list of at most 400 numbers, or null")
        majors = sorted(_number(m, "a major", -MAX_SIDE, MAX_SIDE) for m in majors) or None
    return {"base": _number(source.get("base"), "base", 1, 256, 8.0),
            "lineStep": _number(source.get("lineStep"), "lineStep", 1, 256, 4.0),
            "margin": _number(source.get("margin"), "margin", 0, MAX_SIDE, 0.0), "majors": majors}


def resolve(args, width):
    """Return (profile, root box in viewport px, scale, device pixel ratio, grid output or None)."""
    if args.grid:
        grid = load_json(args.grid)
        if grid.get("snippet") != "grid" or not grid.get("ok"):
            raise Refused("the --grid file is not a successful grid.js result")
        profile = _profile(grid.get("profile") or {})
        root = grid.get("root") or {}
        box = [_number(root.get(k), "root " + k, -MAX_SIDE * 4, MAX_SIDE * 4) for k in ("left", "top", "width", "height")]
        scale = _number(root.get("scale"), "root scale", 0.01, 100)
        dpr = _number(args.dpr if args.dpr is not None else grid.get("devicePixelRatio"), "devicePixelRatio", 0.25, 8, 1.0)
        view = _number((grid.get("viewport") or {}).get("width"), "viewport width", 1, MAX_SIDE)
        if abs(width - view * dpr) > 24 * dpr:
            raise Refused(f"the capture is {width} px wide, but the grid.js viewport is {view:g} CSS px at ratio {dpr:g}: "
                          "capture the same viewport the snippet measured")
        return profile, box, scale, dpr, grid
    source = load_json(args.profile)
    profile = _profile(source)
    origin = source.get("origin") or [0, 0]
    if not isinstance(origin, list) or len(origin) != 2:
        raise Refused("origin must be [x, y]")
    ox, oy = (_number(v, "origin", -MAX_SIDE, MAX_SIDE) for v in origin)
    scale = _number(source.get("scale"), "scale", 0.01, 100, 1.0)
    if args.dpr is not None:
        dpr = _number(args.dpr, "dpr", 0.25, 8)
    elif source.get("dpr") is not None:
        dpr = _number(source.get("dpr"), "dpr", 0.25, 8)
    else:
        dpr = width / _number(source.get("canvasWidth"), "canvasWidth", 1, MAX_SIDE, float(width))
    canvas_w = _number(source.get("canvasWidth"), "canvasWidth", 1, MAX_SIDE, width / dpr)
    canvas_h = _number(source.get("canvasHeight"), "canvasHeight", 1, MAX_SIDE, MAX_SIDE)
    return profile, [ox, oy, canvas_w * scale, canvas_h * scale], scale, dpr, None


def _runs(values, step=1):
    """Split a sorted list of integers into (first, last) runs of consecutive values."""
    runs, start, prev = [], None, None
    for v in values:
        if start is None:
            start = prev = v
        elif v - prev <= step:
            prev = v
        else:
            runs.append((start, prev))
            start = prev = v
    if start is not None:
        runs.append((start, prev))
    return runs


def find_edges(rows, region, k, threshold, min_length):
    """Painted edges inside region (x0, y0, x1, y1, device px): vertical and horizontal edge segments, and the
    columns where ink starts after a blank run (text line starts). k is device px per root px."""
    x0, y0, x1, y1 = region
    sy = max(1, int(k))
    blank = max(2, int(round(8 * k)))
    band = max(1, int(math.ceil(4 * k / sy)))
    min_run = max(2, int(math.ceil(min_length * k / sy)))
    cols, starts, cache, row_hits = {}, {}, None, []
    for yi, y in enumerate(range(y0, y1, sy)):
        red, green, blue = (c[x0:x1] for c in rows[y])
        key = (red, green, blue)
        if cache is None or cache[0] != key:
            diffs = [max(abs(a - b), abs(c - d), abs(e - f)) for a, b, c, d, e, f in
                     zip(red[1:], red, green[1:], green, blue[1:], blue)]
            hits, clean, last = [], [], -blank - 1
            for i, v in enumerate(diffs):
                if v >= threshold:
                    hits.append(i)
                    if i - last > blank:
                        clean.append(i)
                    last = i
            cache = (key, hits, clean)
        row_hits.append(cache[1])
        for i in cache[1]:
            cols.setdefault(x0 + i + 1, []).append(yi)
        for i in cache[2]:
            starts.setdefault(x0 + i + 1, []).append(yi)
    vertical = []
    for x, ys in cols.items():
        for a, b in _runs(ys):
            if b - a + 1 >= min_run:
                vertical.append((x, y0 + a * sy, y0 + b * sy + sy))
    sx = sy
    xs = list(range(x0, x1, sx))
    lines = {}
    for y in range(max(y0, 1), y1):
        above, here = rows[y - 1], rows[y]
        if above[0][x0:x1] == here[0][x0:x1] and above[1][x0:x1] == here[1][x0:x1] and above[2][x0:x1] == here[2][x0:x1]:
            continue
        ar, ag, ab = (c[x0:x1:sx] for c in above)
        hr, hg, hb = (c[x0:x1:sx] for c in here)
        hits = [i for i, (a, b, c, d, e, f) in enumerate(zip(hr, ar, hg, ag, hb, ab))
                if max(abs(a - b), abs(c - d), abs(e - f)) >= threshold]
        if hits:
            lines[y] = hits
    horizontal = []
    for y, hits in lines.items():
        for a, b in _runs(hits):
            if b - a + 1 >= min_run:
                horizontal.append((y, xs[a], xs[b] + sx))
    in_edge = {}
    for x, a, b in vertical:
        for dx in (-1, 0, 1):
            in_edge.setdefault(x + dx, []).append((a, b))
    def blank_band(i, yi):
        # A line start has nothing painted to its left across the whole line band, not only in its own row: this
        # keeps an ascender or a capital standing above lower letters from reading as a line start.
        for row in row_hits[max(0, yi - band):yi + band + 1]:
            at = bisect.bisect_left(row, i - blank)
            if at < len(row) and row[at] < i:
                return False
        return True

    text_starts = {}
    for x, ys in starts.items():
        spans = in_edge.get(x, [])
        kept = [yi for yi in ys if not any(a <= y0 + yi * sy < b for a, b in spans) and blank_band(x - x0 - 1, yi)]
        if kept:
            text_starts[x] = kept
    return vertical, horizontal, text_starts, sy


def _group(segments, reach):
    """Group edge segments (position, start, end) whose positions lie within reach and whose spans overlap."""
    groups, active = [], []
    for pos, a, b in sorted(segments):
        # Segments come in position order, so a group whose last position is out of reach never grows again:
        # only the groups still in reach are searched, which keeps the work near linear on a busy capture.
        active = [g for g in active if pos - g["last"] <= reach]
        for g in active:
            if a < g["end"] and b > g["start"]:
                g["positions"].append(pos)
                g["last"] = pos
                g["start"], g["end"] = min(g["start"], a), max(g["end"], b)
                break
        else:
            g = {"positions": [pos], "last": pos, "start": a, "end": b}
            groups.append(g)
            active.append(g)
    return groups


def text_edges(starts, k, sy, y_origin):
    """Columns where ink starts in at least two separate lines: text-block left edges."""
    stroke_gap = max(1, int(math.ceil(4 * k / sy)))
    block_gap = max(2, int(math.ceil(64 * k / sy)))
    reach = max(1, int(math.ceil(k)))
    found = []
    columns = sorted(starts)
    clusters, current = [], []
    for x in columns:
        if current and x - current[-1] > reach:
            clusters.append(current)
            current = []
        current.append(x)
    if current:
        clusters.append(current)
    for cluster in clusters:
        rows = sorted({yi for x in cluster for yi in starts[x]})
        marks = _runs(rows, stroke_gap)
        blocks, block = [], []
        for mark in marks:
            if block and mark[0] - block[-1][1] > block_gap:
                blocks.append(block)
                block = []
            block.append(mark)
        if block:
            blocks.append(block)
        for block in blocks:
            if len(block) < 2:
                continue
            lo, hi = block[0][0], block[-1][1]
            counts = {x: sum(1 for yi in starts[x] if lo <= yi <= hi) for x in cluster}
            best = max(counts, key=lambda x: (counts[x], -x))
            found.append((best, y_origin + lo * sy, y_origin + hi * sy + sy, len(block)))
    return found


def _grade(value, step, tolerance):
    nearest = round(value / step) * step
    off = value - nearest
    if abs(off) <= tolerance:
        return nearest, off, None
    return nearest, off, "low" if abs(off) <= 1 else "medium"


def _grade_text(value, targets, tolerance):
    nearest = min(targets, key=lambda m: abs(value - m))
    off = value - nearest
    if -tolerance <= off <= 2 + tolerance:
        return nearest, off, None
    return nearest, off, "low" if abs(off) <= 1 else "medium"


def _code_edges(grid):
    """Code edges from grid.js: (axis, position, span start, span end, kind, element)."""
    out = []
    edges = grid.get("edges") or {}
    for b in (edges.get("boxes") or [])[:LIMIT]:
        try:
            left, top, right, bottom = (float(b[k]) for k in ("left", "top", "right", "bottom"))
        except (KeyError, TypeError, ValueError):
            continue
        element = {k: b.get(k) for k in ("tag", "id", "class")}
        out += [("x", left, top, bottom, "box", element), ("x", right, top, bottom, "box", element),
                ("y", top, left, right, "box", element), ("y", bottom, left, right, "box", element)]
    for t in (edges.get("text") or [])[:LIMIT]:
        try:
            out.append(("x", float(t["left"]), float(t["top"]), float(t["bottom"]), "text",
                        {k: t.get(k) for k in ("tag", "id", "class")}))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _overlap(a0, a1, b0, b1):
    shorter = max(1e-6, min(a1 - a0, b1 - b0))
    return max(0.0, min(a1, b1) - max(a0, b0)) / shorter


def _uniform(rows, axis, pos, a, b, step, threshold):
    """Whether the pixels just before (side 0) and at (side 1) an edge stay one colour along it."""
    out = []
    for side in (pos - 1, pos):
        values = []
        for t in range(a, b, step):
            x, y = (side, t) if axis == "x" else (t, side)
            if 0 <= y < len(rows) and 0 <= x < len(rows[y][0]):
                values.append((rows[y][0][x], rows[y][1][x], rows[y][2][x]))
        if not values:
            out.append(False)
            continue
        mid = [sorted(v[c] for v in values)[len(values) // 2] for c in range(3)]
        near = sum(1 for v in values if max(abs(v[c] - mid[c]) for c in range(3)) <= threshold // 2)
        out.append(near >= 0.9 * len(values))
    return out


def _ink_areas(grid):
    areas = []
    for t in ((grid or {}).get("edges") or {}).get("ink") or []:
        try:
            areas.append(tuple(float(t[k]) for k in ("left", "top", "right", "bottom")))
        except (KeyError, TypeError, ValueError):
            continue
    return areas[:LIMIT]


def analyse(rows, width, height, profile, box, scale, dpr, grid, threshold=24, min_length=16):
    k = dpr * scale
    left, top = box[0] * dpr, box[1] * dpr
    # One device pixel past the root on each side, so an edge on the root's own bounds is seen.
    region = (max(0, int(math.floor(left)) - 1), max(0, int(math.floor(top)) - 1),
              min(width, int(math.ceil(left + box[2] * dpr)) + 1), min(height, int(math.ceil(top + box[3] * dpr)) + 1))
    if region[2] - region[0] < 2 or region[3] - region[1] < 2:
        raise Refused("the grid root lies outside the capture")
    vertical, horizontal, starts, sy = find_edges(rows, region, k, threshold, min_length)
    tolerance = 0.5 / k + 0.01
    base = profile["base"]
    features, masked = [], 0
    ink = _ink_areas(grid)
    for axis, segments, origin, cross in (("x", vertical, left, top), ("y", horizontal, top, left)):
        for g in _group(segments, max(1, int(math.ceil(1.5 * k)))):
            positions = sorted(set(g["positions"]))
            kind = "line" if positions[-1] - positions[0] >= 0.75 * k else "edge"
            at = (positions[0] - origin) / k
            span = [(g["start"] - cross) / k, (g["end"] - cross) / k]
            # An edge inside a text area that grid.js reports is a glyph's edge (a stem, a run of letter bottoms).
            if any((l - 1 <= at <= r + 1 and t - 1 <= span[0] and span[1] <= b + 1) if axis == "x" else
                   (t - 1 <= at <= b + 1 and l - 1 <= span[0] and span[1] <= r + 1) for l, t, r, b in ink):
                masked += 1
                continue
            sides = _uniform(rows, axis, positions[0], g["start"], g["end"], max(1, int(k)), threshold)
            features.append({"axis": axis, "kind": kind, "at": at, "span": span,
                             "positions": [(p - origin) / k for p in positions], "uncertain": not all(sides)})
    for x, a, b, lines in text_edges(starts, k, sy, region[1]):
        at = (x - left) / k
        features.append({"axis": "x", "kind": "text", "at": at, "span": [(a - top) / k, (b - top) / k],
                         "positions": [at], "lines": lines})
    code = _code_edges(grid) if grid else []
    # On the web, grid.js grades spacing and first-child offsets, not every box edge: the pixels only confirm
    # what it still raises, so an edge whose element grid.js did not flag is not a finding (owner review, PR 545).
    web = bool(grid) and (grid.get("profile") or {}).get("surface") == "web"
    flagged = {tuple(sorted((r.get("element") or {}).items())) for r in (grid or {}).get("results", [])
               if isinstance(r, dict) and isinstance(r.get("element"), dict)}
    used = set()
    findings, items = [], []
    counts = {"vertical": 0, "horizontal": 0, "lines": 0, "text": 0, "onGrid": 0}
    cross = {"ran": grid is not None, "agree": 0, "disagree": 0, "pixelsOnly": 0, "codeOnly": 0}
    for f in features:
        counts["text" if f["kind"] == "text" else "vertical" if f["axis"] == "x" else "horizontal"] += 1
        counts["lines"] += f["kind"] == "line"
        match = None
        if grid is not None:
            best_d = None
            for i, (axis, c, s0, s1, ckind, el) in enumerate(code):
                if axis != f["axis"] or (ckind == "text") != (f["kind"] == "text"):
                    continue
                d = min((p - c for p in f["positions"]), key=abs)
                if (ckind == "text" and not -1 <= d <= 3) or (ckind != "text" and abs(d) > 4):
                    continue
                if _overlap(f["span"][0], f["span"][1], s0, s1) < 0.5:
                    continue
                if ckind != "text" and abs(d) <= 1:
                    used.add(i)
                if match is None or abs(d) < best_d:
                    match, best_d = i, abs(d)
            if match is not None and f["kind"] != "text":
                # A line (a border, a rule) has two painted edges: grade the one the code edge names.
                f["at"] = min(f["positions"], key=lambda p: abs(p - code[match][1]))
        if f["kind"] == "text":
            targets = profile["majors"] or None
            if targets:
                nearest, off, severity = _grade_text(f["at"], targets, tolerance)
            else:
                nearest, off, severity = _grade(f["at"], base, tolerance)
                if severity and 0 < off <= 2 + tolerance:
                    severity = None
            rule = "pixel-text-edge"
        else:
            nearest, off, severity = _grade(f["at"], base, tolerance)
            rule = "pixel-edge"
        status, element = None, None
        if grid is not None:
            if match is None:
                status = "pixels-only"
            else:
                used.add(match)
                _, c, _, _, ckind, element = code[match]
                if ckind == "text" and profile["majors"]:
                    code_off = min(abs(c - m) for m in profile["majors"]) > 0.5
                else:
                    code_off = abs(c - round(c / base) * base) > 0.5
                status = "agree" if code_off == (severity == "medium") else "disagree"
            cross[{"agree": "agree", "disagree": "disagree", "pixels-only": "pixelsOnly"}[status]] += 1
        if severity is None:
            counts["onGrid"] += 1
        record = {"axis": f["axis"], "kind": f["kind"], "at": round(f["at"], 2), "nearest": round(nearest, 2),
                  "off": round(off, 2), "span": [round(v, 1) for v in f["span"]]}
        if "lines" in f:
            record["lines"] = f["lines"]
        if status:
            record["code"] = status
            if element:
                record["element"] = element
        if f.get("uncertain") or (f["kind"] == "text" and status in (None, "pixels-only")):
            record["uncertain"] = True
        if severity and web and not (status == "agree" and element and tuple(sorted(element.items())) in flagged):
            record["uncertain"] = True
            cross["notConfirmed"] = cross.get("notConfirmed", 0) + 1
        elif severity:
            findings.append({"rule": rule, "severity": severity, **record})
        if status in ("disagree", "pixels-only"):
            items.append({"status": status, "pixelSeverity": severity or "on-grid", **record})
    code_only = []
    if grid is not None:
        seen_x = ((region[0] - left) / k, (region[2] - left) / k)
        seen_y = ((region[1] - top) / k, (region[3] - top) / k)
        for i, (axis, c, s0, s1, ckind, el) in enumerate(code):
            if i in used or ckind == "text":
                continue
            along, across = (seen_x, seen_y) if axis == "x" else (seen_y, seen_x)
            if along[0] <= c <= along[1] and s0 < across[1] and s1 > across[0]:
                cross["codeOnly"] += 1
                if len(code_only) < 20:
                    code_only.append({"axis": axis, "at": round(c, 2), "element": el})
    findings.sort(key=lambda r: (r["severity"] != "medium", r["axis"], r["at"]))
    capped = len(findings) > LIMIT or len(items) > LIMIT
    cross["items"] = items[:LIMIT]
    cross["codeOnlySample"] = code_only
    return {"ok": True, "analyser": "grid_pixels", "image": {"width": width, "height": height, "dpr": round(dpr, 4)},
            "profile": profile, "root": {"left": box[0], "top": box[1], "width": box[2], "height": box[3],
                                         "scale": scale}, "threshold": threshold, "minLength": min_length,
            "counts": {**counts, "maskedAsText": masked}, "findings": findings[:LIMIT], "crossCheck": cross, "capped": capped}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure painted edges in a PNG capture against the grid.")
    parser.add_argument("--png", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--grid", help="the saved grid.js output for the same viewport")
    source.add_argument("--profile", help="a grid profile JSON for a native export")
    parser.add_argument("--dpr", type=float, help="device pixels per CSS px, when the input does not give it")
    parser.add_argument("--threshold", type=int, default=24, help="largest channel difference that counts (1-255)")
    parser.add_argument("--min-length", type=float, default=16, help="shortest edge, in root px")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.threshold <= 255 or not 2 <= args.min_length <= 4096:
            raise Refused("threshold must be 1 to 255 and min-length 2 to 4096")
        width, height, rows = decode_png(read_bounded(args.png, MAX_FILE))
        profile, box, scale, dpr, grid = resolve(args, width)
        result = analyse(rows, width, height, profile, box, scale, dpr, grid, args.threshold, args.min_length)
    except Refused as error:
        print(json.dumps({"ok": False, "analyser": "grid_pixels", "reason": str(error)}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
