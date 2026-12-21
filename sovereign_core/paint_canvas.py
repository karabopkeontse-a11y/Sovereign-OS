"""Safe, dependency-free vector-to-BMP renderer for workspace Paint illustrations."""
from __future__ import annotations

import hashlib
import os
import re
import struct
from pathlib import Path
from uuid import uuid4


MAX_WIDTH = 1000
MAX_HEIGHT = 750
MAX_SHAPES = 40
MAX_TEXT_CHARS = 64
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.bmp")


def _integer(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")
    return value


def _color(value, name):
    if not isinstance(value, str) or not _COLOR.fullmatch(value):
        raise ValueError(f"{name} must be a six-digit hexadecimal color.")
    return value.upper()


def _rgb(value):
    return tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))


# Compact 3x5 glyphs; no external fonts or dependencies.
_GLYPHS = {
"A":("010","101","111","101","101"),"B":("110","101","110","101","110"),
"C":("011","100","100","100","011"),"D":("110","101","101","101","110"),
"E":("111","100","110","100","111"),"F":("111","100","110","100","100"),
"G":("011","100","101","101","011"),"H":("101","101","111","101","101"),
"I":("111","010","010","010","111"),"J":("001","001","001","101","010"),
"K":("101","101","110","101","101"),"L":("100","100","100","100","111"),
"M":("101","111","111","101","101"),"N":("101","111","111","111","101"),
"O":("010","101","101","101","010"),"P":("110","101","110","100","100"),
"Q":("010","101","101","111","011"),"R":("110","101","110","101","101"),
"S":("011","100","010","001","110"),"T":("111","010","010","010","010"),
"U":("101","101","101","101","111"),"V":("101","101","101","101","010"),
"W":("101","101","111","111","101"),"X":("101","101","010","101","101"),
"Y":("101","101","010","010","010"),"Z":("111","001","010","100","111"),
"0":("111","101","101","101","111"),"1":("010","110","010","010","111"),
"2":("110","001","010","100","111"),"3":("110","001","010","001","110"),
"4":("101","101","111","001","001"),"5":("111","100","110","001","110"),
"6":("011","100","110","101","010"),"7":("111","001","010","010","010"),
"8":("010","101","010","101","010"),"9":("010","101","011","001","110"),
" ":("000","000","000","000","000"),".":("000","000","000","000","010"),
"-":("000","000","111","000","000"),"!":("010","010","010","000","010"),
":":("000","010","000","010","000"),"/":("001","001","010","100","100"),
}


def validate_drawing_spec(arguments):
    if not isinstance(arguments, dict) or set(arguments) != {
        "filename", "width", "height", "background", "shapes"
    }:
        raise ValueError("workspace.draw_illustration requires filename, width, height, background and shapes.")
    filename = arguments["filename"]
    if not isinstance(filename, str) or not _FILENAME.fullmatch(filename):
        raise ValueError("Illustration filename must be a simple .bmp filename.")
    width = _integer(arguments["width"], "width", 320, MAX_WIDTH)
    height = _integer(arguments["height"], "height", 240, MAX_HEIGHT)
    if width * height > 750_000:
        raise ValueError("Illustration canvas exceeds the safe pixel limit.")
    background = _color(arguments["background"], "background")
    shapes = arguments["shapes"]
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= MAX_SHAPES:
        raise ValueError(f"Illustration must contain 1 to {MAX_SHAPES} shapes.")
    normalized = []
    for index, shape in enumerate(shapes):
        if not isinstance(shape, dict) or not isinstance(shape.get("type"), str):
            raise ValueError(f"Shape {index + 1} must have a type.")
        kind = shape["type"]
        if kind == "line":
            if set(shape) - {"type", "x1", "y1", "x2", "y2", "color", "thickness"}:
                raise ValueError("Line shape contains unsupported fields.")
            item = {"type": kind}
            for key, bound in (("x1", width - 1), ("x2", width - 1), ("y1", height - 1), ("y2", height - 1)):
                item[key] = _integer(shape.get(key), key, 0, bound)
            item["color"] = _color(shape.get("color"), "line color")
            item["thickness"] = _integer(shape.get("thickness", 2), "line thickness", 1, 20)
        elif kind == "rect":
            if set(shape) - {"type", "x", "y", "width", "height", "fill", "stroke", "stroke_width"}:
                raise ValueError("Rectangle shape contains unsupported fields.")
            x = _integer(shape.get("x"), "rectangle x", 0, width - 1)
            y = _integer(shape.get("y"), "rectangle y", 0, height - 1)
            w = _integer(shape.get("width"), "rectangle width", 1, width)
            h = _integer(shape.get("height"), "rectangle height", 1, height)
            if x + w > width or y + h > height:
                raise ValueError("Rectangle extends outside the canvas.")
            if "fill" not in shape and "stroke" not in shape:
                raise ValueError("Rectangle needs a fill or stroke color.")
            item = {"type": kind, "x": x, "y": y, "width": w, "height": h}
            if "fill" in shape:
                item["fill"] = _color(shape["fill"], "rectangle fill")
            if "stroke" in shape:
                item["stroke"] = _color(shape["stroke"], "rectangle stroke")
            item["stroke_width"] = _integer(shape.get("stroke_width", 2), "stroke width", 1, 20)
        elif kind == "circle":
            if set(shape) - {"type", "cx", "cy", "radius", "fill", "stroke", "stroke_width"}:
                raise ValueError("Circle shape contains unsupported fields.")
            cx = _integer(shape.get("cx"), "circle cx", 0, width - 1)
            cy = _integer(shape.get("cy"), "circle cy", 0, height - 1)
            radius = _integer(shape.get("radius"), "circle radius", 1, min(width, height) // 2)
            if cx - radius < 0 or cy - radius < 0 or cx + radius >= width or cy + radius >= height:
                raise ValueError("Circle extends outside the canvas.")
            if "fill" not in shape and "stroke" not in shape:
                raise ValueError("Circle needs a fill or stroke color.")
            item = {"type": kind, "cx": cx, "cy": cy, "radius": radius}
            if "fill" in shape:
                item["fill"] = _color(shape["fill"], "circle fill")
            if "stroke" in shape:
                item["stroke"] = _color(shape["stroke"], "circle stroke")
            item["stroke_width"] = _integer(shape.get("stroke_width", 2), "stroke width", 1, 20)
        elif kind == "text":
            if set(shape) - {"type", "x", "y", "text", "color", "scale"}:
                raise ValueError("Text shape contains unsupported fields.")
            x = _integer(shape.get("x"), "text x", 0, width - 1)
            y = _integer(shape.get("y"), "text y", 0, height - 1)
            value = shape.get("text")
            if not isinstance(value, str) or not value or len(value) > MAX_TEXT_CHARS or any(ch.upper() not in _GLYPHS for ch in value):
                raise ValueError("Text must contain 1 to 64 supported ASCII characters.")
            value = value.upper()
            scale = _integer(shape.get("scale", 3), "text scale", 1, 8)
            if x + (len(value) * 4 - 1) * scale > width or y + 5 * scale > height:
                raise ValueError("Text extends outside the canvas.")
            item = {"type": kind, "x": x, "y": y, "text": value,
                    "color": _color(shape.get("color"), "text color"), "scale": scale}
        elif kind == "polygon":
            if set(shape) - {"type", "points", "fill", "stroke", "stroke_width"}:
                raise ValueError("Polygon shape contains unsupported fields.")
            points = shape.get("points")
            if not isinstance(points, list) or not 3 <= len(points) <= 12:
                raise ValueError("Polygon requires 3 to 12 points.")
            normalized_points = []
            for point in points:
                if not isinstance(point, list) or len(point) != 2:
                    raise ValueError("Each polygon point must be an [x, y] pair.")
                normalized_points.append([
                    _integer(point[0], "polygon x", 0, width - 1),
                    _integer(point[1], "polygon y", 0, height - 1),
                ])
            if "fill" not in shape and "stroke" not in shape:
                raise ValueError("Polygon needs a fill or stroke color.")
            item = {"type": kind, "points": normalized_points}
            if "fill" in shape:
                item["fill"] = _color(shape["fill"], "polygon fill")
            if "stroke" in shape:
                item["stroke"] = _color(shape["stroke"], "polygon stroke")
            item["stroke_width"] = _integer(shape.get("stroke_width", 2), "stroke width", 1, 20)
        else:
            raise ValueError("Supported drawing shapes are line, rect, circle, polygon and text.")
        normalized.append(item)
    return {
        "filename": filename, "width": width, "height": height,
        "background": background, "shapes": normalized,
    }



def create_pencil_sketch(root: Path, arguments: dict) -> dict:
    """Create a non-destructive pencil-style edge sketch from a workspace BMP."""
    if not isinstance(arguments, dict) or set(arguments) != {"path", "filename"}:
        raise ValueError("workspace.pencil_sketch requires path and filename.")
    relative = arguments["path"]
    filename = arguments["filename"]
    if (not isinstance(relative, str) or not re.fullmatch(
        r"paint/[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.bmp", relative
    )):
        raise ValueError("Source must be a BMP directly inside the workspace paint folder.")
    if not isinstance(filename, str) or not _FILENAME.fullmatch(filename):
        raise ValueError("Sketch filename must be a simple .bmp filename.")
    root = Path(root).resolve()
    folder_candidate = root / "paint"
    if folder_candidate.is_symlink():
        raise ValueError("The Paint folder cannot be a symbolic link.")
    if not folder_candidate.is_dir():
        raise FileNotFoundError("The workspace Paint folder does not exist.")
    folder = folder_candidate.resolve()
    folder.relative_to(root)
    source = folder / Path(relative).name
    if source.is_symlink() or not source.is_file():
        raise FileNotFoundError("The source image is not a regular workspace file.")
    source = source.resolve()
    source.relative_to(folder)
    data = source.read_bytes()
    if len(data) < 54 or len(data) > 12 * 1024 * 1024 or data[:2] != b"BM":
        raise ValueError("Source must be a valid BMP no larger than 12 MB.")
    try:
        declared_size = struct.unpack_from("<I", data, 2)[0]
        pixel_offset = struct.unpack_from("<I", data, 10)[0]
        dib_size = struct.unpack_from("<I", data, 14)[0]
        width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", data, 18)
    except struct.error as exc:
        raise ValueError("BMP header is incomplete.") from exc
    height = abs(signed_height)
    if (declared_size != len(data) or dib_size < 40 or pixel_offset < 54
        or width < 1 or width > MAX_WIDTH or height < 1 or height > MAX_HEIGHT
        or width * height > 750_000 or planes != 1 or bits != 24 or compression != 0):
        raise ValueError("Only bounded, uncompressed 24-bit BMP images are supported.")
    stride = (width * 3 + 3) & ~3
    if pixel_offset + stride * height > len(data):
        raise ValueError("BMP pixel data is truncated.")
    top_down = signed_height < 0
    gray = [[0] * width for _ in range(height)]
    for y in range(height):
        stored_y = y if top_down else height - 1 - y
        row = pixel_offset + stored_y * stride
        for x in range(width):
            b, g, r = data[row + x * 3:row + x * 3 + 3]
            gray[y][x] = (299 * r + 587 * g + 114 * b) // 1000
    pixels = bytearray()
    for y in range(height):
        row = bytearray()
        for x in range(width):
            center = gray[y][x]
            north = gray[y - 1][x] if y else center
            south = gray[y + 1][x] if y + 1 < height else center
            west = gray[y][x - 1] if x else center
            east = gray[y][x + 1] if x + 1 < width else center
            edge = abs(4 * center - north - south - east - west)
            pencil = max(0, 255 - min(255, edge * 2))
            row.extend((pencil, pencil, pencil))
        row.extend(b"\x00" * (stride - width * 3))
        pixels.extend(row)
    output_height = -height if top_down else height
    header = struct.pack("<2sIHHI", b"BM", 54 + len(pixels), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, output_height, 1, 24, 0,
                       len(pixels), 2835, 2835, 0, 0)
    result_data = header + info + pixels
    target = folder / filename
    if target.exists() or target.is_symlink():
        raise FileExistsError("Sketch output already exists; choose a new filename.")
    temporary = folder / ("." + filename + "." + uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(result_data)
            handle.flush()
            os.fsync(handle.fileno())
        # Re-check the destination immediately before the atomic no-overwrite link.
        if target.exists() or target.is_symlink():
            raise FileExistsError("Sketch output already exists; choose a new filename.")
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "tool": "workspace.pencil_sketch",
        "source_path": relative,
        "path": "paint/" + filename,
        "width": width, "height": height,
        "bytes": len(result_data),
        "sha256": hashlib.sha256(result_data).hexdigest(),
        "created": True, "format": "BMP",
        "style": "monochrome pencil edge sketch",
        "original_preserved": True,
    }


def render_workspace_illustration(root: Path, arguments: dict) -> dict:
    spec = validate_drawing_spec(arguments)
    root = Path(root).resolve()
    folder_candidate = root / "paint"
    if folder_candidate.is_symlink():
        raise ValueError("The Paint canvas folder cannot be a symbolic link.")
    folder_candidate.mkdir(parents=True, exist_ok=True)
    folder = folder_candidate.resolve()
    try:
        folder.relative_to(root)
    except ValueError as exc:
        raise ValueError("The Paint canvas folder escaped the active workspace.") from exc

    width, height = spec["width"], spec["height"]
    pixels = bytearray(width * height * 3)

    def put(x, y, color):
        if 0 <= x < width and 0 <= y < height:
            offset = (y * width + x) * 3
            pixels[offset:offset + 3] = bytes(color)

    def line(x0, y0, x1, y1, color, thickness=1):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        error = dx - dy
        radius = max(0, thickness // 2)
        while True:
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    put(x0 + ox, y0 + oy, color)
            if x0 == x1 and y0 == y1:
                break
            twice = 2 * error
            if twice > -dy:
                error -= dy
                x0 += sx
            if twice < dx:
                error += dx
                y0 += sy

    background = _rgb(spec["background"])
    for y in range(height):
        for x in range(width):
            put(x, y, background)

    for shape in spec["shapes"]:
        kind = shape["type"]
        if kind == "line":
            line(shape["x1"], shape["y1"], shape["x2"], shape["y2"],
                 _rgb(shape["color"]), shape["thickness"])
        elif kind == "rect":
            x, y = shape["x"], shape["y"]
            x2, y2 = x + shape["width"] - 1, y + shape["height"] - 1
            if "fill" in shape:
                for py in range(y, y2 + 1):
                    for px in range(x, x2 + 1):
                        put(px, py, _rgb(shape["fill"]))
            if "stroke" in shape:
                for offset in range(shape["stroke_width"]):
                    line(x + offset, y + offset, x2 - offset, y + offset, _rgb(shape["stroke"]))
                    line(x + offset, y2 - offset, x2 - offset, y2 - offset, _rgb(shape["stroke"]))
                    line(x + offset, y + offset, x + offset, y2 - offset, _rgb(shape["stroke"]))
                    line(x2 - offset, y + offset, x2 - offset, y2 - offset, _rgb(shape["stroke"]))
        elif kind == "circle":
            cx, cy, radius = shape["cx"], shape["cy"], shape["radius"]
            outer = radius * radius
            inner = max(0, radius - shape["stroke_width"]) ** 2
            for py in range(cy - radius, cy + radius + 1):
                for px in range(cx - radius, cx + radius + 1):
                    distance = (px - cx) ** 2 + (py - cy) ** 2
                    if "fill" in shape and distance <= outer:
                        put(px, py, _rgb(shape["fill"]))
                    if "stroke" in shape and inner <= distance <= outer:
                        put(px, py, _rgb(shape["stroke"]))
        elif kind == "text":
            color, scale = _rgb(shape["color"]), shape["scale"]
            for index, character in enumerate(shape["text"]):
                for gy, row in enumerate(_GLYPHS[character]):
                    for gx, bit in enumerate(row):
                        if bit == "1":
                            for oy in range(scale):
                                for ox in range(scale):
                                    put(shape["x"] + (index * 4 + gx) * scale + ox,
                                        shape["y"] + gy * scale + oy, color)
        elif kind == "polygon":
            points = shape["points"]
            if "fill" in shape:
                min_y = min(point[1] for point in points)
                max_y = max(point[1] for point in points)
                for py in range(min_y, max_y + 1):
                    intersections = []
                    for index, (x1, y1) in enumerate(points):
                        x2, y2 = points[(index + 1) % len(points)]
                        if y1 == y2 or py < min(y1, y2) or py >= max(y1, y2):
                            continue
                        intersections.append(int(x1 + (py - y1) * (x2 - x1) / (y2 - y1)))
                    intersections.sort()
                    for offset in range(0, len(intersections) - 1, 2):
                        for px in range(intersections[offset], intersections[offset + 1] + 1):
                            put(px, py, _rgb(shape["fill"]))
            if "stroke" in shape:
                for index, (x1, y1) in enumerate(points):
                    x2, y2 = points[(index + 1) % len(points)]
                    line(x1, y1, x2, y2, _rgb(shape["stroke"]), shape["stroke_width"])

    row_stride = (width * 3 + 3) & ~3
    bitmap = bytearray()
    for y in range(height - 1, -1, -1):
        row = bytearray()
        start = y * width * 3
        for x in range(width):
            red, green, blue = pixels[start + x * 3:start + x * 3 + 3]
            row.extend((blue, green, red))
        row.extend(b"\x00" * (row_stride - width * 3))
        bitmap.extend(row)
    file_size = 14 + 40 + len(bitmap)
    header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    info = struct.pack("<IIIHHIIIIII", 40, width, height, 1, 24, 0,
                       len(bitmap), 2835, 2835, 0, 0)
    data = header + info + bitmap

    target = folder / spec["filename"]
    if target.is_symlink() or target.exists():
        raise FileExistsError("That illustration already exists; choose a new filename to avoid overwriting.")
    temporary = folder / ("." + target.name + "." + uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        # Atomic hard-link creation is no-overwrite even when two workers race.
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "tool": "workspace.draw_illustration",
        "path": target.relative_to(root).as_posix(),
        "width": width, "height": height, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "created": True, "format": "BMP",
    }
