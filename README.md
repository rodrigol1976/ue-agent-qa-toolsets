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

## Roadmap

- **v0.1:** the three toolsets above, a demonstration project, CI, and contributor guide.
- **Next:** more audit rules, report history across runs, and interoperability with other community toolsets where metadata formats overlap.

## Related work

- Epic's Unreal MCP plugin and its built-in toolsets, which this project builds on.
- [Trysac/u802-ue-capture-toolset](https://github.com/Trysac/u802-ue-capture-toolset): named-camera capture with a JSON sidecar. We plan to read the same metadata where it makes sense rather than invent a competing format.
- [shanyup/enginewright-unreal-mcp](https://github.com/shanyup/enginewright-unreal-mcp): a standalone MCP server with a similar "prove it" approach.

## License

Apache License 2.0. See [LICENSE](LICENSE).
