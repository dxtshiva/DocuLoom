"""Draw the DocuLoom icon and write assets/icon.ico."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from doculoom import palette  # noqa: E402

SIZE = 1024
UNIT = SIZE / 96
SIZES = [16, 24, 32, 48, 64, 128, 256]


def scaled(*values):
    return [v * UNIT for v in values]


def sheet(box, fill, angle, pivot):
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(scaled(*box), radius=3 * UNIT, fill=fill)
    return layer.rotate(angle, center=tuple(scaled(*pivot)), resample=Image.BICUBIC)


def draw():
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).rounded_rectangle(scaled(8, 8, 88, 88), radius=16 * UNIT, fill=palette.TEAL)
    canvas.alpha_composite(sheet((22, 18, 56, 64), palette.TEAL_LIGHT, 10, (39, 41)))
    canvas.alpha_composite(sheet((40, 30, 74, 76), palette.WHITE, -8, (57, 53)))
    points = [tuple(scaled(x, y)) for x, y in ((30, 34), (52, 44), (36, 54), (62, 62), (46, 72))]
    pen = ImageDraw.Draw(canvas)
    pen.line(points, fill=palette.CORAL, width=round(4 * UNIT), joint="curve")
    for x, y in points:
        radius = 2 * UNIT
        pen.ellipse((x - radius, y - radius, x + radius, y + radius), fill=palette.CORAL)
    return canvas


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
    draw().save(out, sizes=[(s, s) for s in SIZES])
    print(out)
