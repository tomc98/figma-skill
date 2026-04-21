import json
from figma_utils import is_visible, stable_var_id, has_value, is_rectangle_corner_radii
from figma_layout import build_simplified_layout
from figma_style import parse_paint, build_simplified_strokes
from figma_effects import build_simplified_effects
from figma_text import is_text_node, has_text_style, extract_node_text, extract_text_style
from figma_component import simplify_components, simplify_component_sets

SVG_ELIGIBLE_TYPES = {"IMAGE-SVG", "STAR", "LINE", "ELLIPSE", "REGULAR_POLYGON", "RECTANGLE"}


def simplify_raw_figma_response(api_response, max_depth=None):
    metadata, raw_nodes, components, component_sets, extra_styles = parse_api_response(api_response)

    global_vars = {"styles": {}, "extraStyles": extra_styles}
    extractors = [layout_extractor, text_extractor, visuals_extractor, component_extractor]

    extracted = extract_from_design(
        raw_nodes, extractors,
        {"maxDepth": max_depth, "afterChildren": collapse_svg_containers},
        global_vars,
    )

    return {
        **metadata,
        "nodes": extracted["nodes"],
        "components": simplify_components(components),
        "componentSets": simplify_component_sets(component_sets),
        "globalVars": {"styles": extracted["globalVars"]["styles"]},
    }


def parse_api_response(data):
    components = {}
    component_sets = {}
    extra_styles = {}

    if "nodes" in data:
        nodes_to_parse = []
        for node_resp in data["nodes"].values():
            if node_resp.get("components"):
                components.update(node_resp["components"])
            if node_resp.get("componentSets"):
                component_sets.update(node_resp["componentSets"])
            if node_resp.get("styles"):
                extra_styles.update(node_resp["styles"])
            doc = node_resp.get("document")
            if doc and is_visible(doc):
                nodes_to_parse.append(doc)
    else:
        components = data.get("components", {})
        component_sets = data.get("componentSets", {})
        extra_styles = data.get("styles", {})
        nodes_to_parse = [c for c in data.get("document", {}).get("children", []) if is_visible(c)]

    return {"name": data.get("name", "")}, nodes_to_parse, components, component_sets, extra_styles


def extract_from_design(nodes, extractors, options=None, global_vars=None):
    options = options or {}
    global_vars = global_vars or {"styles": {}}
    context = {"globalVars": global_vars, "currentDepth": 0, "parent": None}

    processed = []
    for node in nodes:
        if not should_process_node(node, options):
            continue
        result = process_node(node, extractors, context, options)
        if result:
            processed.append(result)

    return {"nodes": processed, "globalVars": context["globalVars"]}


def process_node(node, extractors, context, options):
    if not should_process_node(node, options):
        return None

    result = {
        "id": node["id"],
        "name": node["name"],
        "type": "IMAGE-SVG" if node.get("type") == "VECTOR" else node.get("type", "UNKNOWN"),
    }

    for extractor in extractors:
        extractor(node, result, context)

    max_depth = options.get("maxDepth")
    if max_depth is not None and context["currentDepth"] >= max_depth:
        pass
    elif has_value("children", node) and isinstance(node["children"], list) and node["children"]:
        child_context = {
            "globalVars": context["globalVars"],
            "currentDepth": context["currentDepth"] + 1,
            "parent": node,
        }
        children = []
        for child in node["children"]:
            if should_process_node(child, options):
                child_result = process_node(child, extractors, child_context, options)
                if child_result:
                    children.append(child_result)

        if children:
            after_children = options.get("afterChildren")
            if after_children:
                children = after_children(node, result, children)
            if children:
                result["children"] = children

    return result


def should_process_node(node, options):
    if not is_visible(node):
        return False
    node_filter = options.get("nodeFilter")
    if node_filter and not node_filter(node):
        return False
    return True


# ─── Extractors ──────────────────────────────────────────────────

def find_or_create_var(global_vars, value, prefix):
    value_json = json.dumps(value, sort_keys=True)
    for var_id, existing in global_vars["styles"].items():
        if json.dumps(existing, sort_keys=True) == value_json:
            return var_id
    var_id = stable_var_id(prefix, value_json)
    global_vars["styles"][var_id] = value
    return var_id


def get_style_name(node, context, keys):
    if not has_value("styles", node):
        return None
    style_map = node["styles"]
    if not isinstance(style_map, dict):
        return None
    for key in keys:
        style_id = style_map.get(key)
        if style_id:
            extra = context["globalVars"].get("extraStyles", {})
            meta = extra.get(style_id, {})
            if isinstance(meta, dict) and meta.get("name"):
                return meta["name"]
    return None


def layout_extractor(node, result, context):
    layout = build_simplified_layout(node, context.get("parent"))
    if len(layout) > 1:
        result["layout"] = find_or_create_var(context["globalVars"], layout, "layout")


def text_extractor(node, result, context):
    if is_text_node(node):
        text = extract_node_text(node)
        if text:
            result["text"] = text
    if has_text_style(node):
        style = extract_text_style(node)
        if style:
            name = get_style_name(node, context, ["text", "typography"])
            if name:
                context["globalVars"]["styles"][name] = style
                result["textStyle"] = name
            else:
                result["textStyle"] = find_or_create_var(context["globalVars"], style, "style")


def visuals_extractor(node, result, context):
    has_children = (
        has_value("children", node)
        and isinstance(node.get("children"), list)
        and len(node.get("children", [])) > 0
    )

    # fills
    if has_value("fills", node) and isinstance(node["fills"], list) and node["fills"]:
        fills = [parse_paint(f, has_children) for f in reversed(node["fills"])]
        name = get_style_name(node, context, ["fill", "fills"])
        if name:
            context["globalVars"]["styles"][name] = fills
            result["fills"] = name
        else:
            result["fills"] = find_or_create_var(context["globalVars"], fills, "fill")

    # strokes
    strokes = build_simplified_strokes(node, has_children)
    if strokes["colors"]:
        name = get_style_name(node, context, ["stroke", "strokes"])
        if name:
            context["globalVars"]["styles"][name] = strokes["colors"]
            result["strokes"] = name
            if strokes.get("strokeWeight"):
                result["strokeWeight"] = strokes["strokeWeight"]
            if strokes.get("strokeDashes"):
                result["strokeDashes"] = strokes["strokeDashes"]
            if strokes.get("strokeWeights"):
                result["strokeWeights"] = strokes["strokeWeights"]
        else:
            result["strokes"] = find_or_create_var(context["globalVars"], strokes, "stroke")

    # effects
    effects = build_simplified_effects(node)
    if effects:
        name = get_style_name(node, context, ["effect", "effects"])
        if name:
            context["globalVars"]["styles"][name] = effects
            result["effects"] = name
        else:
            result["effects"] = find_or_create_var(context["globalVars"], effects, "effect")

    # opacity
    if has_value("opacity", node) and isinstance(node.get("opacity"), (int, float)) and node.get("opacity") != 1:
        result["opacity"] = node["opacity"]

    # border radius
    if has_value("cornerRadius", node) and isinstance(node.get("cornerRadius"), (int, float)):
        result["borderRadius"] = f"{node['cornerRadius']}px"
    if has_value("rectangleCornerRadii", node) and is_rectangle_corner_radii(node.get("rectangleCornerRadii")):
        r = node["rectangleCornerRadii"]
        result["borderRadius"] = f"{r[0]}px {r[1]}px {r[2]}px {r[3]}px"


def component_extractor(node, result, context):
    if node.get("type") == "INSTANCE":
        if has_value("componentId", node):
            result["componentId"] = node["componentId"]
        if has_value("componentProperties", node) and node["componentProperties"]:
            result["componentProperties"] = [
                {"name": name, "value": str(prop.get("value", "")), "type": prop.get("type", "")}
                for name, prop in node["componentProperties"].items()
            ]


def collapse_svg_containers(node, result, children):
    if node.get("type") in ("FRAME", "GROUP", "INSTANCE"):
        if all(c.get("type") in SVG_ELIGIBLE_TYPES for c in children):
            result["type"] = "IMAGE-SVG"
            return []
    return children
