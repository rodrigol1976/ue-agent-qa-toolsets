"""Visual verdict v1 from a baseline, its sidecar and a capture, with the standard library only.

The reasons are checked in a fixed order and the first that applies wins: no usable
capture (``capture_failed``), another map (``map_mismatch``), a field of view that is
missing, not a finite number or off by more than ``FOV_TOLERANCE`` degrees
(``fov_mismatch``), then ``visual.compare`` (``size_mismatch``, ``pass`` or ``fail``).
"I do not know" is never ``pass``. The thresholds are checked before anything else.
"""
import base64
import math

from ue_agent_qa.core import png, visual

SCHEMA = "ue-agent-qa.visual-verdict"
SCHEMA_VERSION = 1
BASELINE_SCHEMA = "ue-agent-qa.visual-baseline"
REASONS = ("capture_failed", "map_mismatch", "fov_mismatch", "size_mismatch")
FOV_TOLERANCE = 1e-3


def check_thresholds(max_changed_ratio, pixel_tolerance):
    """Return both thresholds or raise ``visual.VisualError`` naming the parameter and the rule."""
    if not _is_number(max_changed_ratio) or not 0 <= max_changed_ratio <= 1:
        raise visual.VisualError("max_changed_ratio must be an int or float from 0 to 1")
    if not _is_int(pixel_tolerance) or not 0 <= pixel_tolerance <= 255:
        raise visual.VisualError("pixel_tolerance must be an int from 0 to 255")
    return max_changed_ratio, pixel_tolerance


def check_overwrite(overwrite):
    """Return ``overwrite`` when it is a real bool; any other type is a ``TypeError``."""
    if type(overwrite) is not bool:
        raise TypeError("overwrite must be a bool")
    return overwrite


def decode_capture(image_data):
    """``png.Image`` from the base64 PNG of a capture, or ``None`` when it is not usable."""
    if not isinstance(image_data, str) or not image_data:
        return None
    try:
        return png.decode_png(base64.b64decode(image_data, validate=True))
    except ValueError:  # binascii.Error and png.PngError are both ValueError
        return None


def assemble(*, name, baseline, baseline_sidecar, capture, capture_fov, current_map,
             max_changed_ratio, pixel_tolerance):
    """``(verdict, diff)``: the verdict v1 without ``files``; ``diff`` only for pass and fail."""
    max_changed_ratio, pixel_tolerance = check_thresholds(max_changed_ratio, pixel_tolerance)
    threshold = {"max_changed_ratio": max_changed_ratio, "pixel_tolerance": pixel_tolerance}
    reason = _reason(baseline_sidecar, capture, capture_fov, current_map)
    metrics = diff = None
    if not reason:
        result = visual.compare(baseline, capture, max_changed_ratio, pixel_tolerance)
        reason, metrics = result["reason"], result["metrics"]
    if reason:
        outcome, summary = "incomparable", "incomparable: %s" % reason
    else:
        outcome = result["verdict"]
        summary = "%s: %d of %d pixels changed" % (outcome, metrics["changed_pixels"], metrics["total_pixels"])
        diff = visual.diff_image(baseline, capture, pixel_tolerance)
    verdict = {"summary": summary, "schema": SCHEMA, "schema_version": SCHEMA_VERSION, "name": name,
               "verdict": outcome, "reason": reason, "metrics": metrics, "threshold": threshold}
    return verdict, diff


def _reason(baseline_sidecar, capture, capture_fov, current_map):
    if capture is None:
        return "capture_failed"
    if current_map != baseline_sidecar["map"]:
        return "map_mismatch"
    expected = baseline_sidecar["provenance"][0]["camera_fov"]
    if not _is_number(capture_fov) or not math.isfinite(capture_fov) \
            or not abs(capture_fov - expected) <= FOV_TOLERANCE:
        return "fov_mismatch"
    return ""


def _is_number(value):
    return isinstance(value, (int, float)) and type(value) is not bool


def _is_int(value):
    return isinstance(value, int) and type(value) is not bool
