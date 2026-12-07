"""Capture sidecar v1: build, validation and serialisation, with the standard library only.

The sidecar is the JSON that travels next to a capture. ``validate_sidecar`` returns the
canonical form: the twelve known keys (an unknown one is dropped), ``location`` and
``rotation`` as lists of 3 floats, ``resolution`` as a list of 2 ints and ``quality`` with
its keys ordered. A missing ``quality`` becomes ``{}`` and a missing ``provenance`` ``[]``.

A sidecar read back is untrusted data: ``loads_sidecar`` checks the size before decoding.
A refusal is a ``SidecarError`` whose ``field`` names the field; the message names the
field and the rule, never the value.
"""
import json
import math
import re

from ue_agent_qa.core.png import MAX_SIDE

SIDECAR_VERSION = 1
MAX_SIDECAR_BYTES = 1_000_000
MAX_TEXT = 500
MAX_QUALITY = 64
MAX_PROVENANCE = 100
MAX_GIT_COMMIT = 64

_TEXT_FIELDS = ("image", "label", "map", "camera", "captured_at")
_DRIVE = re.compile(r"[A-Za-z]:")


class SidecarError(ValueError):
    """A sidecar that is refused; ``field`` is the name of the field."""

    def __init__(self, field, rule):
        super().__init__("sidecar %s %s" % (field, rule))
        self.field = field


def validate_sidecar(data):
    """Return the canonical form of ``data`` or raise ``SidecarError``."""
    if not isinstance(data, dict):
        raise SidecarError("data", "must be an object")
    for field in ("version",) + _TEXT_FIELDS + ("location", "rotation", "resolution"):
        if field not in data:
            raise SidecarError(field, "is required")
    if not _is_int(data["version"]) or data["version"] != SIDECAR_VERSION:
        raise SidecarError("version", "must be the integer %d" % SIDECAR_VERSION)
    out = {"version": SIDECAR_VERSION}
    for field in _TEXT_FIELDS:
        out[field] = _text(field, data[field], MAX_TEXT)
    image = out["image"]
    if not image or image[0] in "/\\" or _DRIVE.match(image):
        raise SidecarError("image", "must be a path relative to the Saved folder: not empty, "
                                    "no leading / or \\ and no drive letter")
    for field in ("location", "rotation"):
        numbers = [_finite(v) for v in data[field]] if isinstance(data[field], (list, tuple)) else []
        if len(numbers) != 3 or None in numbers:
            raise SidecarError(field, "must be a list of 3 finite numbers")
        out[field] = numbers
    resolution = data["resolution"]
    if not isinstance(resolution, (list, tuple)) or len(resolution) != 2 \
            or not all(_is_int(v) and 1 <= v <= MAX_SIDE for v in resolution):
        raise SidecarError("resolution", "must be a list of 2 integers from 1 to %d" % MAX_SIDE)
    out["resolution"] = list(resolution)
    quality = data.get("quality", {})
    if not isinstance(quality, dict) or len(quality) > MAX_QUALITY or not all(
            isinstance(k, str) and len(k) <= MAX_TEXT and _is_int(v) for k, v in quality.items()):
        raise SidecarError("quality", "must be an object of at most %d integers under text keys "
                                      "of at most %d characters" % (MAX_QUALITY, MAX_TEXT))
    out["quality"] = dict(sorted(quality.items()))
    commit = data.get("git_commit")
    out["git_commit"] = None if commit is None else _text("git_commit", commit, MAX_GIT_COMMIT)
    provenance = data.get("provenance", [])
    if not isinstance(provenance, list) or len(provenance) > MAX_PROVENANCE \
            or not all(isinstance(entry, dict) for entry in provenance):
        raise SidecarError("provenance", "must be a list of at most %d objects" % MAX_PROVENANCE)
    out["provenance"] = list(provenance)
    return out


def build_sidecar(*, image, label, map, camera, location, rotation, resolution, captured_at,
                  quality=None, git_commit=None, provenance=None):
    """Validated sidecar v1 from its fields; ``quality`` and ``provenance`` are optional."""
    data = {"version": SIDECAR_VERSION, "image": image, "label": label, "map": map,
            "camera": camera, "location": location, "rotation": rotation,
            "resolution": resolution, "captured_at": captured_at, "git_commit": git_commit}
    if quality is not None:
        data["quality"] = quality
    if provenance is not None:
        data["provenance"] = provenance
    return validate_sidecar(data)


def dumps_sidecar(sidecar):
    """Canonical UTF-8 bytes of a valid sidecar: sorted keys, indent 2, final newline."""
    return (json.dumps(validate_sidecar(sidecar), indent=2, sort_keys=True) + "\n").encode("utf-8")


def loads_sidecar(data):
    """Validated sidecar from ``bytes``; the size is checked before decoding."""
    if not isinstance(data, bytes):
        raise SidecarError("data", "must be bytes")
    if len(data) > MAX_SIDECAR_BYTES:
        raise SidecarError("data", "is above %d bytes" % MAX_SIDECAR_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SidecarError("data", "is not valid UTF-8") from None
    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError):
        raise SidecarError("data", "is not valid JSON") from None
    return validate_sidecar(parsed)


def _is_int(value):
    return isinstance(value, int) and type(value) is not bool


def _text(field, value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise SidecarError(field, "must be text of at most %d characters" % limit)
    return value


def _finite(value):
    """``value`` as a finite float, or None when it is not a finite number (a bool never is)."""
    if type(value) is bool or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None
