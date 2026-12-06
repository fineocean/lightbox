"""Row math for the mosaic and the grid."""

from .constants import GRID_PX, MOSAIC_GAP, MOSAIC_ROW_PX


def grid_columns(width, target=GRID_PX, gap=MOSAIC_GAP):
    """How many square tiles fit a row when they should be about `target` wide."""
    return max(1, round((width + gap) / (target + gap)))


def grid(paths, width, cols=None, gap=MOSAIC_GAP):
    """Square tiles, `cols` per row (None: as many as land closest to GRID_PX
    wide). Same shape as justify()'s rows; a short last row keeps the full
    rows' tile size."""
    n = cols or grid_columns(width, gap=gap)
    side_ratio = (width - gap * (n - 1)) / n / width
    rows = []
    for i in range(0, len(paths), n):
        cells = [[(p, 1.0)] for p in paths[i:i + n]]
        last = i + n >= len(paths)
        rows.append((cells, last, side_ratio if len(cells) < n else None))
    return rows


def band_constants(cells, gap=MOSAIC_GAP):
    """A row of photos (cells) at one shared height H, uncropped. For row width W:
        W = H * K + C   (K = sum of aspect ratios, C = the gaps)
    so H = (W - C) / K. Returns (K, C)."""
    return sum(cell[0][1] for cell in cells), gap * (len(cells) - 1)


def justify(items, width, target=MOSAIC_ROW_PX):
    """Justified rows: photos uncropped at one height per row, each row filling
    `width` exactly, breaking rows where the height lands closest to `target`.
    Returns [(cells, last, fixed_ratio)] (one photo per cell); `fixed_ratio`
    (height / width) is set only for a last row too short to fill the width."""
    rows, cur, prev_h = [], [], None
    for path, a in items:
        cell = [(path, min(max(a, 0.25), 4.0))]
        cur.append(cell)
        k, c = band_constants(cur)
        h = (width - c) / k
        if h > target:
            prev_h = h
            continue
        if prev_h is not None and abs(prev_h - target) < abs(h - target):
            rows.append((cur[:-1], False, None))    # closer to target without it
            cur = [cell]
            k, c = band_constants(cur)
            prev_h = (width - c) / k
            if prev_h <= target:
                rows.append((cur, False, None))
                cur, prev_h = [], None
        else:
            rows.append((cur, False, None))
            cur, prev_h = [], None
    if cur:
        k, c = band_constants(cur)
        rows.append((cur, True, target / width if (width - c) / k > target else None))
    return rows
