"""Find the tables drawn with lines on the picture of a page, with their merged cells."""
from dataclasses import dataclass

import cv2
import numpy as np

WINDOW = 51
LEAST_SHADE = 5
MOST_SHADE = 10
PALE = 10
GRAIN = 2.5
TILES = 6
ROUGH_PART = 90
PASSES = 3
SMALLEST_SHIFT = 2
COARSE = 16
LINE_REACH = 3
FOLLOW = 121
HALF_LINE = 3
BARE_PART = 25
DRAWN = 0.9
EDGE = 18
PIECE = 0.6
LEAST_ROW = 0.15
WIDE_ROW = 0.2
FULL = 0.95
WALL = 20
WALL_SHARE = 0.4
MOST_PARTED = 0.25
MARGIN = 120
INK_SHADE = 25
THICKEST = 15
HALO = 5
BLEED = 3
MOST_OVER = 0.4
DOT_GAP = 0.2


@dataclass
class Table:
    """A ruled table: its box, column edges and row edges in pixels, and its cells.

    Each cell is (row, column, rows covered, columns covered). The lines are a mask of the box.
    """

    box: tuple
    columns: list
    rows: list
    cells: list
    lines: np.ndarray


def _bar(width, height):
    return np.ones((height, width), np.uint8)


def _grain(shade):
    """Return the usual shade of the paper in the grainier parts of a page."""
    return float(np.percentile([np.median(tile) for band in np.array_split(shade[::4, ::4], TILES)
                                for tile in np.array_split(band, TILES, 1)], ROUGH_PART))


def _lines(grey):
    """Return masks of the thin level and upright lines of a page: the clear ones, then these with the pale ones."""
    height, width = grey.shape
    thick = max(width // 120, 4)
    shapes = ((_bar(5, 1), _bar(max(width // 40, 8), 1), _bar(1, thick)),
              (_bar(1, 5), _bar(1, max(height // 70, 8)), _bar(thick, 1)))
    shades = [cv2.morphologyEx(grey, cv2.MORPH_BLACKHAT, solid) for _, _, solid in shapes]
    grain = [_grain(shade) for shade in shades]
    dark = cv2.adaptiveThreshold(grey, 1, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, WINDOW,
                                 min(LEAST_SHADE + grain[0], MOST_SHADE))
    clear, every = [], []
    for (gap, length, solid), shade, rough in zip(shapes, shades, grain):
        for masks, ink in ((clear, dark), (every, dark | (shade >= max(PALE, GRAIN * rough)))):
            mask = cv2.morphologyEx(cv2.morphologyEx(ink, cv2.MORPH_CLOSE, gap), cv2.MORPH_OPEN, length)
            filled = cv2.dilate(cv2.morphologyEx(mask, cv2.MORPH_OPEN, solid), _bar(3, 3))
            masks.append(mask & ~filled)
    return clear, every


def _terms(u, v):
    return np.stack([v, v ** 2, v ** 3, v ** 4, u * v, u * v ** 2, u * v ** 3, u * v ** 4], -1)


def _drift(mask, least):
    """Return how far each point's upright line strays sideways from its middle, in pixels, or None without lines."""
    height, width = mask.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, _bar(1, 3)))
    pieces = []
    for index in range(1, count):
        x, y, w, h, _ = stats[index]
        if h < least or w > h * 0.15 + 12:
            continue
        ys, xs = np.nonzero(labels[y:y + h, x:x + w] == index)
        step = max(len(ys) // 200, 1)
        u, v = (xs[::step] + x) / width - 0.5, (ys[::step] + y) / height - 0.5
        terms = _terms(u, v)
        pieces.append((terms - terms.mean(0), u - u.mean()))
    if not pieces:
        return None
    for _ in range(3):
        terms, shifts = np.vstack([piece[0] for piece in pieces]), np.concatenate([piece[1] for piece in pieces])
        fit = np.linalg.solve(terms.T @ terms + 1e-6 * len(shifts) * np.eye(terms.shape[1]), terms.T @ shifts)
        misses = np.array([np.abs(own @ fit - shift).mean() for own, shift in pieces])
        close = misses <= max(3 * np.median(misses), 1.5 / width)
        if close.all():
            break
        pieces = [piece for piece, keep in zip(pieces, close) if keep]
    small = (max(width // COARSE, 2), max(height // COARSE, 2))
    u, v = np.meshgrid((np.arange(small[0]) + 0.5) / small[0] - 0.5, (np.arange(small[1]) + 0.5) / small[1] - 0.5)
    return cv2.resize((_terms(u, v) @ fit * width).astype(np.float32), (width, height), interpolation=cv2.INTER_CUBIC)


def _warp(picture, xs, ys, method=cv2.INTER_CUBIC):
    return cv2.remap(picture, xs, ys, method, borderMode=cv2.BORDER_REPLICATE)


def _square_up(grey):
    """Return the source x and y of each point of the page with its ruled lines made straight, level, and upright.

    Return None when they already are, or when there are none.
    """
    height, width = grey.shape
    xs, ys = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    source_x, source_y = xs, ys
    for _ in range(PASSES):
        page = grey if source_x is xs else _warp(grey, source_x, source_y, cv2.INTER_LINEAR)
        across, down = _lines(page)[0]
        sideways, upward = _drift(down, height // 40), _drift(across.T, width // 12)
        if sideways is None or upward is None:
            break
        upward = upward.T
        if max(np.abs(sideways).max(), np.abs(upward).max()) < SMALLEST_SHIFT:
            break
        moved_x, moved_y = xs + sideways, ys + upward
        source_x, source_y = (_warp(source, moved_x, moved_y, cv2.INTER_LINEAR) for source in (source_x, source_y))
    return None if source_x is xs else (source_x, source_y)


def _large_parts(across, down):
    """Return the labels of the joined-up lines, and the (label, x, y, width, height) of the parts of a table's size."""
    height, width = across.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(across | down, _bar(7, 7)))
    return labels, [(index, *map(int, part[:4])) for index, part in enumerate(stats)
                    if index and part[2] >= width * 0.2 and part[3] >= height * 0.02]


def _edges(profile, least, reach):
    """Return the places where the line points within reach add up to at least this many."""
    profile, window, found = profile.copy(), np.ones(2 * reach + 1), []
    while (near := np.convolve(profile, window, "same")).max() >= least:
        start = max(int(near.argmax()) - reach, 0)
        points = profile[start:start + 2 * reach + 1]
        place = start + round(float((points * np.arange(len(points))).sum() / points.sum()))
        found.append(place)
        profile[max(place - 2 * reach, 0):place + 2 * reach + 1] = 0
    return sorted(found)


def _long_rows(level, wave):
    """Return how many level lines cross at least half of a mask."""
    long = cv2.dilate(level.astype(np.uint8), _bar(1, 2 * wave + 1)).mean(1) >= 0.5
    return int((np.diff(long.astype(int), prepend=0) == 1).sum())


def _long_pieces(lines, places):
    """Return the level lines without the pieces about as short as a word, between each two places across the page."""
    kept = np.zeros_like(lines)
    for left, right in zip(places, places[1:]):
        _, labels, stats, _ = cv2.connectedComponentsWithStats(lines[:, left:right].astype(np.uint8))
        long = stats[:, cv2.CC_STAT_WIDTH] >= min(lines.shape[1] // 8, PIECE * (right - left))
        long[0] = False
        kept[:, left:right] = long[labels]
    return kept


def _walled(lines, upright, columns, reach):
    """Return the level lines without those between two columns that have no upright line on both sides there."""
    walls = [cv2.blur(upright[:, max(place - reach, 0):place + reach + 1].any(1).astype(np.float32)[:, None],
                      (1, 2 * WALL + 1)) >= WALL_SHARE for place in columns]
    kept = np.zeros_like(lines)
    for left, right, start, end in zip(columns, columns[1:], walls, walls[1:]):
        kept[:, left:right] = lines[:, left:right] & start & end
    return kept


def _between(lines, places, reach):
    """Return the level lines drawn along nearly the whole way from one of the places across the page to the next."""
    wide = cv2.dilate(lines.astype(np.uint8), _bar(1, 2 * reach + 1))
    kept = np.zeros_like(lines)
    for left, right in zip(places, places[1:]):
        edge = min(EDGE, (right - left) // 6)
        kept[:, left:right] = lines[:, left:right] & (wide[:, left + edge:right - edge].mean(1) >= DRAWN)[:, None]
    return kept


def _drawn(strip, axis):
    """Return the share of a strip that a line runs along."""
    return strip.any(axis).mean() if strip.size else 1.0


def _cells(solid, walls, level, upright, rows, columns, wave, reach):
    """Return the (row, column, rows covered, columns covered) of the cells that the drawn lines enclose.

    Two places share a cell where no whole line parts them. Where that gives a shape other than a rectangle, they are
    parted again at the most nearly whole lines. Return no cells when many of them are parted that way.
    """
    size = len(rows) - 1, len(columns) - 1
    joins = []
    for r, (top, bottom) in enumerate(zip(rows, rows[1:])):
        for c, (left, right) in enumerate(zip(columns, columns[1:])):
            y, x = max((bottom - top) // 6, 1), max((right - left) // 6, 1)
            side = np.s_[top + y:bottom - y, max(right - reach, 0):right + reach + 1]
            under = np.s_[max(bottom - wave, 0):bottom + wave + 1, left + x:right - x]
            if c + 1 < size[1] and _drawn(walls[side], 1) < 0.5:
                joins.append((_drawn(upright[side], 1), (r, c), (r, c + 1)))
            if r + 1 < size[0] and _drawn(solid[under], 0) < 0.5:
                joins.append((_drawn(level[under], 0), (r, c), (r + 1, c)))
    unparted = len(joins)
    while True:
        owner = np.arange(size[0] * size[1]).reshape(size)
        for _, first, second in joins:
            owner[owner == owner[second]] = owner[first]
        cells = []
        for value in np.unique(owner):
            rs, cs = np.nonzero(owner == value)
            down, across = int(np.ptp(rs)) + 1, int(np.ptp(cs)) + 1
            if len(rs) < down * across:
                joins.remove(max(join for join in joins if owner[join[1]] == value))
                break
            cells.append((int(rs.min()), int(cs.min()), down, across))
        else:
            borders = size[0] * (size[1] - 1) + size[1] * (size[0] - 1) - len(joins)
            return sorted(cells) if unparted - len(joins) <= MOST_PARTED * borders else []


def _along(lines, places, reach):
    """Return a mask of narrow bands that follow the level lines near the given rows."""
    band = np.zeros(lines.shape, bool)
    around = cv2.dilate(lines.astype(np.uint8), _bar(9, 3)) > 0
    for place in places:
        start = max(place - reach - LINE_REACH, 0)
        rows = np.arange(start, min(place + reach + LINE_REACH + 1, len(lines)))[:, None]
        cover = cv2.blur(lines[rows[:, 0]].astype(np.float32), (FOLLOW, 1)) - 0.02 * np.abs(rows - place)
        best = cover >= cover.max(0) - 0.05
        middle = cv2.blur(((best * rows).sum(0) / best.sum(0))[None].astype(np.float32), (FOLLOW // 2 + 1, 1))
        thick = lines[rows[:, 0]].sum(0)
        half = max(HALF_LINE, np.percentile(thick[thick > 0], BARE_PART) / 2 + 0.5) if thick.any() else HALF_LINE
        band[rows[:, 0]] |= np.abs(rows - middle) <= half
    return band & around


def _closed(places, lines, across, reach, margin):
    """Return the places with the ends of the lines that cross them added, where these lie further out than the margin.

    An end counts when at least two of the lines, which run past the given places across, reach it.
    """
    spans = [np.flatnonzero(lines[:, max(place - reach, 0):place + reach + 1].any(1)) for place in across]
    starts, stops = (sorted(int(span[end]) for span in spans if len(span)) for end in (0, -1))
    if len(starts) < 2:
        return places
    first, last = starts[1], stops[-2]
    return [first] * (places[0] - first > margin) + places + [last] * (last - places[-1] > margin)


def _crossing(ink, lines, columns, reach):
    """Return the ink of a table that crosses its level lines: the upright strokes longer than the lines are thick."""
    level = lines.copy()
    for place in columns:
        level[:, max(place - reach, 0):place + reach + 1] = False
    drawn = np.count_nonzero(ink[level])
    for height in range(2, THICKEST):
        strokes = cv2.morphologyEx(ink, cv2.MORPH_OPEN, _bar(1, height)) > 0
        if np.count_nonzero(strokes & level) <= (1 - BARE_PART / 100) * drawn:
            break
    return cv2.morphologyEx(ink, cv2.MORPH_OPEN, _bar(1, height + 2)).astype(bool) & level


def _rough_edges(ink, lines):
    """Return the pieces of ink that lie against the lines and reach no more than BLEED pixels out of them."""
    drawn = lines.astype(np.uint8)
    count, pieces = cv2.connectedComponents(ink.astype(np.uint8))
    rough = np.zeros(count, bool)
    rough[pieces[cv2.dilate(drawn, _bar(3, 3)) > 0]] = True
    rough[pieces[cv2.dilate(drawn, _bar(2 * BLEED + 1, 2 * BLEED + 1)) == 0]] = False
    rough[0] = False
    return rough[pieces]


def _usual_height(stats):
    """Return the height of the piece of ink that half of all the ink lies in or below, by height."""
    order = stats[np.argsort(stats[:, cv2.CC_STAT_HEIGHT])]
    share = np.cumsum(order[:, cv2.CC_STAT_AREA])
    return order[np.searchsorted(share, share[-1] / 2), cv2.CC_STAT_HEIGHT] if len(order) else 0


def _owners(ink, places):
    """Return which cell each pixel of a table belongs to, given the number of the cell it lies in.

    A piece of ink that reaches a little into another cell belongs to the cell that holds most of it. A dot close above
    a letter of the cell below belongs to that cell.
    """
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    edges = ink & (cv2.dilate(places.astype(np.float32), _bar(3, 3)) != places)
    homes = np.zeros(places.shape, np.float32)
    usual = _usual_height(stats[1:])
    most, gap = MOST_OVER * usual, int(DOT_GAP * usual)
    for number in np.unique(labels[edges]):
        x, y, w, h = stats[number, :4]
        box = np.s_[y:y + h, x:x + w]
        piece, inside = labels[box] == number, places[box]
        cells, sizes = np.unique(inside[piece], return_counts=True)
        home = cells[sizes.argmax()]
        if home and len(cells) > 1 and (piece & (inside != home)).any(1).sum() <= most:
            homes[box][piece] = home
    below = cv2.dilate(places.astype(np.float32), _bar(1, 2 * int(most) + 1)) != places
    for number in np.setdiff1d(labels[below & ink], labels[edges]):
        x, y, w, h = stats[number, :4]
        under = np.s_[y + h:y + h + gap, x:x + w]
        near = np.flatnonzero(ink[under].any(1))
        if h <= most and len(near) and not ink[max(y - near[0] - 1, 0):y, x:x + w].any():
            homes[y:y + h, x:x + w][labels[y:y + h, x:x + w] == number] = places[under][near[0]].max()
    around = cv2.dilate(homes, _bar(HALO, HALO))
    return np.where((around > 0) & ((homes > 0) | ~ink), np.where(homes > 0, homes, around), places).astype(int)


def bare_lines(grey, table):
    """Return the ink in the box of a table, and a mask of its lines without the strokes that cross them."""
    ink = cv2.adaptiveThreshold(grey, 1, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, WINDOW, INK_SHADE)
    columns = [column - table.box[0] for column in table.columns]
    lines = table.lines & ~_crossing(ink, table.lines, columns, HALF_LINE + LINE_REACH)
    return ink, lines | _rough_edges((ink > 0) & ~lines, table.lines)


def cell_pictures(picture, table):
    """Return the picture of each cell of a table, without the lines.

    A letter that crosses a line is whole in the cell that holds most of it, and is wiped from the other one.
    """
    left, top, right, bottom = table.box
    part = picture[top:bottom, left:right].copy()
    grey = cv2.cvtColor(part, cv2.COLOR_RGB2GRAY) if part.ndim == 3 else part
    ink, lines = bare_lines(grey, table)
    columns = [column - left for column in table.columns]
    part[lines] = 255
    places = np.zeros(ink.shape, int)
    spots = [np.s_[table.rows[r] - top:table.rows[r + down] - top, columns[c]:columns[c + across]]
             for r, c, down, across in table.cells]
    for number, spot in enumerate(spots, 1):
        places[spot] = number
    owners = _owners((ink > 0) & ~lines, places)
    pictures = []
    for number, (level, upright) in enumerate(spots, 1):
        own = np.flatnonzero((owners[:, upright] == number).any(1))
        spot = np.s_[min([level.start, *own[:1]]):max([level.stop, *own[-1:] + 1]), upright]
        cell = part[spot].copy()
        cell[owners[spot] != number] = np.median(part[level, upright], axis=(0, 1))
        pictures.append(cell)
    return pictures


def _left_over(clear, tables, wave):
    """Return whether clear ruled rows lie outside the tables."""
    labels, parts = _large_parts(*clear)
    for index, x, y, w, h in parts:
        part = np.s_[y:y + h, x:x + w]
        if (h > len(labels) * 0.05 and not any(table.box[1] < y + h and y < table.box[3] for table in tables)
                and _long_rows((clear[0][part] > 0) & (labels[part] == index), wave) > 3):
            return True
    return False


def ruled_tables(grey):
    """Return each table whose drawn lines are straight, from top to bottom, and whether other ruled rows were left."""
    height, width = grey.shape
    clear, every = _lines(grey)
    labels, parts = _large_parts(*every)
    reach = max(width // 400, 2)
    wave = 2 * reach
    tall = _bar(1, max(height // 30, 12))
    margin = height // MARGIN
    tables, missed = [], False
    for index, x, y, w, h in parts:
        own = labels[y:y + h, x:x + w] == index
        (sure_level, sure_upright), (level, upright) = (
            [(mask[y:y + h, x:x + w] > 0) & own for mask in masks] for masks in (clear, every))
        long = cv2.morphologyEx(sure_upright.astype(np.uint8), cv2.MORPH_OPEN, tall)
        columns = _edges(long.sum(0).astype(float), max(h * 0.06, height // 30), reach)
        solid = _between(level, columns, wave)
        sure = _walled(_long_pieces(sure_level, columns), upright, columns, reach)
        strong = (_between(sure, columns, wave)
                  | _between(solid, [columns[0], columns[-1]] if columns else [], wave))
        rows = _edges(strong.sum(1).astype(float), w * LEAST_ROW, wave)
        rows = [row for row in rows if solid[max(row - wave, 0):row + wave + 1].any(0).mean() >= WIDE_ROW]
        cells = []
        if len(rows) > 2 and len(columns) > 2:
            columns = _closed(columns, _long_pieces(sure_level, [0, w]).T, rows, wave, margin)
            rows = _closed(rows, long, columns, reach, margin)
            solid = _between(level, columns, wave)
            walls = _between(upright.T, rows, reach).T
            cells = _cells(solid, walls, level, upright, rows, columns, wave, reach)
        if len(cells) >= 4:
            left, top = max(columns[0] - margin, 0), max(rows[0] - margin, 0)
            right, bottom = min(columns[-1] + margin, w), min(rows[-1] + margin, h)
            lines = _along(solid, rows, wave) | _along(walls.T, columns, reach).T
            tables.append(Table((x + left, y + top, x + right, y + bottom), [x + column for column in columns],
                                [y + row for row in rows], cells, lines[top:bottom, left:right]))
        elif h > height * 0.05:
            full = [sure_upright[:, max(place - reach, 0):place + reach + 1].any(1).mean() >= FULL for place in columns]
            missed |= sum(full) > 2
    return sorted(tables, key=lambda table: table.box[1]), missed or _left_over(clear, tables, wave)


def straight_tables(grey):
    """Return the tables of a page, whether a table may have been missed, and a function that straightens a picture.

    The function makes a picture of the page match the tables. It is None when the page has no table or its lines are
    already straight.
    """
    half = cv2.resize(grey, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    if not _large_parts(*_lines(half)[0])[1]:
        return [], False, None
    source = _square_up(half)
    if source is None:
        return *ruled_tables(grey), None
    source = [cv2.resize(part, grey.shape[::-1], interpolation=cv2.INTER_LINEAR) * 2 + 0.5 for part in source]
    tables, left_over = ruled_tables(_warp(grey, *source, cv2.INTER_LINEAR))
    return tables, left_over, (lambda picture: _warp(picture, *source)) if tables else None
