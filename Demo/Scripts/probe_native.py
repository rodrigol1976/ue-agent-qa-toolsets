"""Probe the synchronous native tools and record what they really return.

Runs inside the editor: ``py <this file>`` in the editor Cmd console or without a
window (``-run=pythonscript -script=<this file> -nullrhi``). Writes to
``<Saved>/UEAgentQA/probe/``: ``get_test_results.json``, ``camera_before.json``,
``capture_viewport.json`` (base64 stripped) and ``capture_viewport.png``,
``capture_with_pose.json`` and ``capture_with_pose.png``, ``camera_after.json`` and
``probe.json`` (summary, with ``is_complete`` of each call). Each file is written right
after its call, so a crash keeps what came before. Every result is decoded by
``ue_agent_qa.core.native.parse_result``, which unwraps the ``returnValue`` envelope.

Both captures pass ``captureTransform`` (the engine refuses the call without it).
Capture 1 uses the current camera from ``GetCameraTransform``; without a camera (no
window) the literal error is recorded and ``FIXED_POSE`` is used. Capture 2 uses the
same pose moved ``POSE_SHIFT_Z`` up, and the camera is read again afterwards. If a
``describe.json`` was saved there beforehand, the key of ``CaptureTransform`` is read from it.

Engine APIs, with the UE 5.8 line each call was read from:
- ToolsetRegistry.execute_tool and the result's is_complete, value, error:
  ToolsetRegistry/Content/Python/toolset_registry/_registry_interface.py:13-26, 56-59
- A missing input param without a default is refused ("needs a default value"):
  ToolsetRegistry/Source/ToolsetRegistry/Private/ToolsetRegistry/ObjectFunctionToolCall.cpp:222-235
- EditorAppToolset CaptureViewport (FViewportCapture.Image), GetCameraTransform:
  Toolsets/EditorToolset/Source/EditorToolset/Private/EditorAppToolset.h:164-170, 246-249, 270
- FTransform as JSON (location {x, y, z}, rotation {pitch, yaw, roll}, scale):
  ToolsetRegistry/Source/ToolsetRegistry/Private/ToolsetRegistry/TransformConverter.h:12-28,
  TransformConverter.cpp:77-104; lowercase x, y, z: Private/Tests/ToolsetLibraryTest.cpp:1286-1294
- AutomationTestToolset GetTestResults (returns FString):
  Toolsets/AutomationTestToolset/Source/AutomationTestToolset/Public/AutomationTestToolset.h:79
- ToolsetImage (MimeType, Data): ToolsetRegistry/Source/ToolsetRegistry/Public/ToolsetRegistry/ToolsetImage.h:14-23
- Saved directory: ue_agent_qa.toolsets._paths.saved_dir (KismetSystemLibrary.h:229-239)
"""
import base64
import copy
import json
import os

import unreal

from ue_agent_qa.core import native
from ue_agent_qa.toolsets import _paths

EDITOR_APP = "EditorToolset.EditorAppToolset"
AUTOMATION = "AutomationTestToolset.AutomationTestToolset"
PROBE_DIR = os.path.join(_paths.saved_dir(), "UEAgentQA", "probe")
LONG_TEXT = 256
CAPTURE_KEY = "captureTransform"  # the engine's own name for it, from its error text
# Pose used when there is no level camera: 8 m behind the origin, 3 m up, looking down 15 degrees.
FIXED_POSE = {
    "location": {"x": -800.0, "y": 0.0, "z": 300.0},
    "rotation": {"pitch": -15.0, "yaw": 0.0, "roll": 0.0},
}
POSE_SHIFT_Z = 100.0
# ``annotations`` has no default either (headless run, 06/12); 0 turns the grid and the
# labels off (EditorAppToolset.h:133, 145), so the image is the plain viewport.
NO_ANNOTATIONS = {"gridSpacing": 0.0, "maxLabelDistance": 0.0}


def write(name, data):
    with open(os.path.join(PROBE_DIR, name), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True, default=repr)


def strip_base64(node, images):
    """Copy of ``node`` with long ``data`` strings replaced by their length; keeps them in ``images``."""
    if isinstance(node, dict):
        out = {}
        for key, item in node.items():
            if key.lower() == "data" and isinstance(item, str) and len(item) > LONG_TEXT:
                images.append(item)
                out[key] = "<base64, %d chars>" % len(item)
            else:
                out[key] = strip_base64(item, images)
        return out
    if isinstance(node, list):
        return [strip_base64(item, images) for item in node]
    return node


def call(name, toolset, tool, payload):
    """Run the tool, record is_complete right after the call, write ``<name>.json``.

    ``value`` is the result decoded by ``native.parse_result``; when it refuses the
    result, ``parse_error`` holds why and ``error`` keeps the engine's literal text.
    """
    record = {"toolset": toolset, "tool": tool, "payload": payload}
    try:
        result = unreal.ToolsetRegistry.execute_tool(toolset, tool, json.dumps(payload))
        record["is_complete"] = bool(result.is_complete)
        record["error"] = result.error
        record["value_type"] = type(result.value).__name__
        try:
            images = []
            record["value"] = strip_base64(native.parse_result(result, toolset, tool), images)
            if images:
                with open(os.path.join(PROBE_DIR, name + ".png"), "wb") as handle:
                    handle.write(base64.b64decode(images[0]))
                record["png_written"] = name + ".png"
        except (native.NativeToolPending, native.NativeToolError) as exc:
            record["parse_error"] = "%s: %s" % (type(exc).__name__, exc)
    except Exception as exc:  # the probe records failures, it never stops on one
        record["exception"] = "%s: %s" % (type(exc).__name__, exc)
    write(name + ".json", record)
    unreal.log("probe_native: %s is_complete=%s error=%s exception=%s" % (
        name, record.get("is_complete"), record.get("error"), record.get("exception")))
    return record


def capture_key():
    """Key of CaptureTransform and where it came from: a saved describe.json, else the engine's name."""
    path = os.path.join(PROBE_DIR, "describe.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for candidate in ("captureTransform", "CaptureTransform", "capture_transform"):
            if '"%s"' % candidate in text:
                return candidate, "describe.json"
    return CAPTURE_KEY, "default (engine error text)"


def shifted(pose):
    """Copy of the camera pose with its location moved ``POSE_SHIFT_Z`` up, when one is found."""
    pose = copy.deepcopy(pose)
    for key in ("location", "Location", "translation", "Translation"):
        if isinstance(pose, dict) and isinstance(pose.get(key), dict):
            for axis in ("z", "Z"):
                if isinstance(pose[key].get(axis), (int, float)):
                    pose[key][axis] += POSE_SHIFT_Z
                    return pose, True
    return pose, False


def outcome(record):
    keys = ("is_complete", "error", "parse_error", "exception", "png_written")
    return {k: record[k] for k in keys if k in record}


def toolset_image():
    """Whether Python can build an unreal.ToolsetImage."""
    found = {}
    for label, build in (
            ("no_args", lambda: unreal.ToolsetImage()),
            ("keywords", lambda: unreal.ToolsetImage(mime_type="image/png", data="AA==")),
    ):
        try:
            image = build()
            found[label] = {"built": True, "mime_type": image.get_editor_property("mime_type")}
        except Exception as exc:
            found[label] = {"built": False, "exception": "%s: %s" % (type(exc).__name__, exc)}
    return found


def main():
    os.makedirs(PROBE_DIR, exist_ok=True)
    summary = {"probe_dir": PROBE_DIR, "is_complete": {}}
    results = call("get_test_results", AUTOMATION, "GetTestResults", {})
    summary["is_complete"]["get_test_results"] = results.get("is_complete")
    value = results.get("value")
    summary["get_test_results_total"] = value.get("total") if isinstance(value, dict) else None

    before = call("camera_before", EDITOR_APP, "GetCameraTransform", {})
    summary["is_complete"]["camera_before"] = before.get("is_complete")
    if isinstance(before.get("value"), dict):
        pose, summary["pose_source"] = before["value"], "GetCameraTransform"
    else:
        pose, summary["pose_source"] = FIXED_POSE, "FIXED_POSE"
        summary["camera_before_error"] = outcome(before)

    key, key_source = capture_key()
    summary["capture_transform_key"] = {"key": key, "source": key_source}
    capture = call("capture_viewport", EDITOR_APP, "CaptureViewport",
                   {key: pose, "annotations": NO_ANNOTATIONS})
    summary["is_complete"]["capture_viewport"] = capture.get("is_complete")
    summary["capture_viewport"] = outcome(capture)

    moved, summary["pose_shifted"] = shifted(pose)
    with_pose = call("capture_with_pose", EDITOR_APP, "CaptureViewport",
                     {key: moved, "annotations": NO_ANNOTATIONS})
    summary["is_complete"]["capture_with_pose"] = with_pose.get("is_complete")
    summary["capture_with_pose"] = outcome(with_pose)

    after = call("camera_after", EDITOR_APP, "GetCameraTransform", {})
    summary["is_complete"]["camera_after"] = after.get("is_complete")
    if "value" in before and "value" in after:
        summary["camera_moved_by_pose_capture"] = after["value"] != before["value"]
    else:
        summary["camera_moved_by_pose_capture"] = "unknown: no camera before or after"
    summary["toolset_image"] = toolset_image()
    write("probe.json", summary)
    unreal.log("probe_native: summary %s" % json.dumps(summary, sort_keys=True, default=repr))


main()
