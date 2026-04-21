#!/usr/bin/env python3
"""Figma CLI — cache-first design data and image access via Figma REST API.

Workflow:
  1. fetch       — one API call, caches full file + indexes locally
  2. status      — summary of cached file (no API)
  3. frames      — top-level frames per page (no API)
  4. outline     — tree of navigable nodes (no API)
  5. search      — grep node names and text content (no API)
  6. screenshot  — render a node as PNG (API, cached)
  7. node        — simplified YAML for one node (no API, uses cached raw)
  8. variables   — design tokens (no API, uses cached raw)

Back-compat:
  get-data       — alias that fetches (if needed) + emits node YAML
  download-images — batch image asset download (API)
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _resolve_keys(raw_arg, node_arg=None):
    """Accept raw URL or file key. Optionally override node_id."""
    from figma_utils import parse_figma_url
    file_key, url_node = parse_figma_url(raw_arg)
    node_id = node_arg.replace("-", ":") if node_arg else url_node
    return file_key, node_id


# ─── Commands ──────────────────────────────────────────────────────

def cmd_fetch(args):
    from figma_api import FigmaAPI
    import figma_cache as fc

    file_key, _ = _resolve_keys(args.file_key)
    api = FigmaAPI()
    result = fc.fetch_all(api, file_key, force=args.force)
    if result.get("skipped"):
        print(f"Already cached at {fc.cache_dir(file_key)} (fetched {result.get('cachedAt')}). Pass --force to refetch.")
    _print_status(file_key)


def cmd_status(args):
    import figma_cache as fc
    file_key, _ = _resolve_keys(args.file_key)
    if not fc.is_cached(file_key):
        print(f"Not cached. Run: figma fetch {file_key}")
        sys.exit(1)
    _print_status(file_key)


def _print_status(file_key):
    import figma_cache as fc
    meta = fc.load_meta(file_key)
    stats = fc.load_stats(file_key)
    print(f"File: {meta.get('name','?')}  (key: {file_key})")
    print(f"Fetched: {meta.get('fetchedAt','?')}  Duration: {meta.get('fetchDurationSec','?')}s")
    print(f"Last modified in Figma: {meta.get('lastModified','?')}")
    print(f"Cache: {fc.cache_dir(file_key)}")
    print(f"Raw size: {fc._human_size(meta.get('rawSizeBytes', 0))}")
    if stats:
        print(f"Pages: {stats['pages']}  Total nodes: {stats['totalNodes']:,}  Navigable: {stats['navigableNodes']:,}")
        print(f"Components: {stats['components']}  ComponentSets: {stats['componentSets']}  Text nodes: {stats['textNodes']:,}")
        print(f"Top node types: " + ", ".join(f"{k}={v:,}" for k, v in list(stats['nodeTypes'].items())[:6]))


def cmd_pages(args):
    """List all canvases (pages) with their IDs and frame counts. Optionally
    build a contact sheet showing one representative frame per page."""
    import yaml
    import figma_cache as fc
    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    raw = fc.load_raw(file_key)
    doc = raw.get("document", {})
    canvases = [c for c in doc.get("children", []) or [] if c.get("type") == "CANVAS"]

    rows = []
    for page in canvases:
        frames = [ch for ch in page.get("children", []) or []
                  if ch.get("type") in ("FRAME", "SECTION", "COMPONENT", "COMPONENT_SET")
                  and ch.get("absoluteBoundingBox")]
        rows.append({
            "id": page["id"],
            "name": page.get("name", ""),
            "frames": len(frames),
            "firstFrameId": frames[0]["id"] if frames else None,
            "firstFrameName": frames[0].get("name") if frames else None,
        })

    if args.empty is False:
        rows = [r for r in rows if r["frames"] > 0]

    if args.json:
        print(json.dumps(rows, indent=2))
        return

    if args.sheet:
        _pages_overview_sheet(file_key, rows, args)
        return

    total = sum(r["frames"] for r in rows)
    print(f"# {len(rows)} pages ({total} top-level frames)")
    for r in rows:
        print(f"  {r['id']:10s}  ×{r['frames']:<3d}  {r['name']}")


def _pages_overview_sheet(file_key, rows, args):
    """Render one thumbnail per page (using firstFrameId) as a contact sheet."""
    import figma_cache as fc
    from figma_api import FigmaAPI
    from figma_sheet import _load_font
    from PIL import Image, ImageDraw

    pickable = [r for r in rows if r["firstFrameId"]]
    if not pickable:
        print("No pages have renderable frames", file=sys.stderr)
        sys.exit(1)

    api = FigmaAPI()
    ids = [r["firstFrameId"] for r in pickable]
    print(f"[pages] rendering 1 preview per page ({len(ids)} frames, 1 API call)...", file=sys.stderr, flush=True)
    urls = api.get_node_render_urls(file_key, ids, fmt="png", scale=1)

    pad = 16
    cell_w = args.cell_width
    label_h = 60
    cols = args.cols

    tiles = []
    max_cell_h = 0
    for r in pickable:
        url = urls.get(r["firstFrameId"])
        if not url:
            continue
        cache_p = fc.screenshot_path(file_key, r["firstFrameId"], "pages1")
        if not os.path.exists(cache_p):
            api.download_file(url, cache_p)
        img = Image.open(cache_p)
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        w, h = img.size
        if w == 0:
            continue
        new_w = cell_w
        new_h = max(1, int(h * (cell_w / w)))
        img = img.resize((new_w, new_h), Image.LANCZOS)
        tiles.append((r, img))
        max_cell_h = max(max_cell_h, min(new_h, 420))

    rows_n = (len(tiles) + cols - 1) // cols
    title_h = 56
    canvas_w = cols * (cell_w + pad) + pad
    canvas_h = title_h + rows_n * (max_cell_h + label_h + pad) + pad
    canvas = Image.new("RGB", (canvas_w, canvas_h), (245, 246, 248))
    draw = ImageDraw.Draw(canvas)

    draw.rectangle([0, 0, canvas_w, title_h], fill=(16, 18, 24))
    title_font = _load_font(24)
    meta = fc.load_meta(file_key)
    draw.text((pad, 14),
              f"{(meta or {}).get('name', file_key)}  —  {len(tiles)} pages",
              font=title_font, fill=(255, 255, 255))

    label_font = _load_font(14)
    id_font = _load_font(11)
    for i, (r, img) in enumerate(tiles):
        row, col = divmod(i, cols)
        x = pad + col * (cell_w + pad)
        y = title_h + pad + row * (max_cell_h + label_h + pad)
        cell_h = min(img.size[1], max_cell_h)
        draw.rectangle([x - 2, y - 2, x + cell_w + 2, y + cell_h + label_h + 2],
                       fill=(255, 255, 255), outline=(220, 223, 229), width=1)
        # Crop vertically if too tall
        paste_img = img.crop((0, 0, img.size[0], cell_h)) if img.size[1] > cell_h else img
        canvas.paste(paste_img, (x, y), paste_img)
        name = (r["name"] or "").replace("\n", " ")
        draw.text((x + 6, y + cell_h + 4), name, font=label_font, fill=(24, 26, 31))
        draw.text((x + 6, y + cell_h + 22), f"{r['id']}  ×{r['frames']} frames", font=id_font, fill=(110, 115, 125))

    out_dir = os.path.join(fc.cache_dir(file_key), "sheets")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"pages_c{cols}.png")
    canvas.save(out, "PNG", optimize=True)
    print(out)


def cmd_frames(args):
    import yaml
    import figma_cache as fc
    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    with open(fc.index_path(file_key, "frames.yaml")) as f:
        data = yaml.safe_load(f)

    if args.json:
        print(json.dumps(data, indent=2))
        return

    for page in data.get("pages", []):
        print(f"\n# {page['name']}")
        for fr in page.get("frames", []):
            w, h = fr.get("width"), fr.get("height")
            size = f"{int(w)}x{int(h)}" if w and h else ""
            print(f"  {fr['id']:15s}  {fr['type']:12s}  {size:12s}  {fr['name']}")


def cmd_outline(args):
    import figma_cache as fc
    file_key, url_node = _resolve_keys(args.file_key, args.node_id)
    _ensure_cached(file_key)
    lines = fc.extract_outline(file_key, node_id=url_node, max_depth=args.max_depth)
    for ln in lines[: args.limit] if args.limit else lines:
        print(ln)
    if args.limit and len(lines) > args.limit:
        print(f"... ({len(lines) - args.limit} more lines — pass --limit 0 or a larger value)")


def cmd_search(args):
    import figma_cache as fc
    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    results = fc.search(file_key, args.query, include_text=not args.names_only)
    if args.type:
        wanted = {t.strip().upper() for t in args.type.split(",")}
        results = [r for r in results if r["type"] in wanted]
    if args.json:
        print(json.dumps(results, indent=2))
        return
    for r in results[: args.limit] if args.limit else results:
        src = "name" if r["source"] == "name" else "text"
        print(f"{r['id']:15s}  [{r['type']:10s}]  ({src})  {r['value']}")
    if args.limit and len(results) > args.limit:
        print(f"... ({len(results) - args.limit} more matches)")


def cmd_variables(args):
    import yaml
    import figma_cache as fc
    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    p = fc.raw_path(file_key, "variables.json")
    if not os.path.exists(p):
        print("No variables cached (may require paid Figma plan). Skipping.", file=sys.stderr)
        sys.exit(1)
    with open(p) as f:
        raw = json.load(f)
    simplified = _simplify_variables(raw)
    if args.json:
        print(json.dumps(simplified, indent=2))
    else:
        print(yaml.safe_dump(simplified, default_flow_style=False, sort_keys=False))


def _simplify_variables(raw):
    meta = raw.get("meta", {})
    variables = meta.get("variables", {})
    collections = meta.get("variableCollections", {})
    out = {"collections": {}, "variables": {}}
    for cid, coll in collections.items():
        out["collections"][cid] = {
            "name": coll.get("name"),
            "modes": [m.get("name") for m in coll.get("modes", [])],
        }
    for vid, v in variables.items():
        out["variables"][vid] = {
            "name": v.get("name"),
            "type": v.get("resolvedType"),
            "collection": v.get("variableCollectionId"),
            "valuesByMode": v.get("valuesByMode"),
        }
    return out


def cmd_node(args):
    import yaml
    import figma_cache as fc
    from figma_extract import simplify_raw_figma_response

    file_key, node_id = _resolve_keys(args.file_key, args.node_id)
    if not node_id:
        print("Error: --node-id required (or include it in the URL)", file=sys.stderr)
        sys.exit(1)
    _ensure_cached(file_key)

    raw = fc.load_raw(file_key)
    node = fc.find_node_in_raw(raw, node_id)
    if not node:
        print(f"Error: node {node_id} not found in cached file. Try: figma search {file_key} ...", file=sys.stderr)
        sys.exit(1)

    # Build a synthetic "nodes" response shape so the existing simplifier works
    synthetic = {
        "name": raw.get("name", ""),
        "nodes": {
            node_id: {
                "document": node,
                "components": raw.get("components", {}),
                "componentSets": raw.get("componentSets", {}),
                "styles": raw.get("styles", {}),
            }
        },
    }
    design = simplify_raw_figma_response(synthetic, max_depth=args.depth)
    nodes = design.pop("nodes", [])
    global_vars = design.pop("globalVars", {})

    # Strip heavy metadata unless explicitly requested
    if not args.with_components:
        design.pop("components", None)
        design.pop("componentSets", None)

    # Ancestry breadcrumb for orientation
    path = fc.ancestors_of(raw, node_id)

    output = {
        "metadata": design,
        "path": [f"{p['type']}:{p['id']} {p['name']}" for p in path],
        "nodes": nodes,
        "globalVars": global_vars,
    }

    text = yaml.safe_dump(output, default_flow_style=False, sort_keys=False) if not args.json \
        else json.dumps(output, indent=2)

    size = len(text.encode("utf-8"))
    if size > args.max_bytes and not args.force:
        _size_warning(size, args.max_bytes, nodes)
        sys.exit(2)

    if args.save:
        os.makedirs(os.path.dirname(args.save) or ".", exist_ok=True)
        with open(args.save, "w") as f:
            f.write(text)
        print(f"Wrote {fc._human_size(size)} → {args.save}")
    else:
        sys.stdout.write(text)


def _size_warning(size, limit, nodes):
    import figma_cache as fc
    n_total = _count_nodes(nodes)
    print(f"\nERROR: output would be {fc._human_size(size)} (limit {fc._human_size(limit)}, {n_total} nodes).", file=sys.stderr)
    print("The selected node is too large to dump directly. Options:", file=sys.stderr)
    print("  1. Narrow the scope: pick a deeper node (try `figma frames` or `figma outline`)", file=sys.stderr)
    print("  2. Reduce depth: add --depth 3 (or smaller)", file=sys.stderr)
    print("  3. Save to a file instead: add --save /tmp/node.yaml", file=sys.stderr)
    print("  4. Force output anyway: add --force", file=sys.stderr)
    # Hint at the top-level children
    if nodes and nodes[0].get("children"):
        print("\nTop-level children of this node (try one of these):", file=sys.stderr)
        for c in nodes[0]["children"][:15]:
            print(f"  {c.get('id'):15s}  [{c.get('type'):10s}]  {c.get('name','')}", file=sys.stderr)


def _count_nodes(nodes):
    n = 0
    stack = list(nodes or [])
    while stack:
        cur = stack.pop()
        n += 1
        stack.extend(cur.get("children", []) or [])
    return n


def cmd_screenshot(args):
    import figma_cache as fc
    from figma_api import FigmaAPI

    file_key, node_id = _resolve_keys(args.file_key, args.node_id)
    if not node_id:
        print("Error: --node-id required (or include it in the URL)", file=sys.stderr)
        sys.exit(1)

    fmt = args.format.lower()
    dest = fc.screenshot_path(file_key, node_id, args.scale, fmt)
    if os.path.exists(dest) and not args.force:
        print(dest)
        return

    api = FigmaAPI()
    urls = api.get_node_render_urls(file_key, [node_id], fmt=fmt, scale=args.scale)
    url = urls.get(node_id)
    if not url:
        print(f"Error: Figma returned no render URL for {node_id}", file=sys.stderr)
        sys.exit(1)
    api.download_file(url, dest)
    print(dest)


def cmd_sheet(args):
    import figma_cache as fc
    from figma_api import FigmaAPI
    from figma_sheet import build_sheet

    file_key, url_node = _resolve_keys(args.file_key, args.node_id)
    node_id = args.node_id.replace("-", ":") if args.node_id else url_node
    if not node_id:
        print("Error: --node-id required (or include it in the URL)", file=sys.stderr)
        sys.exit(1)
    _ensure_cached(file_key)

    filter_types = set(args.types.split(",")) if args.types else None
    raw = fc.load_raw(file_key)
    parent = fc.find_node_in_raw(raw, node_id)
    title = args.title or (f"{(parent or {}).get('name', node_id)}  ({node_id})" if parent else node_id)

    api = FigmaAPI()
    out, meta = build_sheet(
        api, file_key, fc, node_id,
        cols=args.cols, cell_width=args.cell_width,
        max_items=args.max, title=title, scale=args.scale,
        filter_types=filter_types,
    )
    print(out)
    if meta["truncated"]:
        print(f"[sheet] NOTE: rendered first {meta['rendered']}/{meta['available']} — pass --max {meta['available']} to include all",
              file=sys.stderr)


def cmd_reveal(args):
    import figma_cache as fc
    from figma_api import FigmaAPI

    file_key, url_node = _resolve_keys(args.file_key, args.node_id)
    node_id = args.node_id.replace("-", ":") if args.node_id else url_node
    if not node_id:
        print("Error: --node-id required (or include it in the URL)", file=sys.stderr)
        sys.exit(1)
    _ensure_cached(file_key)

    raw = fc.load_raw(file_key)
    node = fc.find_node_in_raw(raw, node_id)
    if not node:
        print(f"Error: node {node_id} not found.", file=sys.stderr)
        sys.exit(1)

    # 1. Path
    path = fc.ancestors_of(raw, node_id)
    print(f"# {node.get('name','')}  [{node.get('type','')}]  {node_id}")
    print("Path: " + " > ".join(f"{p['name']}" for p in path))

    box = node.get("absoluteBoundingBox") or {}
    if box:
        print(f"Size: {int(box.get('width', 0))} × {int(box.get('height', 0))}")

    # 2. Screenshot (render if not cached)
    shot = fc.screenshot_path(file_key, node_id, args.scale)
    if not os.path.exists(shot):
        api = FigmaAPI()
        urls = api.get_node_render_urls(file_key, [node_id], fmt="png", scale=args.scale)
        url = urls.get(node_id)
        if url:
            api.download_file(url, shot)
    if os.path.exists(shot):
        print(f"Screenshot: {shot}")

    # 3. Outline of subtree
    print("\n## Outline")
    lines = fc.extract_outline(file_key, node_id=node_id, max_depth=args.outline_depth)
    for ln in lines[: args.outline_limit]:
        print(ln)
    if len(lines) > args.outline_limit:
        print(f"... ({len(lines) - args.outline_limit} more — pass --outline-limit higher)")

    # 4. Text content inside subtree
    texts = _collect_text_from_subtree(node)
    if texts:
        print("\n## Text content")
        for t in texts[: args.text_limit]:
            print(f"  - {t}")
        if len(texts) > args.text_limit:
            print(f"  ... ({len(texts) - args.text_limit} more)")


def cmd_text(args):
    import figma_cache as fc
    file_key, url_node = _resolve_keys(args.file_key, args.node_id)
    node_id = args.node_id.replace("-", ":") if args.node_id else url_node
    _ensure_cached(file_key)

    if node_id:
        raw = fc.load_raw(file_key)
        node = fc.find_node_in_raw(raw, node_id)
        if not node:
            print(f"Error: node {node_id} not found.", file=sys.stderr)
            sys.exit(1)
        entries = _collect_text_from_subtree(node, with_ids=True)
    else:
        # All text in the file
        entries = []
        try:
            with open(fc.index_path(file_key, "text.txt")) as f:
                for ln in f:
                    if "\t" in ln:
                        nid, txt = ln.rstrip().split("\t", 1)
                        entries.append((nid, txt))
        except FileNotFoundError:
            pass

    if args.unique:
        seen = set()
        deduped = []
        for e in entries:
            txt = e[1] if isinstance(e, tuple) else e
            if txt not in seen:
                seen.add(txt)
                deduped.append(e)
        entries = deduped

    if args.json:
        print(json.dumps([{"id": e[0], "text": e[1]} if isinstance(e, tuple) else {"text": e} for e in entries], indent=2))
        return

    for e in entries:
        if isinstance(e, tuple):
            print(f"{e[0]}\t{e[1]}")
        else:
            print(e)


def _collect_text_from_subtree(node, with_ids=False):
    results = []
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.get("type") == "TEXT":
            chars = cur.get("characters", "")
            if chars:
                chars_one_line = chars.replace("\n", " ").strip()
                if with_ids:
                    results.append((cur.get("id"), chars_one_line))
                else:
                    results.append(chars_one_line)
        for c in reversed(cur.get("children", []) or []):
            stack.append(c)
    return results


def cmd_export(args):
    """Bundle a frame into a self-contained implementation directory."""
    import json as _json
    import yaml
    import figma_cache as fc
    from figma_api import FigmaAPI
    from figma_extract import simplify_raw_figma_response
    from figma_audit import collect_image_fills_in_subtree
    from figma_images import download_images

    file_key, url_node = _resolve_keys(args.file_key, args.node_id)
    node_id = args.node_id.replace("-", ":") if args.node_id else url_node
    if not node_id:
        print("Error: --node-id required", file=sys.stderr)
        sys.exit(1)
    _ensure_cached(file_key)

    raw = fc.load_raw(file_key)
    node = fc.find_node_in_raw(raw, node_id)
    if not node:
        print(f"Error: node {node_id} not found in cache", file=sys.stderr)
        sys.exit(1)

    out_dir = args.out or os.path.join(fc.cache_dir(file_key), "exports", node_id.replace(":", "_"))
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.join(out_dir, "assets"), exist_ok=True)

    api = FigmaAPI()

    # 1. Screenshot
    shot_src = fc.screenshot_path(file_key, node_id, args.scale)
    if not os.path.exists(shot_src):
        urls = api.get_node_render_urls(file_key, [node_id], fmt="png", scale=args.scale)
        if url := urls.get(node_id):
            api.download_file(url, shot_src)
    shot_dest = os.path.join(out_dir, "screenshot.png")
    if os.path.exists(shot_src) and not os.path.exists(shot_dest):
        import shutil
        shutil.copy2(shot_src, shot_dest)

    # 2. Simplified YAML
    synthetic = {
        "name": raw.get("name", ""),
        "nodes": {node_id: {
            "document": node,
            "components": raw.get("components", {}),
            "componentSets": raw.get("componentSets", {}),
            "styles": raw.get("styles", {}),
        }},
    }
    design = simplify_raw_figma_response(synthetic, max_depth=args.depth)
    nodes_y = design.pop("nodes", [])
    gv = design.pop("globalVars", {})
    design.pop("components", None)
    design.pop("componentSets", None)
    bundle = {"metadata": design, "nodes": nodes_y, "globalVars": gv}
    yaml_txt = yaml.safe_dump(bundle, default_flow_style=False, sort_keys=False)
    yaml_path = os.path.join(out_dir, "data.yaml")
    with open(yaml_path, "w") as f:
        f.write(yaml_txt)

    # 3. Text content
    texts = _collect_text_from_subtree(node, with_ids=True)
    text_path = os.path.join(out_dir, "text.txt")
    with open(text_path, "w") as f:
        for nid, t in texts:
            f.write(f"{nid}\t{t}\n")

    # 4. Image assets
    image_specs = []
    for ref, owner in collect_image_fills_in_subtree(node):
        safe_owner = (owner.get("name") or "asset").replace("/", "_").replace(" ", "_")[:40]
        image_specs.append({
            "nodeId": owner.get("id"),
            "imageRef": ref,
            "fileName": f"{safe_owner}-{ref[:8]}.png",
        })
    asset_results = []
    if image_specs:
        asset_results = download_images(api, file_key, image_specs, os.path.join(out_dir, "assets"), png_scale=args.scale)

    # 5. README
    path_entries = fc.ancestors_of(raw, node_id)
    box = node.get("absoluteBoundingBox") or {}
    readme = [
        f"# {node.get('name', '')}",
        "",
        f"- **Figma file**: {raw.get('name','')}",
        f"- **Node**: `{node_id}` ({node.get('type','')})",
        f"- **Path**: {' > '.join(p['name'] for p in path_entries)}",
    ]
    if box:
        readme.append(f"- **Size**: {int(box.get('width',0))} × {int(box.get('height',0))}")
    readme += [
        "",
        "## Files",
        "- `screenshot.png` — rendered preview",
        f"- `data.yaml` — simplified structured design data ({len(nodes_y)} top-level node, {_count_nodes(nodes_y)} total nodes, {len(gv.get('styles', {}))} styles)",
        f"- `text.txt` — {len(texts)} text strings",
    ]
    if asset_results:
        readme.append(f"- `assets/` — {len(asset_results)} image asset(s) referenced in fills")
    readme += [
        "",
        "## Text content",
    ]
    for _, t in texts[:40]:
        readme.append(f"- {t}")
    if len(texts) > 40:
        readme.append(f"- ... ({len(texts) - 40} more — see text.txt)")

    if asset_results:
        readme += ["", "## Assets"]
        for r in asset_results:
            dims = r.get("finalDimensions", {})
            readme.append(f"- `assets/{r['fileName']}` — {dims.get('width','?')}×{dims.get('height','?')}")

    readme_path = os.path.join(out_dir, "README.md")
    with open(readme_path, "w") as f:
        f.write("\n".join(readme) + "\n")

    print(out_dir)
    print(f"  screenshot.png, data.yaml ({_count_nodes(nodes_y)} nodes), text.txt ({len(texts)} strings), assets/ ({len(asset_results)} files)", file=sys.stderr)


def cmd_tokens(args):
    """Extract color palette + typography usage from the cached file."""
    import yaml
    import figma_cache as fc
    from figma_audit import extract_colors, extract_typography

    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    raw = fc.load_raw(file_key)

    colors = extract_colors(raw)
    typography = extract_typography(raw)

    if args.min_usage > 1:
        colors = [c for c in colors if c["usage"] >= args.min_usage]
        typography = [t for t in typography if t["usage"] >= args.min_usage]

    if args.limit:
        colors = colors[: args.limit]
        typography = typography[: args.limit]

    out = {
        "colors": colors,
        "typography": typography,
        "summary": {
            "uniqueColors": len(colors),
            "uniqueTextStyles": len(typography),
        },
    }

    if args.json:
        print(json.dumps(out, indent=2))
        return
    if args.format == "yaml":
        print(yaml.safe_dump(out, default_flow_style=False, sort_keys=False))
        return

    # Default: human-readable table
    print(f"## Colors ({len(colors)} unique)")
    for c in colors:
        alpha = f" α{c['alpha']}" if c["alpha"] < 1 else ""
        print(f"  {c['hex']}{alpha:8s}  ×{c['usage']:<5d}  e.g. {c['example']['nodeName']}")
    print(f"\n## Typography ({len(typography)} unique)")
    for t in typography:
        lh = f" / {t['lineHeight']}" if t["lineHeight"] else ""
        print(f"  {t['fontFamily']} {t['fontWeight']} {t['fontSize']}px{lh}  ×{t['usage']:<5d}  \"{t['example']['sample']}\"")


def cmd_usage(args):
    """Count component instance usage across the file."""
    import figma_cache as fc
    from figma_audit import count_instance_usage

    file_key, _ = _resolve_keys(args.file_key)
    _ensure_cached(file_key)
    raw = fc.load_raw(file_key)
    components = raw.get("components", {})

    rows = count_instance_usage(raw, components)

    if args.min_usage > 1:
        rows = [r for r in rows if r["usage"] >= args.min_usage]
    if args.name_contains:
        q = args.name_contains.lower()
        rows = [r for r in rows if q in r["name"].lower()]
    if args.limit:
        rows = rows[: args.limit]

    if args.json:
        print(json.dumps(rows, indent=2))
        return

    total = sum(r["usage"] for r in rows)
    print(f"# Component usage ({len(rows)} components, {total} total instances)")
    for r in rows:
        print(f"  ×{r['usage']:<5d}  {r['componentId']:18s}  {r['name']}")


def cmd_get_data(args):
    """Back-compat: fetch-if-needed, emit simplified YAML for node or full file."""
    import figma_cache as fc
    file_key, node_id = _resolve_keys(args.file_key, args.node_id)
    if not fc.is_cached(file_key):
        from figma_api import FigmaAPI
        fc.fetch_all(FigmaAPI(), file_key)

    if node_id:
        args.file_key = file_key
        args.node_id = node_id
        args.with_components = False
        args.save = None
        args.force = args.json or False  # preserve old dump-anything behavior only if asked
        args.max_bytes = 500 * 1024
        cmd_node(args)
    else:
        # Fall back to original behavior: dump entire doc simplified (size-gated)
        args.file_key = file_key
        args.node_id = fc.load_raw(file_key).get("document", {}).get("id")
        args.with_components = True
        args.save = None
        args.force = False
        args.max_bytes = 500 * 1024
        cmd_node(args)


def cmd_download_images(args):
    from figma_api import FigmaAPI
    from figma_images import download_images

    file_key, _ = _resolve_keys(args.file_key)
    api = FigmaAPI()
    nodes = json.loads(args.nodes)
    for n in nodes:
        if "nodeId" in n:
            n["nodeId"] = n["nodeId"].replace("-", ":")

    results = download_images(api, file_key, nodes, args.local_path, args.png_scale)
    for r in results:
        dims = r["finalDimensions"]
        crop = " (cropped)" if r.get("wasCropped") else ""
        css = f" | {r['cssVariables']}" if r.get("cssVariables") else ""
        print(f"- {r['fileName']}: {dims['width']}x{dims['height']}{crop}{css}")
    print(f"\nDownloaded {len(results)} images to {args.local_path}")


# ─── Helpers ───────────────────────────────────────────────────────

def _ensure_cached(file_key):
    import figma_cache as fc
    if not fc.is_cached(file_key):
        print(f"Error: {file_key} is not cached. Run: figma fetch {file_key}", file=sys.stderr)
        sys.exit(1)


# ─── Parser ────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Figma CLI — cache-first")
    sub = parser.add_subparsers(dest="command", required=True)

    def _file_arg(p):
        p.add_argument("file_key", help="Figma file key or full Figma URL (node-id is parsed from URL if present)")

    p = sub.add_parser("fetch", help="Download and cache the full file + indexes (single API call)")
    _file_arg(p)
    p.add_argument("--force", action="store_true", help="Refetch even if cached")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("status", help="Show cache status for a file")
    _file_arg(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("pages", help="List canvases (pages) with frame counts (no API)")
    _file_arg(p)
    p.add_argument("--empty", action="store_true", help="Include pages with no frames (default: hide)")
    p.add_argument("--sheet", action="store_true", help="Render a contact sheet: one preview per page")
    p.add_argument("--cols", type=int, default=4)
    p.add_argument("--cell-width", type=int, default=320)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_pages, empty=False)

    p = sub.add_parser("frames", help="List top-level frames per page (no API)")
    _file_arg(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_frames)

    p = sub.add_parser("outline", help="Tree of navigable nodes (no API)")
    _file_arg(p)
    p.add_argument("--node-id", help="Scope outline to a subtree")
    p.add_argument("--max-depth", type=int, help="Limit depth relative to node-id (or root)")
    p.add_argument("--limit", type=int, default=200, help="Max lines (default 200; 0 = unlimited)")
    p.set_defaults(func=cmd_outline)

    p = sub.add_parser("search", help="Grep node names and TEXT content (no API)")
    _file_arg(p)
    p.add_argument("query")
    p.add_argument("--names-only", action="store_true")
    p.add_argument("--type", help="Comma-separated node types to include (CANVAS,FRAME,COMPONENT,...)")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("variables", help="Emit cached design tokens (no API)")
    _file_arg(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_variables)

    p = sub.add_parser("node", help="Emit simplified YAML for a single node (no API)")
    _file_arg(p)
    p.add_argument("--node-id", help="Target node id (or include in URL)")
    p.add_argument("--depth", type=int, help="Max traversal depth")
    p.add_argument("--with-components", action="store_true", help="Include component dictionary in metadata")
    p.add_argument("--save", help="Write to this path instead of stdout")
    p.add_argument("--force", action="store_true", help="Emit even if over --max-bytes")
    p.add_argument("--max-bytes", type=int, default=500 * 1024, help="Size guard (default 500KB)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_node)

    p = sub.add_parser("screenshot", help="Render a node as PNG/SVG (cached)")
    _file_arg(p)
    p.add_argument("--node-id", help="Target node id (or include in URL)")
    p.add_argument("--scale", type=int, default=2)
    p.add_argument("--format", default="png", choices=["png", "svg"])
    p.add_argument("--force", action="store_true", help="Re-render even if cached")
    p.set_defaults(func=cmd_screenshot)

    p = sub.add_parser("sheet", help="Render direct children as a labeled contact-sheet PNG")
    _file_arg(p)
    p.add_argument("--node-id", help="Parent node whose children to render")
    p.add_argument("--cols", type=int, default=3)
    p.add_argument("--cell-width", type=int, default=420)
    p.add_argument("--max", type=int, default=24, help="Max frames (default 24)")
    p.add_argument("--scale", type=int, default=1, help="Render scale (1 = smaller/faster, 2 = retina)")
    p.add_argument("--types", help="Comma-separated type filter, e.g. FRAME,SECTION")
    p.add_argument("--title", help="Title band at top of sheet")
    p.set_defaults(func=cmd_sheet)

    p = sub.add_parser("reveal", help="Inspect a node: path + screenshot + outline + text")
    _file_arg(p)
    p.add_argument("--node-id", help="Target node id (or include in URL)")
    p.add_argument("--scale", type=int, default=2)
    p.add_argument("--outline-depth", type=int, default=2)
    p.add_argument("--outline-limit", type=int, default=40)
    p.add_argument("--text-limit", type=int, default=30)
    p.set_defaults(func=cmd_reveal)

    p = sub.add_parser("text", help="Extract text content from a subtree (or entire file)")
    _file_arg(p)
    p.add_argument("--node-id", help="Scope to subtree (omit for whole file)")
    p.add_argument("--unique", action="store_true", help="Deduplicate identical strings")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_text)

    p = sub.add_parser("export", help="Bundle a frame into a code-gen-ready directory")
    _file_arg(p)
    p.add_argument("--node-id", help="Target node id (or include in URL)")
    p.add_argument("--out", help="Output directory (default: cache/exports/<nodeId>/)")
    p.add_argument("--depth", type=int, help="Max traversal depth for data.yaml")
    p.add_argument("--scale", type=int, default=2)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("tokens", help="Extract color palette + typography usage")
    _file_arg(p)
    p.add_argument("--min-usage", type=int, default=1)
    p.add_argument("--limit", type=int, default=0, help="0 = unlimited")
    p.add_argument("--format", default="text", choices=["text", "yaml"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_tokens)

    p = sub.add_parser("usage", help="Count component instance usage")
    _file_arg(p)
    p.add_argument("--min-usage", type=int, default=1)
    p.add_argument("--name-contains", help="Filter by component name substring")
    p.add_argument("--limit", type=int, default=0, help="0 = unlimited")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_usage)

    # Back-compat
    p = sub.add_parser("get-data", help="[legacy] Auto-fetch + emit simplified YAML")
    _file_arg(p)
    p.add_argument("--node-id")
    p.add_argument("--depth", type=int)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_get_data)

    p = sub.add_parser("download-images", help="Batch download image assets from nodes")
    _file_arg(p)
    p.add_argument("--nodes", required=True, help="JSON array of node specs")
    p.add_argument("--local-path", required=True)
    p.add_argument("--png-scale", type=int, default=2)
    p.set_defaults(func=cmd_download_images)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
