# Editor evidence: visual regression toolset

This folder holds the evidence of a manual run of the visual regression toolset (`VisualRegressionTools`) inside the Unreal Editor, on the demo project `Demo/UEAgentQADemo.uproject` and its level `QADemo`. The tools were registered in the Unreal MCP server and called by an MCP client, as an agent would call them.

Each `<run_id>/` folder is a byte-for-byte copy of the run folder the tool wrote under `Demo/Saved/UEAgentQA/visual/<run_id>/`. No file was edited after the run: every `manifest.json` records the size and the sha256 of each file of its run, and of the reference image and sidecar the run used, so the copy can be checked against it.

The reference the runs use is versioned where the demo reads it: `Demo/UEAgentQA/baselines/demo_front.png` and its sidecar `demo_front.json`.

## Environment

- Unreal Engine 5.8.3-58210709 (the manifests record `5.8.3-58210709+++UE5+Release-5.8`).
- macOS 26.6.2 (the manifests record `Darwin 26.6.2`).
- Noted by the operator during the session, and recorded in no manifest: macOS build 25G83, an Apple M3 with 16 GB of memory, Xcode 27.3.0 and Python 3.11.8.
- Toolset at commit `d9dc393` (the manifests record `tool.commit` `d9dc393e21dd5fcd4064b2b8a6dc6edf8e6095c3` and version `0.1.0.dev0`).
- The MCP server listened on `127.0.0.1:8000` only and was started by hand with `ModelContextProtocol.StartServer`; `bAutoStartServer` stays off.

## Steps

1. Open the demo project in the editor, with no reference saved yet, and start the MCP server.
2. Call `save_baseline` with `name` `demo_front` and `overwrite` `false`. Run `20261223T044547Z`.
3. Move the editor camera away from the reference pose, to (0, 0, 0).
4. Call `compare_to_baseline` with `name` `demo_front`. Run `20261223T044823Z`.
5. Call `compare_to_baseline` again with the same arguments, with nothing changed in the scene. Run `20261223T045119Z`.
6. Move the cube of the level in the editor. Call `compare_to_baseline` again. Run `20261223T045526Z`.
7. Undo the cube move with Cmd+Z. No tool call follows, so this step leaves no run.

All three compares capture at the camera pose stored with the reference, so the editor camera moved in step 3 does not change the image. The camera stayed at (0, 0, 0) after the compares: the tool does not move it. The compares use the default thresholds, `pixel_tolerance` 8 and `max_changed_ratio` 0.001; `verdict.json` and `manifest.json` record that configured threshold as the float32 value `0.0010000000474974513`.

## Runs

| Run | Step | Tool | Result | changed_pixels / total_pixels | determinism |
|---|---|---|---|---|---|
| `20261223T044547Z` | 2 | `save_baseline` | `saved` | not applicable | `null` |
| `20261223T044823Z` | 4 | `compare_to_baseline` | `pass` | 0 / 2207457 | `null` (no earlier compare) |
| `20261223T045119Z` | 5 | `compare_to_baseline` | `pass` | 0 / 2207457 | `equal: true` against `20261223T044823Z` |
| `20261223T045526Z` | 6 | `compare_to_baseline` | `fail` | 43331 / 2207457 | `equal: false` against `20261223T045119Z` |

### 20261223T044547Z: save the reference

Only `manifest.json`: a `save_baseline` run writes the reference under `Demo/UEAgentQA/baselines` and records it in the manifest. The manifest lists `demo_front.png` (2087211 bytes, sha256 `bd1e800239a3ee078b025af379ac95ca7421a5bcd892d99ef6a7e4fd7853fbd5`) and `demo_front.json` (956 bytes, sha256 `b604302a97c7eb8f7452a96aa6bd9e56cff5f069eb109669b44127302fd79121`), the two files versioned in `Demo/UEAgentQA/baselines`. The sidecar records the map `QADemo`, the camera location (0, -1000, 350), a rotation of about (-20, 90, 0), a field of view of 90 and a resolution of 2331 by 947.

### 20261223T044823Z: first compare

Verdict `pass`, 0 of 2207457 pixels changed, `mean_abs_error` 0.1145935496516278 and `max_channel_delta` 2. Every pixel is within the tolerance, so the capture noise does not count as a change. `determinism` is `null` because no earlier compare run of the same reference exists.

### 20261223T045119Z: second compare, same scene

Verdict `pass`, 0 of 2207457 pixels changed, `mean_abs_error` 0.11509699471684688 and `max_channel_delta` 2. The fine metric moved with the capture noise, but the verdict and the pixel counts did not, so `determinism.equal` is `true`: `result_sha256` and `previous_result_sha256` are both `4ef06910f01049e59255cc0057a04aec950b14d72df5593f908f8c48e90661ce`, and `previous_run_id` is `20261223T044823Z`.

### 20261223T045526Z: compare after the cube moved

Verdict `fail`, 43331 of 2207457 pixels changed (`changed_ratio` 0.019629374434020685, above the configured threshold of 0.001, recorded as `0.0010000000474974513`), `mean_abs_error` 1.3258194081847725 and `max_channel_delta` 226. `diff.png` marks the cube at both positions and their shadows in red. `determinism.equal` is `false` against `20261223T045119Z`: `result_sha256` is `3ad99b49bf6d141b0263e1f1115652d8b79ffb1b3be52759c8d03e1a2c7be29a`.

## Files in a compare run

- `capture.png`: the viewport captured in game mode at the reference pose, and `capture.json`, its sidecar.
- `diff.png`: the changed pixels in red over a dim grey copy of the capture.
- `verdict.json`: the visual verdict v1 with the metrics and the thresholds.
- `manifest.json`: the evidence manifest v1, with the command, the engine, the host, the toolset commit, the sha256 of every file and the `determinism` block.
