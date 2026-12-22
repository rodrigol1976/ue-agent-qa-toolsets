"""Pure half of the native-tool port: turns a ToolsetRegistry result into data.

``toolsets/_native.py`` makes the call; this module only reads the result object
(``is_complete``, ``error``, ``value``), so it is tested without the editor.
"""
import json


class NativeToolPending(RuntimeError):
    """The native tool has not completed; the caller never blocks the game thread waiting."""


class NativeToolError(RuntimeError):
    """The native tool failed or returned something that is not JSON (``<toolset>.<tool>: ...``)."""


def parse_result(result, toolset, tool):
    """Return the decoded JSON of a completed native tool result.

    A JSON string that holds JSON text (an ``FString`` return) is decoded once more.
    The ``execute_tool`` envelope, an object whose only key is ``returnValue``, is
    unwrapped, and its value is decoded once more when it is JSON text.

    Raises:
        NativeToolPending: ``result.is_complete`` is false.
        NativeToolError: ``result.error`` is set, or the value (or the text inside
            it) is not JSON.
    """
    where = "%s.%s" % (toolset, tool)
    if not result.is_complete:
        raise NativeToolPending("%s: result not complete" % where)
    if result.error:
        raise NativeToolError("%s: %s" % (where, result.error))
    decoded = _loads(result.value, where)
    if isinstance(decoded, str):
        decoded = _loads(decoded, where)
    if isinstance(decoded, dict) and list(decoded) == ["returnValue"]:
        decoded = decoded["returnValue"]
        if isinstance(decoded, str):
            decoded = _loads(decoded, where)
    return decoded


def capture_payload(transform):
    """``CaptureViewport`` arguments for a camera pose: the transform as received, no annotations."""
    return {"captureTransform": transform, "annotations": {"gridSpacing": 0, "maxLabelDistance": 0}}


def _loads(text, where):
    try:
        return json.loads(text)
    except (TypeError, ValueError) as exc:
        raise NativeToolError("%s: result is not JSON (%s)" % (where, exc)) from exc
