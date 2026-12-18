"""Shrink the pictures inside a PDF, leaving everything else in the file as it is."""
import io
import math
import struct
import zlib

from PIL import Image
from pypdf import PdfReader, PdfWriter, apply_configuration
from pypdf.generic import ContentStream, DictionaryObject, IndirectObject, NameObject, NumberObject

from doculoom.engine.kinds import Cancelled
from doculoom.engine.pages import open_pdf

MIN_SIDE = 8
MIN_PIXELS = 4000
RESIZE_BELOW = 0.8
SKIP_WITHIN = 5
MIN_GAIN = 0.95
PHOTO_COLOURS = 65536
SCAN_PIXELS = 100_000
MAX_FORM_DEPTH = 8
SCAN_BUDGET = 300_000
CANCEL_CHECK = 512
MAX_STREAM_BYTES = 2_000_000_000
MAX_PICTURE_BYTES = 300_000_000
MODES = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/CalRGB": "RGB", "/CalGray": "L"}
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _multiply(first, second):
    """Return the matrix that applies first and then second."""
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return (a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m)


def _numbers(operands):
    return tuple(float(value) for value in operands)


class _TooLarge(Exception):
    """A picture holds more decoded data than the engine reads."""


class _OverBudget(Exception):
    """A page asks for more work than the picture scan allows."""


class _Scan:
    """What the picture scan has found and the work it has left."""

    def __init__(self, cancelled):
        self.cancelled, self.left, self.steps = cancelled, SCAN_BUDGET, 0
        self.visited, self.active, self.seen = {}, set(), set()
        self.contexts, self.forms = set(), {}

    def new_page(self):
        self.left = SCAN_BUDGET

    def spend(self, depth):
        """Count one drawing command. Commands inside forms use up the budget; the page itself does not."""
        self.steps += 1
        if depth:
            self.left -= 1
            if self.left < 0:
                raise _OverBudget()
        if self.steps % CANCEL_CHECK == 0 and self.cancelled():
            raise Cancelled()


def _scan(owner, resources, contents, pdf, matrix, found, depth, state):
    """Record each image and the largest size in points it is drawn at, following form XObjects.

    found maps an object number to [image, width, height]. A page or form whose drawing commands
    were all read is added to state.contexts, and so are its picture dictionaries to state.visited.
    """
    xobjects = resources.get("/XObject") if resources else None
    if xobjects is None or contents is None:
        state.contexts.add(id(owner))
        return
    xobjects = xobjects.get_object()
    stack = []
    try:
        operations = ContentStream(contents, pdf).operations
    except Exception:
        return
    for operands, operator in operations:
        state.spend(depth)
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
                elif item.get("/Subtype") == "/Form":
                    _enter_form(reference, item, resources, pdf, matrix, found, depth, state)
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            continue
    state.visited[id(xobjects)] = xobjects
    state.contexts.add(id(owner))


def _enter_form(reference, item, resources, pdf, matrix, found, depth, state):
    """Scan a form drawn with the given matrix, unless it is being scanned or was scanned with that matrix."""
    key = reference.idnum if isinstance(reference, IndirectObject) else id(item)
    inner = _multiply(_numbers(item.get("/Matrix", IDENTITY)), matrix)
    memo = (key, tuple(round(value, 3) for value in inner))
    if depth >= MAX_FORM_DEPTH or key in state.active or memo in state.seen:
        return
    state.seen.add(memo)
    state.active.add(key)
    own = item.get("/Resources", resources)
    own = own.get_object() if own is not None else None
    if isinstance(reference, IndirectObject):
        state.forms[reference.idnum] = (item, own)
    try:
        _scan(item, own, item, pdf, inner, found, depth + 1, state)
    finally:
        state.active.discard(key)


def _walk(writer):
    """Yield every dictionary in the file, direct or indirect, with the number of each reference met on the way."""
    counts, nodes, walked = {}, [], set()
    for top in writer._objects:
        stack = [top]
        while stack:
            node = stack.pop()
            if isinstance(node, IndirectObject):
                counts[node.idnum] = counts.get(node.idnum, 0) + 1
            elif isinstance(node, (dict, list)) and id(node) in walked:
                continue
            elif isinstance(node, dict):
                walked.add(id(node))
                nodes.append(node)
                skip = "/Resources" if node.get("/Type") == "/Pages" else None
                stack.extend(value for key, value in dict.items(node) if key != skip)
            elif isinstance(node, list):
                walked.add(id(node))
                stack.extend(node)
    return nodes, counts


def _pictures_under(resources, unsafe, seen, depth=0):
    """Add every picture reachable through a resource dictionary, forms included, to unsafe."""
    resources = resources.get_object() if resources is not None else None
    xobjects = resources.get("/XObject") if resources is not None else None
    xobjects = xobjects.get_object() if xobjects is not None else None
    if not isinstance(xobjects, dict) or depth > MAX_FORM_DEPTH * 2:
        return
    for value in dict.values(xobjects):
        if not isinstance(value, IndirectObject) or value.idnum in seen:
            continue
        seen.add(value.idnum)
        item = value.get_object()
        if not isinstance(item, dict):
            continue
        if item.get("/Subtype") == "/Image":
            unsafe.add(value.idnum)
        elif item.get("/Subtype") == "/Form":
            inner = item.get("/Resources")
            _pictures_under(inner.get_object() if inner is not None else resources, unsafe, seen, depth + 1)


def _unsafe_pictures(writer, state, found):
    """Return the object numbers of pictures that are also used where the scan did not read the drawing.

    Those are pictures reachable from patterns, Type 3 fonts, forms or pages that were not read in full,
    and pictures or forms that are referenced from somewhere other than a resource dictionary that was read.
    """
    nodes, counts = _walk(writer)
    accounted = {}
    for xobjects in state.visited.values():
        for value in dict.values(xobjects):
            if isinstance(value, IndirectObject):
                accounted[value.idnum] = accounted.get(value.idnum, 0) + 1
    unsafe, seen = set(), set()
    for node in nodes:
        resources = node.get("/Resources")
        if resources is None and node.get("/Subtype") == "/Type3" and "/CharProcs" in node:
            return set(found), counts
        if resources is not None and id(node) not in state.contexts and node.get("/Type") != "/Pages":
            _pictures_under(resources.get_object(), unsafe, seen)
    for number, count in counts.items():
        if count != accounted.get(number, 0):
            if number in found:
                unsafe.add(number)
            elif number in state.forms:
                _pictures_under(state.forms[number][1], unsafe, seen)
    return unsafe, counts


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


def _plain_colour(item):
    """Return whether a JPEG's colour components are used as stored, which Pillow would not read the same way."""
    parameters = item.get("/DecodeParms")
    parameters = parameters.get_object() if parameters is not None else None
    for entry in parameters if isinstance(parameters, list) else [parameters]:
        entry = entry.get_object() if entry is not None else None
        if isinstance(entry, dict) and entry.get("/ColorTransform") is not None and int(entry["/ColorTransform"]) == 0:
            return True
    return False


def _from_jpeg(item, placed, dpi, quality):
    """Return (data, image, filter) for a smaller version of a JPEG picture, or None."""
    if _plain_colour(item):
        return None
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
    if width * height * len(mode) > MAX_PICTURE_BYTES:
        raise _TooLarge()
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


def _shrink(item, placed, dpi, quality, counts, writer):
    """Replace a picture with a smaller version when one is worth making.

    A picture whose dictionary cannot be understood is left as it is. Return False when it was too large to read.
    """
    try:
        _shrink_picture(item, placed, dpi, quality, counts, writer)
    except _TooLarge:
        return False
    except Exception:
        pass
    finally:
        if hasattr(item, "decoded_self"):
            item.decoded_self = None
    return True


def _own_mask(item, counts, writer):
    """Give the picture a mask of its own when it shares one, so that shrinking it leaves the others alone."""
    mask = item.raw_get("/SMask")
    if not isinstance(mask, IndirectObject):
        return False
    if counts.get(mask.idnum, 0) != 1:
        original = mask.get_object()
        copy = type(original)()
        copy._data = original._data
        for key, value in dict.items(original):
            copy[NameObject(key)] = value
        item[NameObject("/SMask")] = writer._add_object(copy)
    return True


def _shrink_picture(item, placed, dpi, quality, counts, writer):
    masked = "/SMask" in item
    if masked and not _own_mask(item, counts, writer):
        return
    if any(key in item for key in ("/Mask", "/Decode")) or item.get("/ImageMask"):
        return
    width, height = int(item["/Width"]), int(item["/Height"])
    if min(width, height) < MIN_SIDE or width * height < MIN_PIXELS or int(item.get("/BitsPerComponent", 8)) != 8:
        return
    mode, filters = _mode(item), _filters(item)
    if mode is None or getattr(item, "_data", None) is None:
        return
    if filters == ["/DCTDecode"]:
        result = _from_jpeg(item, placed, dpi, quality)
    elif filters in ([], ["/FlateDecode"]):
        result = _from_raw(item, mode, placed, dpi, quality)
    else:
        result = None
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


def shrink_pictures(src, out, dpi, quality, password="", on_page=None, cancelled=lambda: False, notes=None):
    """Write a copy of a PDF whose pictures are shrunk to dpi and re-encoded at the JPEG quality.

    Pictures that are small, masked, not 8-bit RGB or grey, or used where the page scan cannot
    follow are left alone, as is the rest of the file. notes, when given, collects remarks about them.
    """
    with apply_configuration(maximum_declared_stream_length=MAX_STREAM_BYTES,
                             zlib_maximum_output_length=MAX_PICTURE_BYTES + 1_000_000,
                             image_maximum_buffer_size=MAX_PICTURE_BYTES + 1_000_000):
        _shrink_pictures(src, out, dpi, quality, password, on_page, cancelled, notes)


def _user_unit(page):
    """Return the size of a unit of the page in points, 1 unless the page says otherwise."""
    try:
        unit = float(page.get("/UserUnit", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return unit if unit >= 0.01 else 1.0


def _shrink_pictures(src, out, dpi, quality, password, on_page, cancelled, notes):
    writer = PdfWriter(clone_from=open_pdf(src, password))
    pictures, state = [], _Scan(cancelled)
    for page in writer.pages:
        if cancelled():
            raise Cancelled()
        found = {}
        state.new_page()
        unit = _user_unit(page)
        try:
            _scan(page, page.get("/Resources"), page.get_contents(), writer, (unit, 0.0, 0.0, unit, 0.0, 0.0),
                  found, 0, state)
        except (_OverBudget, KeyError, ValueError, TypeError, AttributeError):
            pass
        pictures.append(found)
    sizes = {}
    for found in pictures:
        for number, (_, width, height) in found.items():
            old = sizes.get(number, (0, 0))
            sizes[number] = (max(old[0], width), max(old[1], height))
    unsafe, counts = _unsafe_pictures(writer, state, sizes) if sizes else (set(), {})
    done, too_large = set(), 0
    for number, found in enumerate(pictures, 1):
        for key, (item, _, _) in found.items():
            if cancelled():
                raise Cancelled()
            if key not in done and key not in unsafe:
                done.add(key)
                too_large += not _shrink(item, sizes[key], dpi, quality, counts, writer)
        if on_page:
            on_page(number)
    if too_large and notes is not None:
        notes.append(f"{too_large} picture(s) over {MAX_PICTURE_BYTES // 1_000_000} MB were left as they are")
    for page in writer.pages:
        try:
            page.compress_content_streams(level=9)
        except Exception:
            continue
    writer.compress_identical_objects(remove_unreferenced=True)
    with open(out, "wb") as handle:
        writer.write(handle)
