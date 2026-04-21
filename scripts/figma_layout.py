from figma_utils import (
    is_frame,
    is_layout,
    is_in_auto_layout_flow,
    generate_css_shorthand,
    pixel_round,
    has_value,
)


def build_simplified_layout(node, parent=None):
    frame_values = build_frame_values(node)
    layout_values = build_layout_values(node, parent, frame_values.get("mode", "none"))
    if layout_values:
        result = {**frame_values, **layout_values}
    else:
        result = frame_values
    return result


def convert_align(axis_align, stretch=None):
    if stretch and stretch.get("mode") != "none":
        children = stretch.get("children", [])
        mode = stretch["mode"]
        axis = stretch["axis"]
        direction = get_direction(axis, mode)
        if len(children) > 0:
            should_stretch = True
            for c in children:
                if not should_stretch:
                    break
                if c.get("layoutPositioning") == "ABSOLUTE":
                    continue
                if direction == "horizontal":
                    should_stretch = c.get("layoutSizingHorizontal") == "FILL"
                elif direction == "vertical":
                    should_stretch = c.get("layoutSizingVertical") == "FILL"
                else:
                    should_stretch = False
            if should_stretch:
                return "stretch"

    mapping = {
        "MAX": "flex-end",
        "CENTER": "center",
        "SPACE_BETWEEN": "space-between",
        "BASELINE": "baseline",
    }
    return mapping.get(axis_align)


def convert_self_align(align):
    mapping = {
        "MAX": "flex-end",
        "CENTER": "center",
        "STRETCH": "stretch",
    }
    return mapping.get(align)


def convert_sizing(s):
    mapping = {
        "FIXED": "fixed",
        "FILL": "fill",
        "HUG": "hug",
    }
    return mapping.get(s)


def get_direction(axis, mode):
    if axis == "primary":
        return "horizontal" if mode == "row" else "vertical"
    if axis == "counter":
        return "vertical" if mode == "row" else "horizontal"
    return None


def build_frame_values(node):
    if not is_frame(node):
        return {"mode": "none"}

    layout_mode = node.get("layoutMode")
    if layout_mode is None or layout_mode == "NONE":
        mode = "none"
    elif layout_mode == "HORIZONTAL":
        mode = "row"
    else:
        mode = "column"

    overflow_scroll = []
    overflow_dir = node.get("overflowDirection", "")
    if "HORIZONTAL" in overflow_dir:
        overflow_scroll.append("x")
    if "VERTICAL" in overflow_dir:
        overflow_scroll.append("y")

    if mode == "none":
        result = {"mode": mode}
        if overflow_scroll:
            result["overflowScroll"] = overflow_scroll
        return result

    children = node.get("children", [])

    justify_content = convert_align(
        node.get("primaryAxisAlignItems", "MIN"),
        {"children": children, "axis": "primary", "mode": mode},
    )
    align_items = convert_align(
        node.get("counterAxisAlignItems", "MIN"),
        {"children": children, "axis": "counter", "mode": mode},
    )

    wrap = True if node.get("layoutWrap") == "WRAP" else None

    item_spacing = node.get("itemSpacing")
    gap = f"{item_spacing}px" if item_spacing else None

    pt = node.get("paddingTop", 0)
    pr = node.get("paddingRight", 0)
    pb = node.get("paddingBottom", 0)
    pl = node.get("paddingLeft", 0)
    padding = generate_css_shorthand(pt, pr, pb, pl)

    result = {"mode": mode}
    if justify_content:
        result["justifyContent"] = justify_content
    if align_items:
        result["alignItems"] = align_items
    if wrap:
        result["wrap"] = wrap
    if gap:
        result["gap"] = gap
    if padding:
        result["padding"] = padding
    if overflow_scroll:
        result["overflowScroll"] = overflow_scroll

    return result


def build_layout_values(node, parent, mode):
    if not is_layout(node):
        return None

    result = {}

    h_sizing = convert_sizing(node.get("layoutSizingHorizontal"))
    v_sizing = convert_sizing(node.get("layoutSizingVertical"))
    sizing = {}
    if h_sizing:
        sizing["horizontal"] = h_sizing
    if v_sizing:
        sizing["vertical"] = v_sizing
    if sizing:
        result["sizing"] = sizing

    align_self = convert_self_align(node.get("layoutAlign"))
    if align_self:
        result["alignSelf"] = align_self

    box = node.get("absoluteBoundingBox", {})
    width = pixel_round(box.get("width", 0))
    height = pixel_round(box.get("height", 0))

    if parent and is_frame(parent) and not is_in_auto_layout_flow(node, parent):
        if node.get("layoutPositioning") == "ABSOLUTE":
            result["position"] = "absolute"
        parent_box = parent.get("absoluteBoundingBox", {})
        loc_x = pixel_round(box.get("x", 0) - parent_box.get("x", 0))
        loc_y = pixel_round(box.get("y", 0) - parent_box.get("y", 0))
        result["locationRelativeToParent"] = {"x": loc_x, "y": loc_y}

    layout_grow = node.get("layoutGrow", 0)

    if mode == "row":
        if layout_grow != 1 and h_sizing == "fixed":
            result["width"] = width
        if node.get("layoutAlign") != "STRETCH" and v_sizing == "fixed":
            result["height"] = height
        if has_value("preserveRatio", node) and node["preserveRatio"]:
            if height != 0:
                result["aspectRatio"] = pixel_round(width / height)
    elif mode == "column":
        if node.get("layoutAlign") != "STRETCH" and h_sizing == "fixed":
            result["width"] = width
        if layout_grow != 1 and v_sizing == "fixed":
            result["height"] = height
        if has_value("preserveRatio", node) and node["preserveRatio"]:
            if height != 0:
                result["aspectRatio"] = pixel_round(width / height)
    else:
        if h_sizing == "fixed" or h_sizing is None:
            result["width"] = width
        if v_sizing == "fixed" or v_sizing is None:
            result["height"] = height

    return result if result else None
