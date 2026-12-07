"""Image comparison with the standard library only: metric, verdict and difference image.

A pixel changed when its largest |delta| over R, G, B and A is strictly above the pixel
tolerance. The verdict is ``pass`` when the share of changed pixels is at most the limit,
``fail`` above it and ``incomparable`` when the sizes differ.

The difference image paints a changed pixel red and any other one grey, a third of the
capture's integer BT.601 luma, so the changes stand out over a dim copy of the capture.

The parameters are checked first, then the pixel count of each image, then the sizes.
A refusal is a ``VisualError`` that names the parameter and the rule, never the value.
"""
from ue_agent_qa.core import png

DEFAULT_MAX_CHANGED_RATIO = 0.001
DEFAULT_PIXEL_TOLERANCE = 8

_CHANGED = b"\xff\x00\x00\xff"


class VisualError(ValueError):
    """A comparison that is refused; the message names the parameter and the rule."""


def compare(baseline, capture, max_changed_ratio=DEFAULT_MAX_CHANGED_RATIO,
            pixel_tolerance=DEFAULT_PIXEL_TOLERANCE):
    """Compare two ``png.Image``: verdict, reason, metrics, threshold and both sizes."""
    if not _is_number(max_changed_ratio) or not 0 <= max_changed_ratio <= 1:
        raise VisualError("max_changed_ratio must be an int or float from 0 to 1")
    _check(baseline, capture, pixel_tolerance)
    result = {
        "verdict": "incomparable",
        "reason": "size_mismatch",
        "metrics": None,
        "threshold": {"max_changed_ratio": max_changed_ratio, "pixel_tolerance": pixel_tolerance},
        "baseline_size": [baseline.width, baseline.height],
        "capture_size": [capture.width, capture.height],
    }
    if result["baseline_size"] != result["capture_size"]:
        return result
    total = baseline.width * baseline.height
    changed = rgb_sum = max_delta = 0
    for deltas in _deltas(baseline, capture):
        largest = max(deltas)
        if largest > pixel_tolerance:
            changed += 1
        rgb_sum += deltas[0] + deltas[1] + deltas[2]
        max_delta = max(max_delta, largest)
    ratio = changed / total
    result.update(verdict="pass" if ratio <= max_changed_ratio else "fail", reason="", metrics={
        "changed_pixels": changed,
        "total_pixels": total,
        "changed_ratio": ratio,
        "mean_abs_error": rgb_sum / (3 * total),
        "max_channel_delta": max_delta,
    })
    return result


def diff_image(baseline, capture, pixel_tolerance=DEFAULT_PIXEL_TOLERANCE):
    """``png.Image`` of the capture's size: changed pixels red, the others grey."""
    _check(baseline, capture, pixel_tolerance)
    if (baseline.width, baseline.height) != (capture.width, capture.height):
        raise VisualError("baseline and capture must have the same size")
    out = bytearray()
    for index, deltas in enumerate(_deltas(baseline, capture)):
        if max(deltas) > pixel_tolerance:
            out += _CHANGED
        else:
            red, green, blue = capture.pixels[index * 4:index * 4 + 3]
            grey = (299 * red + 587 * green + 114 * blue) // 1000 // 3
            out += bytes((grey, grey, grey, 255))
    return png.Image(capture.width, capture.height, bytes(out))


def _is_number(value):
    return isinstance(value, (int, float)) and type(value) is not bool


def _check(baseline, capture, pixel_tolerance):
    is_int = isinstance(pixel_tolerance, int) and type(pixel_tolerance) is not bool
    if not is_int or not 0 <= pixel_tolerance <= 255:
        raise VisualError("pixel_tolerance must be an int from 0 to 255")
    for name, image in (("baseline", baseline), ("capture", capture)):
        if not all(isinstance(side, int) and type(side) is not bool and side >= 1
                   for side in (image.width, image.height)):
            raise VisualError("%s width and height must be ints of at least 1" % name)
        if len(image.pixels) != image.width * image.height * 4:
            raise VisualError("%s pixels must hold width*height*4 bytes" % name)


def _deltas(baseline, capture):
    """|delta| of R, G, B and A for each pixel, row by row."""
    for i in range(0, len(capture.pixels), 4):
        yield [abs(a - b) for a, b in zip(baseline.pixels[i:i + 4], capture.pixels[i:i + 4])]
