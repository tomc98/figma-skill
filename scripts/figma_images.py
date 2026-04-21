import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from figma_api import FigmaAPI


def download_images(api, file_key, nodes, local_path, png_scale=2):
    """
    Orchestrator: separates nodes into imageRef-based and nodeId-based,
    fetches URLs, downloads + optional crop.

    nodes: list of dicts with keys: nodeId, imageRef?, fileName, needsCropping?,
           cropTransform?, requiresImageDimensions?, filenameSuffix?
    Returns list of result dicts.
    """
    os.makedirs(local_path, exist_ok=True)
    results = []

    image_fills = [n for n in nodes if n.get("imageRef")]
    render_nodes = [n for n in nodes if n.get("nodeId") and not n.get("imageRef")]

    if image_fills:
        fill_urls = api.get_image_fill_urls(file_key)
        for item in image_fills:
            image_url = fill_urls.get(item["imageRef"])
            if image_url:
                result = download_and_process_image(api, item, local_path, image_url)
                results.append(result)

    if render_nodes:
        png_nodes = [n for n in render_nodes if not n["fileName"].lower().endswith(".svg")]
        svg_nodes = [n for n in render_nodes if n["fileName"].lower().endswith(".svg")]

        if png_nodes:
            png_urls = api.get_node_render_urls(
                file_key, [n["nodeId"] for n in png_nodes], "png", png_scale
            )
            for item in png_nodes:
                url = png_urls.get(item["nodeId"])
                if url:
                    results.append(download_and_process_image(api, item, local_path, url))

        if svg_nodes:
            svg_urls = api.get_node_render_urls(
                file_key, [n["nodeId"] for n in svg_nodes], "svg"
            )
            for item in svg_nodes:
                url = svg_urls.get(item["nodeId"])
                if url:
                    results.append(download_and_process_image(api, item, local_path, url))

    return results


def download_and_process_image(api, item, local_path, image_url):
    """Download image, optionally crop with Pillow, return result dict."""
    file_name = item["fileName"]
    if item.get("filenameSuffix") and item["filenameSuffix"] not in file_name:
        name, ext = os.path.splitext(file_name)
        file_name = f"{name}-{item['filenameSuffix']}{ext}"

    dest = os.path.join(local_path, file_name)
    api.download_file(image_url, dest)

    orig_dims = get_image_dimensions(dest)
    final_dims = orig_dims.copy()
    was_cropped = False

    if item.get("needsCropping") and item.get("cropTransform"):
        apply_crop_transform(dest, item["cropTransform"])
        final_dims = get_image_dimensions(dest)
        was_cropped = True

    result = {
        "filePath": dest,
        "fileName": file_name,
        "originalDimensions": orig_dims,
        "finalDimensions": final_dims,
        "wasCropped": was_cropped,
    }

    if item.get("requiresImageDimensions"):
        result["cssVariables"] = (
            f"--original-width: {final_dims['width']}px; "
            f"--original-height: {final_dims['height']}px;"
        )

    return result


def apply_crop_transform(image_path, crop_transform):
    """Apply Figma transform matrix crop using Pillow."""
    from PIL import Image

    img = Image.open(image_path)
    w, h = img.size

    scale_x = crop_transform[0][0] if len(crop_transform) > 0 and len(crop_transform[0]) > 0 else 1
    translate_x = crop_transform[0][2] if len(crop_transform) > 0 and len(crop_transform[0]) > 2 else 0
    scale_y = crop_transform[1][1] if len(crop_transform) > 1 and len(crop_transform[1]) > 1 else 1
    translate_y = crop_transform[1][2] if len(crop_transform) > 1 and len(crop_transform[1]) > 2 else 0

    left = max(0, round(translate_x * w))
    top = max(0, round(translate_y * h))
    crop_w = min(w - left, round(scale_x * w))
    crop_h = min(h - top, round(scale_y * h))

    if crop_w <= 0 or crop_h <= 0:
        return

    cropped = img.crop((left, top, left + crop_w, top + crop_h))
    cropped.save(image_path)


def get_image_dimensions(image_path):
    """Get image width/height using Pillow."""
    try:
        from PIL import Image
        img = Image.open(image_path)
        return {"width": img.size[0], "height": img.size[1]}
    except Exception:
        return {"width": 1000, "height": 1000}


def generate_transform_hash(transform):
    """Generate a short hash from a transform matrix for unique filenames."""
    values = []
    for row in transform:
        values.extend(row)
    h = 0
    for val in values:
        for ch in str(val):
            h = ((h << 5) - h + ord(ch)) & 0xFFFFFFFF
    return format(abs(h), "x")[:6]
