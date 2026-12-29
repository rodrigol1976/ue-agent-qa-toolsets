"""Declared access mode of every tool: read-only by default, a writing tool says so.

Unreal 5.8 has no native access-mode field, so the convention is ours, meant to
map onto ``AIAccessMode``/``ToolAccessMode`` later:

* ``TOOL_ACCESS["<Class>.<tool>"]`` holds ``READ`` or ``WRITE``;
* the first line of each tool's docstring ends with ``[access: READ]`` or
  ``[access: WRITE]``, matching the manifest.

READ: changes no versioned file, asset, level or editor state; it may write
evidence under ``<Project>/Saved/UEAgentQA/`` (outside git).
WRITE: changes a versioned file, and its docstring says which one.
"""

READ = "READ"
WRITE = "WRITE"

# "<Class>.<tool>" -> READ | WRITE. Each toolset adds its own tools.
TOOL_ACCESS = {
    "VisualRegressionTools.save_baseline": WRITE,
    "VisualRegressionTools.compare_to_baseline": READ,
    "TestReportTools.report_last_run": READ,
    "TestReportTools.compare_reports": READ,
    "SceneAuditTools.audit_current_level": READ,
}


def check_docstring(name, docstring):
    """Return the declared mode of ``name`` when its docstring agrees with the manifest.

    Raises:
        ValueError: ``name`` is not in ``TOOL_ACCESS``, its mode is not READ or
            WRITE, or the first docstring line does not end exactly with
            ``[access: <mode>]`` for that mode.
        TypeError: ``docstring`` is not a string.
    """
    if name not in TOOL_ACCESS:
        raise ValueError("%s: not declared in TOOL_ACCESS" % name)
    mode = TOOL_ACCESS[name]
    if mode not in (READ, WRITE):
        raise ValueError("%s: mode must be READ or WRITE, got %r" % (name, mode))
    if not isinstance(docstring, str):
        raise TypeError("%s: docstring must be str, got %s" % (name, type(docstring).__name__))
    marker = "[access: %s]" % mode
    first_line = docstring.split("\n", 1)[0]
    if not first_line.endswith(marker):
        raise ValueError("%s: first docstring line must end with %r" % (name, marker))
    return mode
