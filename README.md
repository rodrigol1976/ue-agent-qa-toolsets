# ue-agent-qa-toolsets

Agent-verifiable QA toolsets for the Unreal MCP plugin (Unreal Engine 5.8+).

> **Status: pre-alpha.** Design is settled and v0.1 is in progress. Nothing here is ready to install yet. Watch the repository or open an issue if you want to follow along or help shape it.

## Why

The Unreal MCP plugin lets an agent drive the editor through registered toolsets. What an agent still lacks is a way to *show* that its work is right: that a scene looks the way it should, that the tests passed for the right reasons, that nothing in the level is broken.

These toolsets close that gap. Every tool returns evidence a reviewer, human or automated, can check without trusting the agent's own summary.

## Principles

- **Evidence over claims.** Each tool returns an artifact: an image and its diff, a structured report, a list of findings with locations.
- **Read-only by default.** Audits never modify the project. Tools that write declare it, following the plugin's access-mode conventions.
- **No arbitrary code execution.** No tool runs scripts or commands passed in by the caller.
- **Build on what the engine ships.** Capture and test execution come from the toolsets Epic provides; this project adds verification on top instead of re-implementing them.
- **Cross-platform.** Developed and tested on macOS as well as Windows.

## v0.1 scope

1. **Visual regression from named cameras.** Capture from a saved, named camera position, compare against a stored reference, and return a verdict against a configurable threshold, with the diff image as proof.
2. **Stable automation test report.** Normalize the engine's automation test results into a stable format for a verifier (JSON and JUnit XML): per-test outcome, the log of each failure, and a comparison between two runs.
3. **Scene and asset audit (read-only).** Named rules over a level and its assets, such as actor and material counts, materials missing textures, actors outside folders, and implausible scale, each finding with the object path.

## Requirements

- Unreal Engine 5.8 or newer.
- On macOS with Xcode 26 or newer, the Metal Toolchain is a separate download. Without it, the editor fails to open the project with `cannot execute tool 'metal' due to missing Metal Toolchain`. Install it once with `xcodebuild -downloadComponent MetalToolchain`.

## Visual regression tools

The toolset `VisualRegressionTools` has two tools. Both capture the active level viewport in game mode, so editor gizmos and icons stay out of the image, and put the game mode back to what it was afterwards, also when the capture fails. Neither tool moves the camera.

### `save_baseline(name, overwrite=False)` [access: WRITE]

Saves the current viewport as the reference image `name`.

- `name`: lowercase letters, digits, `_` and `-`, starting with a letter or a digit, up to 64 characters.
- `overwrite`: must be `true` to replace an existing reference; otherwise an existing reference is refused and left as it was.
- Writes `<Project>/UEAgentQA/baselines/<name>.png` and its sidecar `<name>.json` (map, camera location and rotation, field of view, resolution and the camera transform the engine reported). Keep this folder under version control.
- Records the run in `<Project>/Saved/UEAgentQA/visual/<run_id>/manifest.json`.
- A capture without a usable image is an error, and nothing is saved.
- Returns JSON with `summary`, `name`, `run_id`, `files` (relative to the project) and `resolution`.

### `compare_to_baseline(name, max_changed_ratio=0.001, pixel_tolerance=8)` [access: READ]

Captures the viewport at the camera pose stored with the reference `name` and compares it with the reference image. It writes only evidence, never the reference.

- `max_changed_ratio`: the largest share of changed pixels that still passes, from 0 to 1.
- `pixel_tolerance`: a pixel counts as changed when its largest channel difference, alpha included, is above this value, from 0 to 255.
- Bad thresholds, a bad name, a missing half of the reference or an invalid sidecar raise an error before anything is captured or written.
- Writes `<Project>/Saved/UEAgentQA/visual/<run_id>/` with fixed file names: `verdict.json`, the capture `capture.png` with its sidecar `capture.json` when there is an image, the difference image `diff.png` for `pass` and `fail` (changed pixels in red over a dim grey copy of the capture), and the evidence `manifest.json`. The reference name appears only inside the files (`name` in `verdict.json`, `command.arguments.name` in the manifest), so any valid reference name is safe.

### Reading the verdict

The result starts with `summary`, one line that begins with the verdict, such as `pass: 12 of 921600 pixels changed`. `verdict` is one of:

- `pass`: the changed-pixel ratio is at most `max_changed_ratio`.
- `fail`: the ratio is above it. `metrics` holds `changed_pixels`, `total_pixels`, `changed_ratio`, `mean_abs_error` (the mean absolute difference of the red, green and blue channels, from 0 to 255) and `max_channel_delta`; the difference image shows where.
- `incomparable`: the images could not be compared fairly, so there is no `metrics` and no difference image. `reason` says why, and the first that applies wins:
  - `capture_failed`: the engine returned no usable image (or the capture tool failed).
  - `map_mismatch`: the open level is not the one the reference was saved in.
  - `fov_mismatch`: the field of view is missing or differs from the reference by more than 0.001 degrees.
  - `size_mismatch`: the capture and the reference have different sizes.

An `incomparable` verdict is never a pass: fix the cause and compare again. `threshold` echoes the limits used, and `files` lists what the run wrote.

### Determinism between two runs

The evidence `manifest.json` of a `compare_to_baseline` run compares its result with the one of the previous run: the most recent earlier run in `Saved/UEAgentQA/visual` with the same arguments and the same reference image and sidecar (by sha256), whose `verdict.json` still matches its manifest. The `determinism` block holds `previous_run_id`, `previous_result_sha256`, `result_sha256` and `equal`, which is `true` exactly when the two digests match; it is `null` when no earlier run qualifies.

- `result_sha256` is the sha256 of the sorted, compact JSON of `verdict`, `reason` and the two pixel counts, `changed_pixels` and `total_pixels`; for an `incomparable` verdict, `metrics` is `null`.
- It ignores `changed_ratio`, `mean_abs_error`, `max_channel_delta` and the thresholds, so capture noise below `pixel_tolerance` leaves it unchanged.
- `equal: true` means the same verdict, the same reason and the same number of pixels above the tolerance, against the same reference and with the same arguments.

Two limits are known:

1. With a scene that differs from the reference, pixels one or two levels away from `pixel_tolerance` can cross it between two captures: the verdict stays the same, yet `equal` is `false`.
2. A change below the resolution of the count keeps `equal: true`: a change confined to pixels already counted in both runs, a change that leaves every pixel within `pixel_tolerance`, or a change that keeps the count by coincidence. The verdict, the fine metrics and `diff.png` still show what changed.

To check determinism, run `compare_to_baseline` twice on a scene that matches the baseline.

## Roadmap

- **v0.1:** the three toolsets above, a demonstration project, CI, and contributor guide.
- **Next:** more audit rules, report history across runs, and interoperability with other community toolsets where metadata formats overlap.

## Related work

- Epic's Unreal MCP plugin and its built-in toolsets, which this project builds on.
- [Trysac/u802-ue-capture-toolset](https://github.com/Trysac/u802-ue-capture-toolset): named-camera capture with a JSON sidecar. We plan to read the same metadata where it makes sense rather than invent a competing format.
- [shanyup/enginewright-unreal-mcp](https://github.com/shanyup/enginewright-unreal-mcp): a standalone MCP server with a similar "prove it" approach.

## License

Apache License 2.0. See [LICENSE](LICENSE).
