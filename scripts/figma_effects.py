from figma_style import format_rgba_color
from figma_utils import has_value


def build_simplified_effects(node):
    if not has_value("effects", node):
        return {}
    effects = [e for e in node["effects"] if e.get("visible", True)]

    drop_shadows = [simplify_drop_shadow(e) for e in effects if e["type"] == "DROP_SHADOW"]
    inner_shadows = [simplify_inner_shadow(e) for e in effects if e["type"] == "INNER_SHADOW"]
    box_shadow = ", ".join(drop_shadows + inner_shadows)

    filter_blurs = " ".join(simplify_blur(e) for e in effects if e["type"] == "LAYER_BLUR")
    backdrop_blurs = " ".join(simplify_blur(e) for e in effects if e["type"] == "BACKGROUND_BLUR")

    result = {}
    if box_shadow:
        if node.get("type") == "TEXT":
            result["textShadow"] = box_shadow
        else:
            result["boxShadow"] = box_shadow
    if filter_blurs:
        result["filter"] = filter_blurs
    if backdrop_blurs:
        result["backdropFilter"] = backdrop_blurs
    return result


def simplify_drop_shadow(effect):
    offset = effect.get("offset", {})
    return (
        f"{offset.get('x', 0)}px {offset.get('y', 0)}px "
        f"{effect.get('radius', 0)}px {effect.get('spread', 0)}px "
        f"{format_rgba_color(effect['color'])}"
    )


def simplify_inner_shadow(effect):
    offset = effect.get("offset", {})
    return (
        f"inset {offset.get('x', 0)}px {offset.get('y', 0)}px "
        f"{effect.get('radius', 0)}px {effect.get('spread', 0)}px "
        f"{format_rgba_color(effect['color'])}"
    )


def simplify_blur(effect):
    return f"blur({effect.get('radius', 0)}px)"
