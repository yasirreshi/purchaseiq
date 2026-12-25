"""Do two shops show the same photo? Brands give all shops the same pictures, so an equal photo is good evidence
for the same article. Shops crop and scale them, so one picture is searched inside the other.
Plain arithmetic on small copies of the photos; nothing is sent to the LLM.
"""
import numpy as np

LIMIT = {"match": 0.96, "colour": 12, "pattern": 9}  # measured on 90 real pairs, see ARCHITECTURE.md
SPOTS = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]  # four points in each cell are averaged


def compare_photos(a: np.ndarray, b: np.ndarray) -> dict:
    """Same picture? `match` is 1 for an identical photo. `colour` and `pattern` look only at the garment (0 is equal, 255 the most):
    two shirts with one outline on a white background match well, even if one is striped.
    """
    best = max(search(a, b), search(b, a), key=lambda found: found["match"])
    return {**best, "same": best["match"] >= LIMIT["match"] and best["colour"] <= LIMIT["colour"] and best["pattern"] <= LIMIT["pattern"]}


def search(big: np.ndarray, small: np.ndarray) -> dict:
    """Find the place in `big` that looks most like the middle of `small`: first roughly, then finer around the best place.
    Only the middle, because each shop cuts off other edges.
    """
    big_h, big_w = big.shape[:2]
    height, width = small.shape[:2]
    middle = (width * 0.14, height * 0.14, width * 0.72, height * 0.72)
    best_match, best_part = -1.0, None

    def attempt(x, y, w, h, target, cols, rows):
        nonlocal best_match, best_part
        if w > big_w + 0.5 or h > big_h + 0.5:
            return
        part = (min(max(0, x), big_w - w), min(max(0, y), big_h - h), w, h)
        match = correlation(sample(big, part, cols, rows), target)
        if match > best_match:
            best_match, best_part = match, part

    rough = sample(small, middle, 12, 16)
    shape = height / width
    widest = min(big_w, big_h / shape)
    scale = 1.0
    while scale > 0.4:
        w, h = widest * scale, widest * scale * shape
        for i in range(7):
            for j in range(9):
                attempt((big_w - w) * i / 6, (big_h - h) * j / 8, w, h, rough, 12, 16)
        scale *= 0.94

    fine = sample(small, middle, 24, 32)
    best_match = correlation(sample(big, best_part, 24, 32), fine)
    step = 0.04
    while step > 0.004:
        for _ in range(3):
            x, y, w, _h = best_part
            d = widest * step
            for dw in (-d, 0, d):
                for dx in (-d, 0, d):
                    for dy in (-d, 0, d):
                        attempt(x + dx - dw / 2, y + dy - dw * shape / 2, w + dw, (w + dw) * shape, fine, 24, 32)
        step /= 2
    return {"match": best_match, **garment_gap(sample(big, best_part, 24, 32), fine)}


def sample(picture: np.ndarray, part: tuple, cols: int, rows: int) -> np.ndarray:
    """A part of the picture as rows x cols average colours."""
    x, y, w, h = part
    height, width = picture.shape[:2]
    total = np.zeros((rows, cols, 3))
    for fx, fy in SPOTS:
        px = np.minimum(width - 1, np.floor(x + (np.arange(cols) + fx) * w / cols).astype(int))
        py = np.minimum(height - 1, np.floor(y + (np.arange(rows) + fy) * h / rows).astype(int))
        total += picture[py[:, None], px]
    return total / len(SPOTS)


def correlation(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) or 1))


def garment_gap(a: np.ndarray, b: np.ndarray) -> dict:
    """The middle of the picture, where the garment is: how far is its average colour apart, and how far each spot besides that?"""
    spots = (a - b)[10:26, 7:17]  # 30 to 80% of the 32 rows, 30 to 70% of the 24 columns
    tint = spots.mean(axis=(0, 1))
    return {"colour": float(np.abs(tint).max()), "pattern": float(np.abs(spots - tint).mean())}
