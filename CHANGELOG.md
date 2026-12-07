# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- Content-only plugin `UEAgentQAToolsets` with the pure core (`access`, `ids`, `native`), the native-tool port of the editor layer and the public CI that runs without the editor, including a scan that keeps the core free of editor imports (static and through `importlib.import_module` or `__import__`).
- Demo project `Demo/UEAgentQADemo.uproject` with its engine config (a test checks that no versioned `.ini` turns `bAutoStartServer` on, with any true value or a `+`/`.` prefix), the content generator `build_demo_level.py`, the native-tool probe `probe_native.py` and the editor test group `UEAgentQA.Editor` with the first editor-only tests. The probe decodes every native result through `core.native.parse_result` (unwrapping `returnValue`) and passes `captureTransform` to both captures, so `capture_viewport.png` is written.
- Generated demo content `Demo/Content/UEAgentQADemo` (level `QADemo` and two materials), rebuilt headless and atomically by `build_demo_level.py`.
- PNG module `core.png` with the standard library only: decodes 8-bit RGB and RGBA (the five filters, any number of IDAT chunks, every CRC checked), refuses palette, 16-bit, grayscale and interlaced images and unknown critical chunks, checks the sides (up to 16384) and the raw size (up to 256 MiB) before inflating and inflates with a limit, encodes RGBA8 with filter 0 and zlib level 6, and hashes the decoded pixels (`pixels_sha256`), never the PNG bytes. Its tests decode a real engine capture (`tests/fixtures/engine_capture.png`).
