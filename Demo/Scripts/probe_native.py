"""Probe the synchronous native tools and record what they really return.

Runs inside the editor: ``py <this file>`` in the editor Cmd (R1, step 3) or without a
window (``-run=pythonscript -script=<this file> -nullrhi``). Writes to
``<Saved>/UEAgentQA/probe/``: ``get_test_results.json``, ``camera_before.json``,
``capture_viewport.json`` (base64 stripped) and ``capture_viewport.png``,
``capture_with_pose.json``, ``camera_after.json`` and ``probe.json`` (summary). Each file is
written right after its call, so a crash keeps what came before. If R1 left
``describe.json`` there, the key of ``CaptureTransform`` is read from it (NV2).

Engine APIs, with the UE 5.8 line each call was read from:
- ToolsetRegistry.execute_tool and the result's is_complete, value, error:
  ToolsetRegistry/Content/Python/toolset_registry/_registry_interface.py:13-26, 56-59
- EditorAppToolset CaptureViewport (FViewportCapture.Image), GetCameraTransform:
  Toolsets/EditorToolset/Source/EditorToolset/Private/EditorAppToolset.h:164-170, 246-249, 270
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

from ue_agent_qa.toolsets import _paths

EDITOR_APP = "EditorToolset.EditorAppToolset"
AUTOMATION = "AutomationTestToolset.AutomationTestToolset"
PROBE_DIR = os.path.join(_paths.saved_dir(), "UEAgentQA", "probe")
LONG_TEXT = 256


def write(name, data):
    with open(os.path.join(PROBE_DIR, name), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True, default=repr)


def decode(value):
    """Value as the registry gives it, plus its JSON decoding when it is text (NV1)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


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
    """Run the tool, record is_complete right after the call, write ``<name>.json``."""
    record = {"toolset": toolset, "tool": tool, "payload": payload}
    try:
        result = unreal.ToolsetRegistry.execute_tool(toolset, tool, json.dumps(payload))
        record["is_complete"] = bool(result.is_complete)
        raw = result.value
        record["value_type"] = type(raw).__name__
        images = []
        record["value"] = strip_base64(decode(raw), images)
        record["error"] = decode(result.error)
        if images:
            with open(os.path.join(PROBE_DIR, name + ".png"), "wb") as handle:
                handle.write(base64.b64decode(images[0]))
            record["png_written"] = name + ".png"
    except Exception as exc:  # the probe records failures, it never stops on one
        record["exception"] = "%s: %s" % (type(exc).__name__, exc)
    write(name + ".json", record)
    unreal.log("probe_native: %s is_complete=%s error=%s exception=%s" % (
        name, record.get("is_complete"), record.get("error"), record.get("exception")))
    return record


def capture_key():
    """Parameter key of CaptureTransform in R1's describe.json, or None without it."""
    path = os.path.join(PROBE_DIR, "describe.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    for candidate in ("CaptureTransform", "captureTransform", "capture_transform"):
        if '"%s"' % candidate in text:
            return candidate
    return None


def shifted(pose):
    """Copy of the camera pose with its location moved 100 units up, when one is found."""
    pose = copy.deepcopy(pose)
    for key in ("translation", "Translation", "location", "Location"):
        if isinstance(pose, dict) and isinstance(pose.get(key), dict):
            for axis in ("z", "Z"):
                if isinstance(pose[key].get(axis), (int, float)):
                    pose[key][axis] += 100.0
                    return pose, True
    return pose, False


def toolset_image():
    """Whether Python can build an unreal.ToolsetImage (NV10)."""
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
    summary = {"probe_dir": PROBE_DIR}
    results = call("get_test_results", AUTOMATION, "GetTestResults", {})
    value = results.get("value")
    summary["get_test_results_total"] = value.get("total") if isinstance(value, dict) else None
    before = call("camera_before", EDITOR_APP, "GetCameraTransform", {})
    capture = call("capture_viewport", EDITOR_APP, "CaptureViewport", {})
    summary["capture_without_pose"] = {k: capture.get(k) for k in ("is_complete", "error", "exception")}
    key = capture_key()
    summary["capture_transform_key"] = key
    if key is not None and "value" in before:
        pose, moved_pose = shifted(before["value"])
        summary["pose_shifted"] = moved_pose
        call("capture_with_pose", EDITOR_APP, "CaptureViewport", {key: pose})
        after = call("camera_after", EDITOR_APP, "GetCameraTransform", {})
        summary["camera_moved_by_pose_capture"] = after.get("value") != before.get("value")
    else:
        summary["capture_with_pose"] = "skipped: no describe.json key for CaptureTransform"
    summary["toolset_image"] = toolset_image()
    write("probe.json", summary)
    unreal.log("probe_native: summary %s" % json.dumps(summary, sort_keys=True, default=repr))


main()
