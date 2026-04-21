"""Contact-sheet rendering: compose many node screenshots into one labeled PNG.

Uses the Figma /images batch endpoint to fetch all renders in a single API
call, then Pillow to tile them into a grid with labels.
"""

import os
import sys

# macOS default fonts; fall back to PIL default bitmap if none work
FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _load_font(size):
    from PIL import ImageFont
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_sheet(api, file_key, cache, node_id, *, cols=3, cell_width=420,
                max_items=24, title=None, scale=1, filter_types=None):
    """Render direct children of `node_id` and tile them into a grid PNG.

    Returns (sheet_path, rendered_items). If more than `max_items` children
    exist, only the first `max_items` (by document order) are included.
    """
    from PIL import Image, ImageDraw

    raw = cache.load_raw(file_key)
    parent = cache.find_node_in_raw(raw, node_id)
    if not parent:
        raise LookupError(f"Node {node_id} not found in cached file")

    children = parent.get("children", []) or []
    if filter_types:
        children = [c for c in children if c.get("type") in filter_types]

    # Skip children without a bounding box (can't be rendered as a frame)
    children = [c for c in children if c.get("absoluteBoundingBox")]
    total = len(children)
    truncated = total > max_items
    children = children[:max_items]

    if not children:
        raise LookupError(f"No renderable children under {node_id}")

    # Batch fetch render URLs
    ids = [c["id"] for c in children]
    print(f"[sheet] rendering {len(ids)} frames via /images (1 API call)...", file=sys.stderr, flush=True)
    urls = api.get_node_render_urls(file_key, ids, fmt="png", scale=scale)

    # Download (reusing screenshot cache — mark at this scale)
    thumbs = []
    for c in children:
        cid = c["id"]
        url = urls.get(cid)
        if not url:
            print(f"[sheet] warn: no URL for {cid}", file=sys.stderr)
            continue
        dest = cache.screenshot_path(file_key, cid, f"sheet{scale}")
        if not os.path.exists(dest):
            api.download_file(url, dest)
        thumbs.append((c, dest))

    if not thumbs:
        raise LookupError("All renders failed")

    # Layout: scale each thumb to cell_width preserving aspect ratio
    pad = 16
    label_h = 42
    rows = (len(thumbs) + cols - 1) // cols

    # Per-cell dims: use max height across thumbs at target width so rows align
    scaled = []
    max_cell_h = 0
    for (node, path) in thumbs:
        img = Image.open(path)
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        w, h = img.size
        if w == 0:
            continue
        new_w = cell_width
        new_h = max(1, int(h * (cell_width / w)))
        img = img.resize((new_w, new_h), Image.LANCZOS)
        scaled.append((node, img))
        max_cell_h = max(max_cell_h, new_h)

    # Optional title band at top
    title_h = 44 if title else 0

    canvas_w = cols * (cell_width + pad) + pad
    canvas_h = title_h + rows * (max_cell_h + label_h + pad) + pad
    canvas = Image.new("RGB", (canvas_w, canvas_h), (245, 246, 248))
    draw = ImageDraw.Draw(canvas)

    if title:
        title_font = _load_font(22)
        draw.rectangle([0, 0, canvas_w, title_h], fill=(24, 26, 31))
        draw.text((pad, 10), title, font=title_font, fill=(255, 255, 255))

    label_font = _load_font(14)
    id_font = _load_font(11)

    for i, (node, img) in enumerate(scaled):
        r, col = divmod(i, cols)
        x = pad + col * (cell_width + pad)
        y = title_h + pad + r * (max_cell_h + label_h + pad)
        # Cell background
        cell_rect = [x - 2, y - 2, x + cell_width + 2, y + max_cell_h + label_h + 2]
        draw.rectangle(cell_rect, fill=(255, 255, 255), outline=(220, 223, 229), width=1)
        # Image
        canvas.paste(img, (x, y), img)
        # Label
        name = (node.get("name") or "").replace("\n", " ")
        if len(name) > 52:
            name = name[:49] + "..."
        type_ = node.get("type", "")
        nid = node.get("id", "")
        draw.text((x + 6, y + max_cell_h + 4), name, font=label_font, fill=(24, 26, 31))
        draw.text((x + 6, y + max_cell_h + 22), f"{nid}  [{type_}]", font=id_font, fill=(110, 115, 125))

    sheet_dir = os.path.join(cache.cache_dir(file_key), "sheets")
    os.makedirs(sheet_dir, exist_ok=True)
    safe = node_id.replace(":", "_")
    suffix = f"_{filter_types_short(filter_types)}" if filter_types else ""
    out = os.path.join(sheet_dir, f"{safe}{suffix}_c{cols}_s{scale}.png")
    canvas.save(out, "PNG", optimize=True)

    return out, {
        "rendered": len(scaled),
        "available": total,
        "truncated": truncated,
        "nodeIds": [n.get("id") for (n, _) in scaled],
        "path": out,
    }


def filter_types_short(types):
    if not types:
        return ""
    return "".join(t[0].lower() for t in sorted(types))[:6]
