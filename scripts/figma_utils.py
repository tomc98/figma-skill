import hashlib
import re
import string


def is_visible(node):
    return node.get("visible", True)


def parse_figma_url(s):
    """Extract (file_key, node_id) from a Figma URL or identifier.

    Accepts:
      - https://www.figma.com/design/<KEY>/...?node-id=1-2
      - https://www.figma.com/file/<KEY>/...?node-id=1-2
      - <KEY>
    Returns (file_key, node_id) where node_id may be None. Node IDs with
    `-` are normalized to `:` (Figma URL format vs API format).
    """
    if not s:
        return None, None
    file_key = s
    node_id = None
    m = re.search(r"figma\.com/(?:file|design|proto|board)/([A-Za-z0-9]+)", s)
    if m:
        file_key = m.group(1)
    m = re.search(r"[?&]node-id=([0-9%A-Za-z:\-]+)", s)
    if m:
        node_id = m.group(1).replace("%3A", ":").replace("-", ":")
    return file_key, node_id


def stable_var_id(prefix, value_json):
    """Deterministic var id: prefix + 6 chars of SHA1 of the value JSON.

    Uppercase base32-like so the IDs look like layout_ABC123 (matches the
    previous visual style) while being reproducible across runs.
    """
    digest = hashlib.sha1(value_json.encode("utf-8")).digest()
    chars = string.ascii_uppercase + string.digits
    result = "".join(chars[b % len(chars)] for b in digest[:6])
    return f"{prefix}_{result}"


def generate_var_id(prefix="var"):
    """Back-compat shim; prefer stable_var_id for deterministic output."""
    import random
    chars = string.ascii_uppercase + string.digits
    result = "".join(random.choice(chars) for _ in range(6))
    return f"{prefix}_{result}"


def generate_var_id(prefix="var"):
    chars = string.ascii_uppercase + string.digits
    result = "".join(random.choice(chars) for _ in range(6))
    return f"{prefix}_{result}"


def generate_css_shorthand(top, right, bottom, left, ignore_zero=True, suffix="px"):
    if ignore_zero and top == 0 and right == 0 and bottom == 0 and left == 0:
        return None
    if top == right == bottom == left:
        return f"{top}{suffix}"
    if top == bottom and right == left:
        return f"{top}{suffix} {right}{suffix}"
    if right == left:
        return f"{top}{suffix} {right}{suffix} {bottom}{suffix}"
    return f"{top}{suffix} {right}{suffix} {bottom}{suffix} {left}{suffix}"


def pixel_round(num):
    return round(num, 2)


def remove_empty_keys(obj):
    if isinstance(obj, list):
        return [remove_empty_keys(item) for item in obj]
    if isinstance(obj, dict):
        result = {}
        for k, v in obj.items():
            cleaned = remove_empty_keys(v)
            if isinstance(cleaned, list) and len(cleaned) == 0:
                continue
            if isinstance(cleaned, dict) and len(cleaned) == 0:
                continue
            result[k] = cleaned
        return result
    return obj


def is_frame(node):
    return "clipsContent" in node


def is_layout(node):
    box = node.get("absoluteBoundingBox")
    if not box:
        return False
    return all(k in box for k in ("x", "y", "width", "height"))


def is_in_auto_layout_flow(node, parent):
    if not is_frame(parent):
        return False
    if parent.get("layoutMode") not in ("HORIZONTAL", "VERTICAL"):
        return False
    if not is_layout(node):
        return False
    if node.get("layoutPositioning") == "ABSOLUTE":
        return False
    return True


def has_value(key, obj):
    return key in obj and obj[key] is not None


def is_stroke_weights(val):
    return isinstance(val, dict) and all(k in val for k in ("top", "right", "bottom", "left"))


def is_rectangle_corner_radii(val):
    return isinstance(val, list) and len(val) == 4 and all(isinstance(v, (int, float)) for v in val)
