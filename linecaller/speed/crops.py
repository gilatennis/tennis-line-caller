"""Square detector crops: where to cut them, and mapping their detections back to the frame."""

Dets = list[tuple[float, float, float]]


def crop_box(cx: float, cy: float, size: int, width: int, height: int) -> tuple[int, int]:
    """Top-left (x0, y0) of a size x size crop centred on (cx, cy), shifted (never shrunk) to lie inside."""
    x0 = int(round(cx - size / 2))
    y0 = int(round(cy - size / 2))
    return min(max(x0, 0), width - size), min(max(y0, 0), height - size)


def to_frame(dets: Dets, x0: int, y0: int) -> Dets:
    return [(x + x0, y + y0, c) for x, y, c in dets]


def dedupe(dets: Dets, radius_px: float = 4.0) -> Dets:
    """Keep the most confident of detections closer than radius_px (one ball seen by two crops).

    Survivors keep their input order."""
    r2 = radius_px * radius_px
    kept: list[int] = []
    for i in sorted(range(len(dets)), key=lambda i: -dets[i][2]):
        x, y, _ = dets[i]
        if all((x - dets[k][0]) ** 2 + (y - dets[k][1]) ** 2 > r2 for k in kept):
            kept.append(i)
    return [dets[i] for i in sorted(kept)]
