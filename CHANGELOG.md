# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- Content-only plugin `UEAgentQAToolsets` with the pure core (`access`, `ids`, `native`), the native-tool port of the editor layer and the public CI that runs without the editor.
- Demo project `Demo/UEAgentQADemo.uproject` with its engine config, the content generator `build_demo_level.py`, the native-tool probe `probe_native.py` and the editor test group `UEAgentQA.Editor` with the first editor-only tests.
- Generated demo content `Demo/Content/UEAgentQADemo` (level `QADemo` and two materials), rebuilt headless and atomically by `build_demo_level.py`.

### Fixed

- `probe_native.py` decodes every native result through `core.native.parse_result` (unwrapping `returnValue`) and passes `captureTransform` to both captures, so `capture_viewport.png` is written; the pure-core scan also flags `importlib.import_module` and `__import__`, and the `.ini` rule also flags `Yes` and `On`.
