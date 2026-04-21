from figma_utils import has_value


def is_text_node(node):
    return node.get("type") == "TEXT"


def has_text_style(node):
    return has_value("style", node) and isinstance(node["style"], dict) and len(node["style"]) > 0


def extract_node_text(node):
    if has_value("characters", node) and node["characters"]:
        return node["characters"]
    return None


def extract_text_style(node):
    if not has_text_style(node):
        return None
    style = node["style"]
    result = {}
    if "fontFamily" in style:
        result["fontFamily"] = style["fontFamily"]
    if "fontWeight" in style:
        result["fontWeight"] = style["fontWeight"]
    if "fontSize" in style:
        result["fontSize"] = style["fontSize"]
    if style.get("lineHeightPx") and style.get("fontSize"):
        result["lineHeight"] = f"{style['lineHeightPx'] / style['fontSize']}em"
    if style.get("letterSpacing") and style["letterSpacing"] != 0 and style.get("fontSize"):
        result["letterSpacing"] = f"{(style['letterSpacing'] / style['fontSize']) * 100}%"
    if "textCase" in style:
        result["textCase"] = style["textCase"]
    if "textAlignHorizontal" in style:
        result["textAlignHorizontal"] = style["textAlignHorizontal"]
    if "textAlignVertical" in style:
        result["textAlignVertical"] = style["textAlignVertical"]
    return result
