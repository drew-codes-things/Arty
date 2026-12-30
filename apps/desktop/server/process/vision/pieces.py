import math

OVERLAP = 64
MOST_PIECES = 6
SHRINK_STEP = 0.95


def _starts(length, edge):
    if length <= edge:
        return [0]
    count = math.ceil((length - OVERLAP) / (edge - OVERLAP))
    return [round(index * (length - edge) / (count - 1)) for index in range(count)]


def boxes(width, height, edge):
    return [(left, top, min(left + edge, width), min(top + edge, height))
            for top in _starts(height, edge) for left in _starts(width, edge)]


def size_that_fits(width, height, edge):
    scale = 1.0
    fitted = (width, height)
    while len(boxes(*fitted, edge)) > MOST_PIECES:
        scale *= SHRINK_STEP
        fitted = (max(1, round(width * scale)), max(1, round(height * scale)))
    return fitted
