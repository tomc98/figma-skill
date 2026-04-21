"""Design-system audits over the cached raw file: color palette,
typography usage, component instance counts.
"""

from collections import Counter


def walk_nodes(root):
    """DFS generator yielding every visible node in a raw document tree."""
    stack = [root]
    while stack:
        n = stack.pop()
        if n.get("visible", True) is False:
            continue
        yield n
        for c in reversed(n.get("children", []) or []):
            stack.append(c)


def _hex(color, opacity=1):
    r = round(color.get("r", 0) * 255)
    g = round(color.get("g", 0) * 255)
    b = round(color.get("b", 0) * 255)
    a = round(opacity * color.get("a", 1) * 100) / 100
    hx = "#" + "".join(f"{v:02X}" for v in (r, g, b))
    return hx, a


def extract_colors(raw):
    """Return list of {hex, usage, alpha, firstExample} for every unique solid fill/stroke."""
    usage = Counter()
    examples = {}
    alpha_by_hex = {}
    doc = raw.get("document")
    if not doc:
        return []
    for node in walk_nodes(doc):
        for paint_src in (node.get("fills") or []) + (node.get("strokes") or []):
            if not isinstance(paint_src, dict):
                continue
            if paint_src.get("type") != "SOLID":
                continue
            if paint_src.get("visible", True) is False:
                continue
            color = paint_src.get("color") or {}
            op = paint_src.get("opacity", 1)
            hx, a = _hex(color, op)
            key = f"{hx}@{a}"
            usage[key] += 1
            alpha_by_hex[key] = (hx, a)
            if key not in examples:
                examples[key] = {"nodeId": node.get("id"), "nodeName": node.get("name", "")}
    rows = []
    for key, count in usage.most_common():
        hx, a = alpha_by_hex[key]
        rows.append({"hex": hx, "alpha": a, "usage": count, "example": examples[key]})
    return rows


def extract_typography(raw):
    """Return list of {family, weight, size, lineHeight, usage, firstExample} per unique text style."""
    usage = Counter()
    examples = {}
    doc = raw.get("document")
    if not doc:
        return []
    for node in walk_nodes(doc):
        if node.get("type") != "TEXT":
            continue
        style = node.get("style") or {}
        family = style.get("fontFamily")
        if not family:
            continue
        weight = style.get("fontWeight")
        size = style.get("fontSize")
        lh_px = style.get("lineHeightPx")
        lh = round(lh_px / size, 2) if lh_px and size else None
        letter = style.get("letterSpacing")
        key = (family, weight, size, lh, letter)
        usage[key] += 1
        if key not in examples:
            examples[key] = {
                "nodeId": node.get("id"),
                "nodeName": node.get("name", ""),
                "sample": (node.get("characters") or "")[:40],
            }
    rows = []
    for key, count in usage.most_common():
        family, weight, size, lh, letter = key
        rows.append({
            "fontFamily": family, "fontWeight": weight, "fontSize": size,
            "lineHeight": lh, "letterSpacing": letter,
            "usage": count, "example": examples[key],
        })
    return rows


def count_instance_usage(raw, components):
    """Count how many INSTANCE nodes reference each componentId."""
    counts = Counter()
    doc = raw.get("document")
    if not doc:
        return []
    for node in walk_nodes(doc):
        if node.get("type") == "INSTANCE":
            cid = node.get("componentId")
            if cid:
                counts[cid] += 1
    rows = []
    for cid, n in counts.most_common():
        meta = components.get(cid) or {}
        rows.append({
            "componentId": cid,
            "name": meta.get("name", "?"),
            "key": meta.get("key", ""),
            "componentSetId": meta.get("componentSetId"),
            "usage": n,
        })
    return rows


def collect_image_fills_in_subtree(node):
    """Yield unique imageRefs used by IMAGE fills inside a subtree."""
    seen = set()
    for n in walk_nodes(node):
        for paint in (n.get("fills") or []):
            if isinstance(paint, dict) and paint.get("type") == "IMAGE":
                ref = paint.get("imageRef")
                if ref and ref not in seen:
                    seen.add(ref)
                    yield ref, n
