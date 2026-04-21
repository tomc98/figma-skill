"""Local cache for Figma files.

Layout:
  ~/.claude/skills/figma/cache/<file_key>/
    raw/
      file.json            # full /files response (authoritative)
      variables.json       # /files/:key/variables/local (may be absent if 403)
      image-fills.json     # /files/:key/images (imageRef → CDN URL)
      meta.json            # fetch timestamp, fetch args, file name, versions
    index/
      outline.txt          # indented navigable-node tree (greppable)
      frames.yaml          # pages → top-level frames (rich)
      text.txt             # <id>\t<text> for all TEXT nodes (greppable)
      components.yaml      # component + componentSet dictionary
      stats.yaml           # counts, sizes
    nodes/
      <node_id>.yaml       # simplified YAML per node (lazy)
    screenshots/
      <node_id>@<scale>x.png  # rendered, lazy

All fetches are idempotent. Subsequent reads hit disk only.
"""

import json
import os
import time
from datetime import datetime, timezone

CACHE_ROOT = os.environ.get(
    "FIGMA_CACHE_DIR",
    os.path.expanduser("~/.claude/skills/figma/cache"),
)

NAVIGABLE_TYPES = {"DOCUMENT", "CANVAS", "SECTION", "FRAME", "COMPONENT",
                   "COMPONENT_SET", "INSTANCE", "GROUP"}


# ─── Paths ─────────────────────────────────────────────────────────

def cache_dir(file_key):
    d = os.path.join(CACHE_ROOT, file_key)
    os.makedirs(d, exist_ok=True)
    return d


def _sub(file_key, *parts):
    d = os.path.join(cache_dir(file_key), *parts)
    os.makedirs(d, exist_ok=True)
    return d


def raw_path(file_key, name):
    return os.path.join(_sub(file_key, "raw"), name)


def index_path(file_key, name):
    return os.path.join(_sub(file_key, "index"), name)


def node_cache_path(file_key, node_id):
    safe = node_id.replace(":", "_")
    return os.path.join(_sub(file_key, "nodes"), f"{safe}.yaml")


def screenshot_path(file_key, node_id, scale, fmt="png"):
    """Path for a cached node render.

    `scale` may be an int (e.g. 2) or a string variant tag (e.g. 'sheet1')
    for internal callers that want isolated cache entries.
    """
    safe = node_id.replace(":", "_")
    ext = fmt.lower() if isinstance(fmt, str) and fmt.startswith(".") is False else str(fmt).lstrip(".").lower()
    return os.path.join(_sub(file_key, "screenshots"), f"{safe}@{scale}x.{ext}")


def is_cached(file_key):
    return os.path.exists(raw_path(file_key, "file.json"))


# ─── Fetch ─────────────────────────────────────────────────────────

def fetch_all(api, file_key, force=False):
    """Fetch the full file + variables + image-fill URLs into the cache.

    Returns a dict with counts/size info.
    """
    if is_cached(file_key) and not force:
        meta_p = raw_path(file_key, "meta.json")
        if os.path.exists(meta_p):
            with open(meta_p) as f:
                meta = json.load(f)
            return {"skipped": True, "cachedAt": meta.get("fetchedAt"), **meta}

    started = time.time()
    print(f"[fetch] GET /files/{file_key} (this may take a while for large files)", flush=True)
    raw = api.get_raw_file(file_key)
    with open(raw_path(file_key, "file.json"), "w") as f:
        json.dump(raw, f)
    file_size = os.path.getsize(raw_path(file_key, "file.json"))
    print(f"[fetch] cached raw file.json ({_human_size(file_size)})", flush=True)

    # Image fills (imageRef → CDN URL)
    try:
        fills = api.get_image_fill_urls(file_key)
        with open(raw_path(file_key, "image-fills.json"), "w") as f:
            json.dump(fills, f)
        print(f"[fetch] cached {len(fills)} image-fill URLs", flush=True)
    except SystemExit:
        raise
    except Exception as e:  # non-fatal
        print(f"[fetch] warn: image-fills failed: {e}", flush=True)

    # Variables (may require paid plan; non-fatal 403)
    try:
        variables = api.get_raw_variables(file_key)
        with open(raw_path(file_key, "variables.json"), "w") as f:
            json.dump(variables, f)
        n = len(variables.get("meta", {}).get("variables", {})) if variables else 0
        print(f"[fetch] cached {n} variables", flush=True)
    except SystemExit:
        raise
    except Exception as e:  # non-fatal
        print(f"[fetch] warn: variables unavailable: {e}", flush=True)

    # Meta
    meta = {
        "fileKey": file_key,
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        "fetchDurationSec": round(time.time() - started, 2),
        "name": raw.get("name", ""),
        "lastModified": raw.get("lastModified", ""),
        "version": raw.get("version", ""),
        "rawSizeBytes": file_size,
    }
    with open(raw_path(file_key, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)

    # Build indexes
    print("[fetch] building indexes...", flush=True)
    stats = build_indexes(file_key)
    print(f"[fetch] done in {round(time.time() - started, 2)}s", flush=True)
    return {**meta, **stats}


# ─── Indexing ──────────────────────────────────────────────────────

def build_indexes(file_key):
    with open(raw_path(file_key, "file.json")) as f:
        raw = json.load(f)

    doc = raw.get("document", {})
    components = raw.get("components", {})
    component_sets = raw.get("componentSets", {})

    # Walk the tree once, accumulating outline, text, frame list, stats
    outline_lines = []
    text_lines = []
    frames_by_page = {}
    node_count_by_type = {}
    total_nodes = 0

    def walk(node, depth, page_name):
        nonlocal total_nodes
        total_nodes += 1
        t = node.get("type", "UNKNOWN")
        node_count_by_type[t] = node_count_by_type.get(t, 0) + 1

        if t in NAVIGABLE_TYPES:
            indent = "  " * depth
            nm = (node.get("name") or "").replace("\n", " ").strip()
            outline_lines.append(f"{indent}{node['id']}\t{t}\t{nm}")

        if t == "TEXT":
            chars = node.get("characters", "")
            if chars:
                text_lines.append(f"{node['id']}\t{chars.replace(chr(10), ' ')}")

        # Track top-level frames of each canvas
        if depth == 2 and t in ("FRAME", "SECTION", "COMPONENT", "COMPONENT_SET"):
            box = node.get("absoluteBoundingBox") or {}
            frames_by_page.setdefault(page_name, []).append({
                "id": node["id"],
                "name": node.get("name", ""),
                "type": t,
                "width": box.get("width"),
                "height": box.get("height"),
            })

        for child in node.get("children", []) or []:
            walk(child, depth + 1, page_name)

    # depth 0 = DOCUMENT, depth 1 = CANVAS (page), depth 2 = top-level frames
    if doc:
        outline_lines.append(f"{doc.get('id','')}\tDOCUMENT\t{doc.get('name','')}")
        for page in doc.get("children", []) or []:
            page_name = page.get("name", "")
            frames_by_page.setdefault(page_name, [])
            walk(page, 1, page_name)

    with open(index_path(file_key, "outline.txt"), "w") as f:
        f.write("\n".join(outline_lines) + "\n")
    with open(index_path(file_key, "text.txt"), "w") as f:
        f.write("\n".join(text_lines) + "\n")

    # Components + componentSets dictionary
    import yaml
    comp_dict = {
        "components": {
            cid: {"id": cid, "key": c.get("key", ""), "name": c.get("name", ""),
                  **({"componentSetId": c["componentSetId"]} if c.get("componentSetId") else {})}
            for cid, c in components.items()
        },
        "componentSets": {
            sid: {"id": sid, "key": s.get("key", ""), "name": s.get("name", ""),
                  **({"description": s["description"]} if s.get("description") else {})}
            for sid, s in component_sets.items()
        },
    }
    with open(index_path(file_key, "components.yaml"), "w") as f:
        yaml.safe_dump(comp_dict, f, sort_keys=False, default_flow_style=False)

    # Frames
    frames_doc = {"pages": [
        {"name": name, "frames": frames} for name, frames in frames_by_page.items()
    ]}
    with open(index_path(file_key, "frames.yaml"), "w") as f:
        yaml.safe_dump(frames_doc, f, sort_keys=False, default_flow_style=False)

    # Stats
    stats = {
        "fileName": raw.get("name", ""),
        "totalNodes": total_nodes,
        "navigableNodes": len(outline_lines),
        "textNodes": len(text_lines),
        "components": len(components),
        "componentSets": len(component_sets),
        "pages": len(frames_by_page),
        "nodeTypes": dict(sorted(node_count_by_type.items(), key=lambda kv: -kv[1])),
        "rawSizeBytes": os.path.getsize(raw_path(file_key, "file.json")),
    }
    with open(index_path(file_key, "stats.yaml"), "w") as f:
        yaml.safe_dump(stats, f, sort_keys=False, default_flow_style=False)

    return stats


# ─── Lookups on cache ─────────────────────────────────────────────

def load_raw(file_key):
    with open(raw_path(file_key, "file.json")) as f:
        return json.load(f)


def load_meta(file_key):
    p = raw_path(file_key, "meta.json")
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return None


def load_stats(file_key):
    import yaml
    p = index_path(file_key, "stats.yaml")
    if os.path.exists(p):
        with open(p) as f:
            return yaml.safe_load(f)
    return None


def find_node_in_raw(raw, node_id):
    """DFS the cached raw document for a node by id. Returns the raw node dict or None."""
    doc = raw.get("document")
    if not doc:
        return None
    stack = [doc]
    while stack:
        n = stack.pop()
        if n.get("id") == node_id:
            return n
        for child in reversed(n.get("children", []) or []):
            stack.append(child)
    return None


def ancestors_of(raw, node_id):
    """Return path from root to node (inclusive), each as {id, name, type}."""
    doc = raw.get("document")
    if not doc:
        return []
    # DFS with path tracking
    stack = [(doc, [])]
    while stack:
        n, path = stack.pop()
        new_path = path + [{"id": n.get("id"), "name": n.get("name", ""), "type": n.get("type", "")}]
        if n.get("id") == node_id:
            return new_path
        for child in reversed(n.get("children", []) or []):
            stack.append((child, new_path))
    return []


def extract_outline(file_key, node_id=None, max_depth=None):
    """Return outline.txt optionally scoped to a subtree."""
    with open(index_path(file_key, "outline.txt")) as f:
        lines = f.read().splitlines()

    if not node_id:
        if max_depth is None:
            return lines
        return [ln for ln in lines if _leading_indent(ln) <= max_depth]

    # Find node line and take contiguous deeper-indented lines
    result = []
    base_indent = None
    for ln in lines:
        if base_indent is None:
            # Find start line by id field
            parts = ln.lstrip().split("\t", 2)
            if parts and parts[0] == node_id:
                base_indent = _leading_indent(ln)
                result.append(ln)
        else:
            cur = _leading_indent(ln)
            if cur <= base_indent:
                break
            if max_depth is None or cur - base_indent <= max_depth:
                result.append(ln)
    return result


def _leading_indent(line):
    n = 0
    while n < len(line) and line[n] == " ":
        n += 1
    return n // 2  # outline uses 2-space indent per level


def search(file_key, query, include_text=True):
    """Grep outline.txt (names) and text.txt (content) for substring matches.

    Returns list of {id, type, name_or_text, source}.
    """
    q = query.lower()
    results = []
    try:
        with open(index_path(file_key, "outline.txt")) as f:
            for ln in f:
                if q in ln.lower():
                    parts = ln.strip().split("\t", 2)
                    if len(parts) == 3:
                        results.append({"id": parts[0], "type": parts[1], "value": parts[2], "source": "name"})
    except FileNotFoundError:
        pass
    if include_text:
        try:
            with open(index_path(file_key, "text.txt")) as f:
                for ln in f:
                    if q in ln.lower():
                        parts = ln.rstrip().split("\t", 1)
                        if len(parts) == 2:
                            results.append({"id": parts[0], "type": "TEXT", "value": parts[1], "source": "text"})
        except FileNotFoundError:
            pass
    return results


# ─── Helpers ───────────────────────────────────────────────────────

def _human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"
