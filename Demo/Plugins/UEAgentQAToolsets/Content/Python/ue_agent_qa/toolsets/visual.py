"""Visual regression tools: save a reference image of the level viewport and compare against it.

The editor half of the visual feature: it reads the camera pose, captures the viewport in game mode
(``EditorToolset.EditorAppToolset``, ``EditorAppToolset.h:164-182, 270``), writes the files and the
evidence manifest. The verdict itself is ``core.verdict`` (pure). The camera is never moved: the pose
saved in the reference goes back to the capture as its transform.
"""
import json
import os
from datetime import datetime, timezone

import unreal

import toolset_registry

from ue_agent_qa import __version__

from ..core import ids, native, png, sidecar, verdict
from . import _evidence, _paths
from ._native import NativeToolError, NativeToolPending, call_native

_EDITOR_APP = "EditorToolset.EditorAppToolset"
_CAPTURE_NATIVE = _EDITOR_APP + ".CaptureViewport"


def capture_in_game_view(payload, call=call_native):
    """Run ``CaptureViewport`` with ``payload`` in game mode and restore the game mode read before.

    ``LevelEditorSubsystem`` ``EditorGetGameView``/``EditorSetGameView`` (``LevelEditorSubsystem.h:72, 75``);
    the state is restored also when the call raises. Returns the result of ``call`` as it is.
    """
    editor = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    before = editor.editor_get_game_view()
    editor.editor_set_game_view(True)
    try:
        return call(_EDITOR_APP, "CaptureViewport", payload)
    finally:
        editor.editor_set_game_view(before)


def save_baseline_at(name, overwrite=False, *, baselines_dir=None, visual_dir=None, capture=None):
    """Capture the viewport at the current pose and save it as the reference ``name``; return JSON."""
    name = ids.validate_name(name)
    verdict.check_overwrite(overwrite)
    baselines = _baselines_dir() if baselines_dir is None else baselines_dir
    png_path, json_path = (os.path.join(baselines, name + ext) for ext in (".png", ".json"))
    if not overwrite and (os.path.exists(png_path) or os.path.exists(json_path)):
        raise FileExistsError("baseline %r exists; pass overwrite=True to replace it" % name)
    pose = call_native(_EDITOR_APP, "GetCameraTransform", {})
    value = (capture_in_game_view if capture is None else capture)(native.capture_payload(pose))
    image, fov = _image_and_fov(value)
    if image is None:
        raise NativeToolError("%s: no usable image, nothing saved" % _CAPTURE_NATIVE)
    data = _sidecar("../UEAgentQA/baselines/%s.png" % name, name, value, image, fov, pose)
    run_id, run_dir = _reserve_run(_visual_dir() if visual_dir is None else visual_dir)
    os.makedirs(baselines, exist_ok=True)
    mode = "wb" if overwrite else "xb"
    _write(png_path, png.encode_png(image.width, image.height, image.pixels), mode)
    _write(json_path, sidecar.dumps_sidecar(data), mode)
    _evidence.record_run(run_dir=run_dir, run_id=run_id, tool="save_baseline", status="saved",
                         arguments={"name": name, "overwrite": overwrite},
                         files=[("baseline", "baselines", png_path), ("baseline_sidecar", "baselines", json_path)])
    resolution = [image.width, image.height]
    return json.dumps({
        "summary": "saved: %s %dx%d" % (name, resolution[0], resolution[1]),
        "schema": verdict.BASELINE_SCHEMA, "schema_version": verdict.SCHEMA_VERSION, "name": name,
        "run_id": run_id, "files": _relative([png_path, json_path, os.path.join(run_dir, _evidence.MANIFEST_NAME)]),
        "resolution": resolution})


def compare_at(name, max_changed_ratio=0.001, pixel_tolerance=8, *, baselines_dir=None, visual_dir=None,
               capture=None):
    """Capture the viewport at the pose of the reference ``name`` and compare; return the verdict v1 as JSON."""
    name = ids.validate_name(name)
    max_changed_ratio, pixel_tolerance = verdict.check_thresholds(max_changed_ratio, pixel_tolerance)
    baselines = _baselines_dir() if baselines_dir is None else baselines_dir
    png_path, json_path = (os.path.join(baselines, name + ext) for ext in (".png", ".json"))
    baseline_png, baseline_json = _read(png_path), _read(json_path)
    reference = sidecar.loads_sidecar(baseline_json)
    baseline = png.decode_png(baseline_png)
    entry = (reference["provenance"] or [{}])[0]
    if "native_transform" not in entry or "camera_fov" not in entry:
        raise sidecar.SidecarError("provenance", "must start with an entry holding native_transform and camera_fov")
    transform = entry["native_transform"]
    try:
        value = (capture_in_game_view if capture is None else capture)(native.capture_payload(transform))
    except (NativeToolError, NativeToolPending):
        value = None
    image, fov = _image_and_fov(value)
    result, diff = verdict.assemble(name=name, baseline=baseline, baseline_sidecar=reference, capture=image,
                                    capture_fov=fov, current_map=_current_map(),
                                    max_changed_ratio=max_changed_ratio, pixel_tolerance=pixel_tolerance)
    run_id, run_dir = _reserve_run(_visual_dir() if visual_dir is None else visual_dir)
    files = [("baseline", "baselines", png_path), ("baseline_sidecar", "baselines", json_path)]
    if image is not None:
        image_rel = "UEAgentQA/visual/%s/capture.png" % run_id
        files += [("capture", "run", _write(os.path.join(run_dir, "capture.png"),
                                            png.encode_png(image.width, image.height, image.pixels))),
                  ("capture_sidecar", "run", _write(os.path.join(run_dir, "capture.json"), sidecar.dumps_sidecar(
                      _sidecar(image_rel, name, value, image, fov, transform))))]
    if diff is not None:
        files.append(("diff", "run", _write(os.path.join(run_dir, "diff.png"),
                                            png.encode_png(diff.width, diff.height, diff.pixels))))
    files.append(("verdict", "run", _write(os.path.join(run_dir, "verdict.json"),
                                           json.dumps(result, indent=2).encode("utf-8") + b"\n")))
    _evidence.record_run(run_dir=run_dir, run_id=run_id, tool="compare_to_baseline", status=result["verdict"],
                         reason=result["reason"] or "", files=files,
                         arguments={"name": name, "max_changed_ratio": max_changed_ratio,
                                    "pixel_tolerance": pixel_tolerance})
    result["run_id"] = run_id
    result["files"] = _relative([path for _, _, path in files] + [os.path.join(run_dir, _evidence.MANIFEST_NAME)])
    return json.dumps(result)


def _baselines_dir():
    return os.path.join(_paths.project_dir(), "UEAgentQA", "baselines")


def _visual_dir():
    return os.path.join(_paths.saved_dir(), "UEAgentQA", "visual")


def _current_map():
    """Name of the editor world (``UnrealEditorSubsystem.h:49``, ``GetEditorWorld``)."""
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world().get_name()


def _image_and_fov(value):
    """``(image, fov)`` of a ``CaptureViewport`` result; ``image`` is ``None`` without a usable PNG."""
    if not isinstance(value, dict):
        return None, None
    image = value.get("image")
    return verdict.decode_capture(image.get("data") if isinstance(image, dict) else None), value.get("cameraFOV")


def _sidecar(image_rel, name, value, image, fov, transform):
    """u802 sidecar v1 of a capture: pose from ``cameraLocation``/``cameraRotation`` (pitch, yaw, roll)."""
    location, rotation = value["cameraLocation"], value["cameraRotation"]
    return sidecar.build_sidecar(
        image=image_rel, label=name, map=_current_map(), camera="viewport",
        location=[location[k] for k in ("x", "y", "z")], rotation=[rotation[k] for k in ("pitch", "yaw", "roll")],
        resolution=[image.width, image.height], quality={}, git_commit=None,
        captured_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        provenance=[{"tool": "ue_agent_qa", "version": __version__, "native": _CAPTURE_NATIVE,
                     "camera_fov": fov, "native_transform": transform}])


def _reserve_run(visual_dir):
    """Create the run folder ``<visual_dir>/<run_id>``; an existing one gets the suffix -2, -3..."""
    stamp, index = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), 1
    while True:
        run_id = stamp if index == 1 else "%s-%d" % (stamp, index)
        run_dir = os.path.join(visual_dir, ids.validate_run_id(run_id))
        try:
            os.makedirs(run_dir)
        except FileExistsError:
            index += 1
            continue
        return run_id, run_dir


def _read(path):
    with open(path, "rb") as handle:
        return handle.read()


def _write(path, data, mode="wb"):
    with open(path, mode) as handle:
        handle.write(data)
    return path


def _relative(paths):
    project = _paths.project_dir()
    return [os.path.relpath(path, project).replace(os.sep, "/") for path in paths]


@unreal.uclass()
class VisualRegressionTools(unreal.ToolsetDefinition):
    """Visual regression of the level viewport against named reference images."""

    @toolset_registry.tool_call
    @staticmethod
    def save_baseline(name: str, overwrite: bool = False) -> str:
        """Save the current viewport as the reference image ``name``. [access: WRITE]

        Captures the level viewport in game mode (editor icons and gizmos hidden), at the current
        camera pose, and writes ``<Project>/UEAgentQA/baselines/<name>.png`` and
        ``UEAgentQA/baselines/<name>.json`` (sidecar with the map, the camera pose, the FOV and the
        resolution). The game mode goes back to what it was; the camera is not moved. The evidence
        manifest goes to ``<Project>/Saved/UEAgentQA/visual/<run_id>/manifest.json``.

        Args:
            name: reference name: lowercase letters, digits, ``_`` and ``-``, 1 to 64 characters,
                starting with a letter or digit.
            overwrite: replace an existing reference; without it an existing one is refused.

        Returns:
            JSON with ``summary``, ``schema``, ``schema_version``, ``name``, ``run_id``, ``files``
            (relative to the project) and ``resolution``.
        """
        return save_baseline_at(name, overwrite)

    @toolset_registry.tool_call
    @staticmethod
    def compare_to_baseline(name: str, max_changed_ratio: float = 0.001, pixel_tolerance: int = 8) -> str:
        """Capture the viewport at the pose of reference ``name`` and compare it. [access: READ]

        Captures the level viewport in game mode at the camera pose saved in the reference sidecar
        and compares it pixel by pixel. The game mode goes back to what it was; the camera is not
        moved. Writes only evidence, to ``<Project>/Saved/UEAgentQA/visual/<run_id>/``: the capture
        and its sidecar, the diff image (pass and fail), ``verdict.json`` and ``manifest.json``.

        Args:
            name: name of an existing reference.
            max_changed_ratio: largest share of changed pixels that still passes, from 0 to 1.
            pixel_tolerance: largest channel difference, from 0 to 255, that is not a change.

        Returns:
            JSON verdict: ``verdict`` is ``pass``, ``fail`` or ``incomparable``; ``reason`` says why
            a capture is incomparable (``capture_failed``, ``map_mismatch``, ``fov_mismatch``,
            ``size_mismatch``); plus ``metrics``, ``threshold``, ``run_id`` and ``files``.
        """
        return compare_at(name, max_changed_ratio, pixel_tolerance)
