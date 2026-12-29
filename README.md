# ue-agent-qa-toolsets

Agent-verifiable QA toolsets for the Unreal MCP plugin (Unreal Engine 5.8+).

> **Status: v0.2.** This version adds the test report and the scene audit to the visual regression of v0.1, and it is still experimental. Watch the repository or open an issue if you want to follow along or help shape it.

## Why

The Unreal MCP plugin lets an agent drive the editor through registered toolsets. What an agent still lacks is a way to *show* that its work is right: that a scene looks the way it should, that the tests passed for the right reasons, that nothing in the level is broken.

These toolsets close that gap. Every tool returns evidence a reviewer, human or automated, can check without trusting the agent's own summary.

## Principles

- **Evidence over claims.** Each tool returns an artifact: an image and its diff, a structured report, a list of findings with locations.
- **Read-only by default.** Audits never modify the project. Tools that write declare it, following the plugin's access-mode conventions.
- **No arbitrary code execution.** No tool runs scripts or commands passed in by the caller.
- **Build on what the engine ships.** Capture and test execution come from the toolsets Epic provides; this project adds verification on top instead of re-implementing them.
- **Cross-platform.** Developed and tested on macOS. Windows is not tested in v0.1.

## v0.1 scope

1. **Visual regression from named cameras** (`VisualRegressionTools`). Capture from a saved, named camera position, compare against a stored reference, and return a verdict against a configurable threshold, with the diff image as proof.
2. **Foundation.** A content-only plugin, with Python and no C++ module, around a pure core that never imports the editor.
3. **Public CI without the editor.** The tests of the pure core run on every push to `main` and on every pull request.
4. **Automatic pull request pre-validation.** Every pull request gets a check of its form and its evidence at the three levels described in [CONTRIBUTING.md](CONTRIBUTING.md). After the `ci` workflow, a bot keeps one comment on the pull request with the status of each of the 17 checks, or says that the pre-validation did not run or that its result could not be read. A run that gets to the step that writes to the pull request puts the label `prevalidation-not-ok` on it before the comment when the result is not fully `ok` or the pull request changes the files the pre-validation relies on, and takes it off after the comment otherwise; a run that stops earlier leaves the label as the previous run left it.

## v0.2 scope

1. **Stable automation test report.** Normalize the engine's automation test results into a stable format for a verifier (JSON and JUnit XML): per-test outcome, the log of each failure, and a comparison between two runs.
2. **Scene and asset audit (read-only).** Named rules over a level and its assets, such as actor and material counts, materials missing textures, actors outside folders, and implausible scale, each finding with the object path.

## Requirements

- Unreal Engine 5.8 or newer.
- On macOS with Xcode 26 or newer, the Metal Toolchain is a separate download. Without it, the editor fails to open the project with `cannot execute tool 'metal' due to missing Metal Toolchain`. Install it once with `xcodebuild -downloadComponent MetalToolchain`.

## Installation

1. Copy `Demo/Plugins/UEAgentQAToolsets` to `<Project>/Plugins/`.
2. Enable these plugins in the project: `ModelContextProtocol`, `ToolsetRegistry`, `EditorToolset`, `AutomationTestToolset`, `PythonScriptPlugin` and `UEAgentQAToolsets`. Do not enable `MCPClientToolset`.
3. Start the MCP server by hand: type `ModelContextProtocol.StartServer` in the **Cmd** field at the bottom of the editor. `bAutoStartServer` stays off, so the server never starts on its own.

## Usage

The toolset `VisualRegressionTools` has two tools. Both capture the active level viewport in game mode, so editor gizmos and icons stay out of the image, and put the game mode back to what it was afterwards, also when the capture fails. Neither tool moves the camera.

From an MCP client:

1. Place the editor camera at the pose to keep, for example with the `EditorToolset` tool `SetCameraTransform`.
2. Call `save_baseline` with a `name`. The pose is stored with the reference.
3. Later, call `compare_to_baseline` with the same `name`. It captures at the stored pose, wherever the editor camera is.
4. Read the verdict and open the run folder it lists under `Saved/UEAgentQA/visual/`.

[evidence/README.md](evidence/README.md) walks through a real run of these steps.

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

### Test reports [access: READ]

The toolset `TestReportTools` never runs a test: start the run with the native `AutomationTestToolset` tool `RunTests`, then report it. Call the native `DiscoverTests` once per editor session before `ListTests` and `RunTests`, which require it.

- `report_last_run(label="")` reads the last run through the native `GetTestResults` only and writes `report.json` and `junit.xml` to `<Project>/Saved/UEAgentQA/reports/<report_id>/`. A run started another way, such as from the console, comes back as `no_results`. The optional `label` (lowercase letters, digits, `_` and `-`, up to 32 characters) is checked before anything is read or written and comes back as `label` in the answer. It is never stored, in the files or anywhere else, so the same run gives the same bytes. Returns JSON with `summary`, `status`, `report_id`, `evidence_dir`, `counts` and `label`.
- `compare_reports(base_report_id, head_report_id)` writes `reports/<head_report_id>/compare-<base_report_id>.json` with `counts` and the lists `regressed`, `fixed`, `still_failing`, `new_failures`, `added`, `removed`, `unchanged` and `other_changes`. An invalid id, an absent report or a report of another schema or version is refused before anything is written.

### Scene audit [access: READ]

The toolset `SceneAuditTools` audits the level open in the editor against the scene rules, with getters only.

- `audit_current_level(rules="")` reads the open level and changes nothing. It writes `snapshot.json` and `findings.json` to `<Project>/Saved/UEAgentQA/audits/<run_id>/`, the same bytes for the same level. `rules` holds rule names separated by commas; `""` runs all five: `actor_count`, `material_count`, `material_without_texture`, `actor_outside_folder` and `implausible_scale`. An unknown name is refused before anything is read or written. Returns JSON with `summary`, `level`, `run_id`, `evidence_dir` (the run folder relative to the project, with `/`), `counts_by_rule`, `dirty_before` and `dirty_after`. The call fails if the dirty packages differ after it.

## Known limitations

- The tools return the capture and the difference image as file paths, not as inline images.
- A reference image holds only on the same machine and at the same viewport size it was saved with.
- `compare_to_baseline` is read-only, yet it writes evidence under `Saved/UEAgentQA/`, outside version control.
- The Epic plugins this project builds on, such as `ModelContextProtocol` and `ToolsetRegistry`, are experimental in Unreal Engine 5.8.
- The pull request pre-validation does not run Unreal: it shows that the evidence is complete, from the right commit and consistent, not that the capture came from the editor.
- When the bot leaves no comment on a pull request, the pre-validation of that pull request did not happen; a missing comment does not mean that it passed. The comment names the commit it reports on, so a comment about an older commit means that the latest push was not reported.
- A -diff rule in .gitattributes makes git treat a file as binary, so diff_size, skip_markers, assert_balance and visual_defaults cannot read its lines; any change to a .gitattributes file sets touches_validation.
- Editing the pull request description does not run the pre-validation again; it runs on every push to the pull request.
- A pull request description larger than about 128 KiB exceeds the runner's limit for an environment variable, and the validator step fails.
- The capture uses the game view of the active viewport, so with more than one viewport open, only the active one is captured.
- Without a renderer (the editor opened with `-nullrhi`), the textures of a material come from the asset registry, and a texture used only by a material function is not listed, so the material-without-texture rule can warn more than it should. In that mode only hard package references count.
- The test report covers only the last run started through the native `RunTests` tool; a run started another way, such as from the console, comes back as `no_results`.
- The label of `report_last_run` comes back as `label` in the answer and is not stored, neither in `report.json` and `junit.xml` nor anywhere else, so the caller has to keep the label with its report.
- Through MCP, `audit_current_level` has to be called with `rules`, even when it is `""`, because the tool schema that Unreal Engine 5.8 publishes marks the parameter as required despite its default value; a call with no arguments is refused.

## Pull requests from forks

With the repository setting that requires approval for first-time contributors, GitHub runs the workflows of a pull request from a first-time contributor's fork only after a maintainer approves the run. Until then `ci` does not run, so there is no pre-validation, and the bot leaves no comment or one that says the pre-validation did not run; neither means that the pull request passed.

After the approval, the checks, the comment and the label work as described above. If the fork is deleted before the comment job that follows `ci` runs, the pull request gets no comment.

## Development

The tests without the editor use Python 3.11, as the CI does:

```
python3.11 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q Demo/Plugins/UEAgentQAToolsets/Content/Python
```

The editor tests run headless, with `<UE>` for the engine folder and `<repo>` for this repository:

```
"<UE>/Engine/Binaries/Mac/UnrealEditor-Cmd" "<repo>/Demo/UEAgentQADemo.uproject" -ExecCmds="Automation RunTests UEAgentQA.Editor; Quit" -unattended -nullrhi -nosplash -nopause -nosound -stdout -FullStdOutLogOutput -testexit="Automation Test Queue Empty" -ReportExportPath="<repo>/Demo/Saved/UEAgentQA/automation"
```

The results are in `Demo/Saved/UEAgentQA/automation/index.json`.

## AI-assisted contributions

Built with the help of Claude Code. Contributions made with AI assistants are welcome under three conditions:

1. Whoever opens the pull request has reviewed the code and understands it.
2. The tests run and pass, in the editor when the change touches the editor, with the proof attached.
3. The use of AI is declared in the pull request or in a commit trailer.

They get the same review as any other pull request. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Roadmap

- **v0.1 and v0.2:** the scopes above.
- **Next:** more audit rules, report history across runs, and interoperability with other community toolsets where metadata formats overlap.

## Related work

- Epic's Unreal MCP plugin and its built-in toolsets, which this project builds on.
- [Trysac/u802-ue-capture-toolset](https://github.com/Trysac/u802-ue-capture-toolset): named-camera capture with a JSON sidecar. We plan to read the same metadata where it makes sense rather than invent a competing format.
- [shanyup/enginewright-unreal-mcp](https://github.com/shanyup/enginewright-unreal-mcp): a standalone MCP server with a similar "prove it" approach.

## License

Apache License 2.0. See [LICENSE](LICENSE).
