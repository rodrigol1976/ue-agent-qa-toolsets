# Contributing

AI is welcome to speed up the work, with a stricter bar for acceptance. The project's principle applies to every pull request: no evidence, no review. The maintainer may close, without review, a pull request that does not follow the rules below. Installation and the local checks are in the [README](README.md).

## Rules

1. **Issue before a behavior change.** A new toolset, a new audit rule or a change of output format starts with an issue; a pull request without an issue is only for a small fix or documentation.
2. **Pull request template required:** what and why, linked issue, evidence, tests, AI disclosure, risks and limits.
3. **Small, single-topic pull requests:** up to about 400 changed lines, not counting sample data; above that, split it.
4. **A test that fails before and passes after.** Every new behavior or fix brings a test that fails without the change; the pull request says which one and shows both runs.
5. **No loosened tests.** Skipping a test, raising a comparison threshold or relaxing an assertion is forbidden without a written justification accepted in review.
6. **Editor evidence when the change touches the editor.** Run it in the demo project and attach the artifact the tool itself produces (image and difference, JSON and JUnit, list of findings), with the Unreal version, the operating system and the exact command to reproduce it.
7. **Determinism.** A comparison or report tool runs twice on the same input and gives the same result; the pull request shows both outputs.
8. **Read-only, proven.** An audit tool leaves the project untouched; the pull request shows a clean `git status` of the demo project after the run.
9. **No execution of caller code.** Review refuses any tool that accepts a script, command or expression from the caller.
10. **Real API.** Every call to the Unreal API must exist in the supported version (Unreal Engine 5.8); the run evidence is the proof. Code that cites an API that does not exist is refused.
11. **Dependencies and assets.** No new dependency without a justification, a license compatible with Apache-2.0 and a pinned version; no third-party asset without a checked license; AI-generated assets are declared.
12. **AI disclosure.** Which assistant, in which parts; whoever opens the pull request answers review questions about any line. A question left unanswered for 14 days closes the pull request.
13. **Developer Certificate of Origin (DCO).** Every commit carries `Signed-off-by`, attesting that the author has the right to contribute that code.
14. **Documentation alongside.** A new behavior updates the README and the changelog in the same pull request.
15. **Green CI** before human review.

The maintainer's own pull requests follow the same rules.

## AI-assisted contributions

Contributions made with AI assistants are welcome under three conditions, with the same review as any other pull request:

1. Whoever opens the pull request has reviewed the code and understands it.
2. The tests run and pass, in the editor when the change touches the editor, with the proof attached.
3. The use of AI is declared in the pull request or in a commit trailer.

## Evidence

Each tool run writes a folder `<Project>/Saved/UEAgentQA/visual/<run_id>/` with an evidence `manifest.json`: the command, the engine and host, the toolset commit and the sha256 of every file. Copy that folder byte for byte to `evidence/<run_id>/` in the pull request and edit nothing after the run; [evidence/README.md](evidence/README.md) is an example. Add the reference used, `Demo/UEAgentQA/baselines/<name>.png` and its `.json`, to the pull request too.

The automatic pre-validation checks every pull request at three levels and comments on what is missing or cannot be proven:

1. **Form:** the template is filled in; a behavior change links an issue; every commit has `Signed-off-by`; the change stays within about 400 lines; the CI without the editor is green; the diff disables no test and loosens no threshold.
2. **Coherent evidence:** the manifest and its files are present, the evidence came from the pull request's code (its commit is in the pull request's history and its source digest matches that code), the hashes match the files and the two determinism runs are equal.
3. **Recalculated claim (visual toolset):** the pure Python core recalculates the metric and the verdict from the attached capture and reference, and compares them with what the pull request declares.

The pre-validation does not run Unreal. It shows that the evidence is complete, from the right commit and consistent, not that the capture came from the editor; the editor proof stays with human review.
