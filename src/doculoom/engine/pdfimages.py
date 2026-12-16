"""Shrink the pictures inside a PDF, leaving everything else in the file as it is."""
import io
import math
import struct
import zlib

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream, NameObject, NumberObject

from doculoom.engine.kinds import Cancelled
from doculoom.engine.pages import open_pdf

MIN_SIDE = 8
MIN_PIXELS = 4000
RESIZE_BELOW = 0.8
SKIP_WITHIN = 5
MIN_GAIN = 0.95
PHOTO_COLOURS = 4096
SCAN_PIXELS = 100_000
MAX_FORM_DEPTH = 4
MODES = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/CalRGB": "RGB", "/CalGray": "L"}
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _multiply(first, second):
    """Return the matrix that applies first and then second."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m)


def _numbers(operands):
    return tuple(float(value) for value in operands)


def _scan(resources, contents, pdf, matrix, found, depth):
    """Record each image and the largest size in points it is drawn at, following form XObjects.

    found maps an object number to [image, width, height].
    """
    xobjects = resources.get("/XObject") if resources else None
    if xobjects is None or contents is None:
        return
    xobjects = xobjects.get_object()
    stack = []
    try:
        operations = ContentStream(contents, pdf).operations
    except Exception:
        return
    for operands, operator in operations:
        try:
            if operator == b"q":
                stack.append(matrix)
            elif operator == b"Q" and stack:
                matrix = stack.pop()
            elif operator == b"cm":
                matrix = _multiply(_numbers(operands), matrix)
            elif operator == b"Do":
                reference = xobjects.raw_get(operands[0])
                item = reference.get_object()
                if item.get("/Subtype") == "/Image":
                    size = (math.hypot(matrix[0], matrix[1]), math.hypot(matrix[2], matrix[3]))
                    entry = found.setdefault(reference.idnum, [item, 0, 0])
                    entry[1], entry[2] = max(entry[1], size[0]), max(entry[2], size[1])
                elif item.get("/Subtype") == "/Form" and depth < MAX_FORM_DEPTH:
                    inner = _multiply(_numbers(item.get("/Matrix", IDENTITY)), matrix)
                    _scan(item.get("/Resources", resources), item, pdf, inner, found, depth + 1)
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            continue


def _jpeg_quality(data):
    """Estimate the quality of a JPEG on the usual 1-100 scale from its first quantisation table."""
    i = 2
    while i + 4 < len(data) and data[i] == 0xFF:
        marker, length = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xDB:
            first = data[i + 5] if data[i + 4] >> 4 == 0 else struct.unpack(">H", data[i + 5:i + 7])[0]
            scale = first / 16 * 100
            return round(100 - scale / 2) if scale <= 100 else round(5000 / scale)
        if marker == 0xDA:
            break
        i += 2 + length
    return 100


def _filters(item):
    filters = item.get("/Filter")
    if filters is None:
        return []
    return [str(name) for name in (filters if isinstance(filters, list) else [filters])]


def _mode(item):
    """Return the Pillow mode of an 8-bit RGB or grey image, or None for any other kind."""
    space = item.get("/ColorSpace")
    space = space.get_object() if space is not None else None
    if isinstance(space, list) and space and space[0] == "/ICCBased":
        space = {1: "/DeviceGray", 3: "/DeviceRGB"}.get(int(space[1].get_object().get("/N", 0)))
    elif isinstance(space, list) and space:
        space = space[0]
    return MODES.get(str(space))


def _scale(item, placed, dpi):
    """Return the factor that brings the picture to dpi at its largest placement, at most 1."""
    width, height = int(item["/Width"]), int(item["/Height"])
    current = min(width / (placed[0] / 72), height / (placed[1] / 72))
    return min(dpi / current, 1.0)


def _resized(image, scale):
    if scale >= RESIZE_BELOW:
        return image
    if image.mode in ("P", "1"):
        image = image.convert("RGB")
    size = (max(round(image.width * scale), 1), max(round(image.height * scale), 1))
    return image.resize(size, Image.LANCZOS)


def _encode_jpeg(image, quality):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality, optimize=True, subsampling="4:2:0" if image.mode == "RGB" else 0)
    return out.getvalue()


def _store(item, data, image, kind):
    item._data = data
    item[NameObject("/Width")] = NumberObject(image.width)
    item[NameObject("/Height")] = NumberObject(image.height)
    item[NameObject("/Filter")] = NameObject(kind)
    item[NameObject("/BitsPerComponent")] = NumberObject(8)
    item[NameObject("/Length")] = NumberObject(len(data))
    item.pop("/DecodeParms", None)


def _from_jpeg(item, placed, dpi, quality):
    """Return (data, image, filter) for a smaller version of a JPEG picture, or None."""
    scale = _scale(item, placed, dpi)
    if scale >= RESIZE_BELOW and _jpeg_quality(item._data) <= quality + SKIP_WITHIN:
        return None
    with Image.open(io.BytesIO(item._data)) as source:
        if source.mode not in ("RGB", "L"):
            return None
        image = _resized(source, scale)
        data = _encode_jpeg(image, quality)
    return (data, image, "/DCTDecode") if len(data) < MIN_GAIN * len(item._data) else None


def _from_raw(item, mode, placed, dpi, quality):
    """Return (data, image, filter) for a smaller version of an uncompressed or Flate picture, or None."""
    width, height = int(item["/Width"]), int(item["/Height"])
    raw = item.get_data()
    if len(raw) != width * height * len(mode):
        return None
    image = Image.frombytes(mode, (width, height), raw)
    photo = mode == "L" and width * height >= SCAN_PIXELS or image.getcolors(PHOTO_COLOURS) is None
    image = _resized(image, _scale(item, placed, dpi))
    if photo:
        data, kind = _encode_jpeg(image, quality), "/DCTDecode"
    else:
        data, kind = zlib.compress(image.tobytes(), 9), "/FlateDecode"
    return (data, image, kind) if len(data) < MIN_GAIN * len(item._data) else None


def _shrink_mask(item, width, height):
    """Resize a soft mask to the new size of its picture."""
    mask = item["/SMask"].get_object()
    if (mask.get("/Subtype") != "/Image" or _mode(mask) != "L" or _filters(mask) not in ([], ["/FlateDecode"])
            or any(key in mask for key in ("/Matte", "/Decode", "/SMask", "/Mask"))
            or int(mask.get("/BitsPerComponent", 8)) != 8):
        return False
    old = (int(mask["/Width"]), int(mask["/Height"]))
    if len(mask.get_data()) != old[0] * old[1]:
        return False
    new = (max(round(old[0] * width / int(item["/Width"])), 1), max(round(old[1] * height / int(item["/Height"])), 1))
    image = Image.frombytes("L", old, mask.get_data()).resize(new, Image.LANCZOS)
    _store(mask, zlib.compress(image.tobytes(), 9), image, "/FlateDecode")
    return True


def _shrink(item, placed, dpi, quality):
    """Replace a picture with a smaller version when one is worth making."""
    masked = "/SMask" in item
    if any(key in item for key in ("/Mask", "/Decode")) or item.get("/ImageMask"):
        return
    width, height = int(item["/Width"]), int(item["/Height"])
    if min(width, height) < MIN_SIDE or width * height < MIN_PIXELS or int(item.get("/BitsPerComponent", 8)) != 8:
        return
    mode, filters = _mode(item), _filters(item)
    if mode is None or getattr(item, "_data", None) is None:
        return
    try:
        if filters == ["/DCTDecode"]:
            result = _from_jpeg(item, placed, dpi, quality)
        elif filters in ([], ["/FlateDecode"]):
            result = _from_raw(item, mode, placed, dpi, quality)
        else:
            result = None
    except Exception:
        return
    if not result:
        return
    data, image, kind = result
    if masked:
        old = (int(item["/Width"]), int(item["/Height"]))
        if image.size != old and not _shrink_mask(item, *image.size):
            return
    _store(item, data, image, kind)


def font_bytes(path):
    """Return the bytes of the font files used by the pages of a PDF."""
    reader = PdfReader(path)
    seen, total = set(), 0
    for page in reader.pages:
        fonts = (page.get("/Resources") or {}).get("/Font")
        for reference in (fonts.get_object().values() if fonts else []):
            font = reference.get_object()
            descendants = font.get("/DescendantFonts")
            for face in (descendants.get_object() if descendants else [font]):
                descriptor = face.get_object().get("/FontDescriptor")
                for key in ("/FontFile", "/FontFile2", "/FontFile3"):
                    file = descriptor.get_object().get(key) if descriptor else None
                    if file is not None and file.idnum not in seen:
                        seen.add(file.idnum)
                        total += len(file.get_object()._data)
    return total


def shrink_pictures(src, out, dpi, quality, password="", on_page=None, cancelled=lambda: False):
    """Write a copy of a PDF whose pictures are shrunk to dpi and re-encoded at the JPEG quality.

    Pictures that are small, masked, or not 8-bit RGB or grey are left alone, as is the rest of the file.
    """
    writer = PdfWriter(clone_from=open_pdf(src, password))
    pictures, done = [], set()
    for page in writer.pages:
        if cancelled():
            raise Cancelled()
        found = {}
        _scan(page.get("/Resources"), page.get_contents(), writer, IDENTITY, found, 0)
        pictures.append(found)
    sizes = {}
    for found in pictures:
        for number, (_, width, height) in found.items():
            old = sizes.get(number, (0, 0))
            sizes[number] = (max(old[0], width), max(old[1], height))
    for number, found in enumerate(pictures, 1):
        for key, (item, _, _) in found.items():
            if cancelled():
                raise Cancelled()
            if key not in done:
                done.add(key)
                _shrink(item, sizes[key], dpi, quality)
        if on_page:
            on_page(number)
    for page in writer.pages:
        page.compress_content_streams(level=9)
    writer.compress_identical_objects(remove_unreferenced=True)
    with open(out, "wb") as handle:
        writer.write(handle)
