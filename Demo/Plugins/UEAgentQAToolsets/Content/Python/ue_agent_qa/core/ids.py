"""Validators for caller-supplied identifiers: nothing from the caller becomes a path,
script or expression unchecked.

Matching is whole-text only (``re.fullmatch``): ``$`` would let a trailing newline
through. Each validator returns the value unchanged, raises ``TypeError`` for a
non-``str`` and ``ValueError`` for a ``str`` outside the pattern.
"""
import re

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z(?:-[a-z0-9_-]{1,32})?")
_LABEL = re.compile(r"[a-z0-9_-]{1,32}")


def _validate(kind, pattern, value):
    if not isinstance(value, str):
        raise TypeError("%s must be str, got %s" % (kind, type(value).__name__))
    if pattern.fullmatch(value) is None:
        raise ValueError("invalid %s: %r" % (kind, value))
    return value


def validate_name(value):
    """Reference name: ``[a-z0-9][a-z0-9_-]{0,63}``."""
    return _validate("name", _NAME, value)


def validate_run_id(value):
    """Run id, UTC stamp with optional label: ``[0-9]{8}T[0-9]{6}Z(-[a-z0-9_-]{1,32})?``."""
    return _validate("run_id", _RUN_ID, value)


def validate_label(value):
    """Run label, the run id suffix on its own: ``[a-z0-9_-]{1,32}``."""
    return _validate("label", _LABEL, value)
