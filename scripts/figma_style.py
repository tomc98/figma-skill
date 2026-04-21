import math

from figma_utils import is_visible, generate_css_shorthand, has_value, is_stroke_weights


def convert_color(color, opacity=1):
    r = round(color["r"] * 255)
    g = round(color["g"] * 255)
    b = round(color["b"] * 255)
    a = round(opacity * color.get("a", 1) * 100) / 100
    hex_str = "#" + format((1 << 24) + (r << 16) + (g << 8) + b, "06X")[1:]
    return {"hex": hex_str, "opacity": a}


def format_rgba_color(color, opacity=1):
    r = round(color["r"] * 255)
    g = round(color["g"] * 255)
    b = round(color["b"] * 255)
    a = round(opacity * color.get("a", 1) * 100) / 100
    return f"rgba({r}, {g}, {b}, {a})"


def parse_paint(raw, has_children=False):
    paint_type = raw.get("type", "")

    if paint_type == "SOLID":
        color = raw.get("color", {})
        op = raw.get("opacity", 1)
        converted = convert_color(color, op)
        if converted["opacity"] < 1:
            return format_rgba_color(color, op)
        return converted["hex"]

    if paint_type == "IMAGE":
        scale_mode = raw.get("scaleMode", "FILL")
        scaling_factor = raw.get("scalingFactor", 1)
        is_background = has_children or scale_mode == "TILE"
        css_props, processing = translate_scale_mode(scale_mode, has_children, scaling_factor)
        result = {
            "type": "IMAGE",
            "imageRef": raw.get("imageRef"),
            "scaleMode": scale_mode,
            "scalingFactor": scaling_factor,
            **css_props,
        }
        image_download_args = {**processing}
        if raw.get("imageTransform"):
            transform_info = handle_image_transform(raw["imageTransform"])
            image_download_args["needsCropping"] = True
            image_download_args["cropTransform"] = transform_info["cropTransform"]
            image_download_args["filenameSuffix"] = transform_info["filenameSuffix"]
            if "requiresImageDimensions" not in image_download_args:
                image_download_args["requiresImageDimensions"] = processing.get("requiresImageDimensions", False)
        result["imageDownloadArguments"] = image_download_args
        return result

    if paint_type.startswith("GRADIENT_"):
        return {
            "type": paint_type,
            "gradient": convert_gradient_to_css(raw),
        }

    if paint_type == "PATTERN":
        return parse_pattern_paint(raw)

    return None


def build_simplified_strokes(node, has_children=False):
    strokes = {"colors": []}
    if has_value("strokes", node) and isinstance(node["strokes"], list) and node["strokes"]:
        strokes["colors"] = [parse_paint(s, has_children) for s in node["strokes"] if is_visible(s)]
    if has_value("strokeWeight", node) and isinstance(node["strokeWeight"], (int, float)) and node["strokeWeight"] > 0:
        strokes["strokeWeight"] = f"{node['strokeWeight']}px"
    if has_value("strokeDashes", node) and isinstance(node["strokeDashes"], list) and node["strokeDashes"]:
        strokes["strokeDashes"] = node["strokeDashes"]
    if has_value("individualStrokeWeights", node) and is_stroke_weights(node["individualStrokeWeights"]):
        w = node["individualStrokeWeights"]
        strokes["strokeWeight"] = generate_css_shorthand(w["top"], w["right"], w["bottom"], w["left"])
    return strokes


def translate_scale_mode(scale_mode, has_children, scaling_factor=None):
    css_props = {}
    processing = {"needsCropping": False, "requiresImageDimensions": False}

    is_background = has_children or scale_mode == "TILE"

    if scale_mode == "FILL":
        if is_background:
            css_props["backgroundSize"] = "cover"
            css_props["backgroundRepeat"] = "no-repeat"
        else:
            css_props["objectFit"] = "cover"
    elif scale_mode == "FIT":
        if is_background:
            css_props["backgroundSize"] = "contain"
            css_props["backgroundRepeat"] = "no-repeat"
        else:
            css_props["objectFit"] = "contain"
    elif scale_mode == "TILE":
        factor = scaling_factor if scaling_factor else 1
        css_props["backgroundRepeat"] = "repeat"
        css_props["backgroundSize"] = f"calc(var(--original-width) * {factor})"
        processing["requiresImageDimensions"] = True
    elif scale_mode == "STRETCH":
        if is_background:
            css_props["backgroundSize"] = "100% 100%"
            css_props["backgroundRepeat"] = "no-repeat"
        else:
            css_props["objectFit"] = "fill"

    return css_props, processing


def handle_image_transform(image_transform):
    h = generate_transform_hash(image_transform)
    return {
        "needsCropping": True,
        "requiresImageDimensions": False,
        "cropTransform": image_transform,
        "filenameSuffix": h,
    }


def generate_transform_hash(transform):
    values = []
    for row in transform:
        values.extend(row)
    h = 0
    for val in values:
        for ch in str(val):
            h = ((h << 5) - h + ord(ch)) & 0xFFFFFFFF
    return format(abs(h), "x")[:6]


def convert_gradient_to_css(gradient):
    sorted_stops = sorted(gradient.get("gradientStops", []), key=lambda s: s["position"])
    sorted_gradient = {**gradient, "gradientStops": sorted_stops}
    stops, css_geometry = map_gradient_stops(sorted_gradient)

    type_map = {
        "GRADIENT_LINEAR": f"linear-gradient({css_geometry}, {stops})",
        "GRADIENT_RADIAL": f"radial-gradient({css_geometry}, {stops})",
        "GRADIENT_ANGULAR": f"conic-gradient({css_geometry}, {stops})",
        "GRADIENT_DIAMOND": f"radial-gradient({css_geometry}, {stops})",
    }
    return type_map.get(gradient["type"], f"linear-gradient(0deg, {stops})")


def map_gradient_stops(gradient):
    handles = gradient.get("gradientHandlePositions", [])
    if not handles or len(handles) < 2:
        stops = ", ".join(
            f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
            for s in gradient["gradientStops"]
        )
        return stops, "0deg"

    handle1, handle2 = handles[0], handles[1]
    handle3 = handles[2] if len(handles) > 2 else None

    if gradient["type"] == "GRADIENT_LINEAR":
        return map_linear_gradient(gradient["gradientStops"], handle1, handle2)
    elif gradient["type"] == "GRADIENT_RADIAL":
        return map_radial_gradient(gradient["gradientStops"], handle1, handle2, handle3)
    elif gradient["type"] == "GRADIENT_ANGULAR":
        return map_angular_gradient(gradient["gradientStops"], handle1, handle2, handle3)
    elif gradient["type"] == "GRADIENT_DIAMOND":
        return map_diamond_gradient(gradient["gradientStops"], handle1, handle2, handle3)
    else:
        stops = ", ".join(
            f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
            for s in gradient["gradientStops"]
        )
        return stops, "0deg"


def map_linear_gradient(gradient_stops, start, end):
    dx = end["x"] - start["x"]
    dy = end["y"] - start["y"]
    length = math.sqrt(dx * dx + dy * dy)
    if length == 0:
        stops = ", ".join(
            f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
            for s in gradient_stops
        )
        return stops, "0deg"

    angle = math.atan2(dy, dx) * (180 / math.pi) + 90
    intersections = find_extended_line_intersections(start, end)

    if len(intersections) >= 2:
        full_start = min(intersections[0], intersections[1])
        full_end = max(intersections[0], intersections[1])
        mapped = []
        for s in gradient_stops:
            color = format_rgba_color(s["color"])
            t = s["position"]
            if full_end != full_start:
                extended_pos = (t - full_start) / (full_end - full_start)
            else:
                extended_pos = t
            clamped = max(0, min(1, extended_pos))
            mapped.append(f"{color} {round(clamped * 100)}%")
        return ", ".join(mapped), f"{round(angle)}deg"

    stops = ", ".join(
        f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
        for s in gradient_stops
    )
    return stops, f"{round(angle)}deg"


def find_extended_line_intersections(start, end):
    dx = end["x"] - start["x"]
    dy = end["y"] - start["y"]
    if abs(dx) < 1e-10 and abs(dy) < 1e-10:
        return []

    intersections = []
    # Top edge y=0
    if abs(dy) > 1e-10:
        t = -start["y"] / dy
        x = start["x"] + t * dx
        if 0 <= x <= 1:
            intersections.append(t)
    # Bottom edge y=1
    if abs(dy) > 1e-10:
        t = (1 - start["y"]) / dy
        x = start["x"] + t * dx
        if 0 <= x <= 1:
            intersections.append(t)
    # Left edge x=0
    if abs(dx) > 1e-10:
        t = -start["x"] / dx
        y = start["y"] + t * dy
        if 0 <= y <= 1:
            intersections.append(t)
    # Right edge x=1
    if abs(dx) > 1e-10:
        t = (1 - start["x"]) / dx
        y = start["y"] + t * dy
        if 0 <= y <= 1:
            intersections.append(t)

    unique = sorted(set(round(t, 6) for t in intersections))
    return unique


def map_radial_gradient(gradient_stops, center, edge, width_handle):
    cx, cy = round(center["x"] * 100), round(center["y"] * 100)
    stops = ", ".join(
        f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
        for s in gradient_stops
    )
    return stops, f"circle at {cx}% {cy}%"


def map_angular_gradient(gradient_stops, center, angle_handle, width_handle):
    cx, cy = round(center["x"] * 100), round(center["y"] * 100)
    angle = math.atan2(
        angle_handle["y"] - center["y"],
        angle_handle["x"] - center["x"],
    ) * (180 / math.pi) + 90
    stops = ", ".join(
        f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
        for s in gradient_stops
    )
    return stops, f"from {round(angle)}deg at {cx}% {cy}%"


def map_diamond_gradient(gradient_stops, center, edge, width_handle):
    cx, cy = round(center["x"] * 100), round(center["y"] * 100)
    stops = ", ".join(
        f"{format_rgba_color(s['color'])} {round(s['position'] * 100)}%"
        for s in gradient_stops
    )
    return stops, f"ellipse at {cx}% {cy}%"


def parse_pattern_paint(raw):
    h_align = {"START": "left", "CENTER": "center", "END": "right"}.get(
        raw.get("horizontalAlignment", "START"), "left"
    )
    v_align = {"START": "top", "CENTER": "center", "END": "bottom"}.get(
        raw.get("verticalAlignment", "START"), "top"
    )
    return {
        "type": "PATTERN",
        "patternSource": {"type": "IMAGE-PNG", "nodeId": raw.get("sourceNodeId")},
        "backgroundRepeat": "repeat",
        "backgroundSize": f"{round(raw.get('scalingFactor', 1) * 100)}%",
        "backgroundPosition": f"{h_align} {v_align}",
    }
