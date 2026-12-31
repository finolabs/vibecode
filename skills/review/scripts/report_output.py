"""Keep a human report within its UTF-8 byte budget without dropping required items."""

LIMIT = 4096


def bounded_lines(items, *, full=False, reserved=0):
    """Return the report lines. Each (text, required) item may span several lines."""
    items = list(items)
    if full:
        return [line for line, _ in items]
    sizes = [len(line.encode("utf-8")) + 1 for line, _ in items]
    budget = LIMIT - reserved
    if sum(sizes) <= budget:
        return [line for line, _ in items]

    def notice(count):
        return f"{count} items omitted; use --full."

    omitted = sum(not required for _, required in items)
    room = budget - sum(size for size, (_, required) in zip(sizes, items) if required)
    room -= len(notice(omitted)) + 1
    lines = []
    for (line, required), size in zip(items, sizes):
        if required or size <= room:
            lines.append(line)
            if not required:
                room -= size
                omitted -= 1
    if omitted:
        lines.append(notice(omitted))
    return lines
