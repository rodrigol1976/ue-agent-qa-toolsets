"""Scene audit over a level snapshot v1, with the standard library only.

``validate_snapshot`` checks the snapshot the editor collects, ``parse_rules`` turns the ``rules`` text into
the rules to run, ``audit`` applies them and gives the document of ``findings.json``, and ``dumps_findings``
gives its text. Actors of an ignored class, matched by the exact class name, and the materials only they use
are left out of the counts and of every rule. The same level gives the same bytes.
"""
import json
import math

SNAPSHOT_SCHEMA = "ue-agent-qa.scene-snapshot"
SCHEMA = "ue-agent-qa.scene-audit"
SCHEMA_VERSION = 1
RULES = ("actor_count", "material_count", "material_without_texture", "actor_outside_folder", "implausible_scale")
SCALE_MIN = 0.01
SCALE_MAX = 100.0
IGNORED_CLASSES = frozenset({"WorldSettings", "Brush"})


def validate_snapshot(snapshot):
    """None for a valid snapshot v1.

    Raises:
        ValueError: the message names the first invalid field: the schema or its version, a field that is
            missing or of the wrong type, a scale that is not three finite numbers (a boolean is not a
            number) or a material cited by an actor that is missing from ``materials``.
    """
    _check(isinstance(snapshot, dict), "the snapshot", "an object")
    _check(snapshot.get("schema") == SNAPSHOT_SCHEMA, "schema", repr(SNAPSHOT_SCHEMA))
    _check(snapshot.get("schema_version") == SCHEMA_VERSION, "schema_version", str(SCHEMA_VERSION))
    _check(isinstance(snapshot.get("level"), str), "level", "text")
    for key in ("actors", "materials"):
        items = snapshot.get(key)
        _check(isinstance(items, list) and all(isinstance(item, dict) for item in items), key, "a list of objects")
    for number, material in enumerate(snapshot["materials"]):
        _fields(material, "materials[%d]." % number, ("path",), ("textures",))
    known = {material["path"] for material in snapshot["materials"]}
    for number, actor in enumerate(snapshot["actors"]):
        where = "actors[%d]." % number
        _fields(actor, where, ("path", "class", "label", "folder"), ("materials",))
        scale = actor.get("scale")
        _check(isinstance(scale, list) and len(scale) == 3 and all(_finite(value) for value in scale),
               where + "scale", "three finite numbers")
        absent = [path for path in actor["materials"] if path not in known]
        _check(not absent, where + "materials", "paths listed in materials, not %s" % ", ".join(absent))


def parse_rules(text=""):
    """The rules to run, in the order of ``RULES``: ``""`` is all, spaces are trimmed and a repeat is dropped.

    Raises:
        ValueError: a name is not in ``RULES``; the message cites the five valid names.
    """
    names = {name.strip() for name in text.split(",")} if text else set(RULES)
    unknown = sorted(names.difference(RULES))
    if unknown:
        raise ValueError("unknown rule %s; the valid rules are %s" % (", ".join(map(repr, unknown)), ", ".join(RULES)))
    return tuple(rule for rule in RULES if rule in names)


def audit(snapshot, rules=""):
    """Document of ``findings.json``: findings of the chosen rules by rule and then object path, counts always.

    Raises:
        ValueError: the snapshot is not valid (see ``validate_snapshot``) or a rule name is unknown (see
            ``parse_rules``); no partial document is returned.
    """
    validate_snapshot(snapshot)
    chosen = parse_rules(rules)
    level = snapshot["level"]
    actors = [actor for actor in snapshot["actors"] if actor["class"] not in IGNORED_CLASSES]
    textures = {material["path"]: material["textures"] for material in snapshot["materials"]}
    users, by_class = {}, {}
    for actor in actors:
        by_class[actor["class"]] = by_class.get(actor["class"], 0) + 1
        for path in actor["materials"]:
            users.setdefault(path, set()).add(actor["path"])
    found = [_finding("actor_count", "info", level, "%d actors in the level" % len(actors),
                      by_class=dict(sorted(by_class.items()))),
             _finding("material_count", "info", level, "%d materials used in the level" % len(users),
                      materials=sorted(users))]
    found += [_finding("material_without_texture", "warning", path, "material uses no texture",
                       used_by=sorted(users[path])) for path in sorted(users) if not textures[path]]
    for actor in actors:
        if actor["folder"] in ("", "None"):
            found.append(_finding("actor_outside_folder", "warning", actor["path"], "actor is not in a folder",
                                  label=actor["label"]))
        axes = [axis for axis, value in zip("xyz", actor["scale"]) if not SCALE_MIN <= abs(value) <= SCALE_MAX]
        if axes:
            found.append(_finding("implausible_scale", "warning", actor["path"],
                                  "scale is outside 0.01 to 100 on axis " + ", ".join(axes),
                                  label=actor["label"], axes=axes))
    findings = sorted((item for item in found if item["rule"] in chosen),
                      key=lambda item: (item["rule"], item["object_path"]))
    return {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "level": level, "rules": list(chosen),
            "counts": {"actors": len(actors), "materials": len(users)}, "findings": findings}


def dumps_findings(document):
    """Text of ``findings.json``: indented by 2, ASCII only, one final newline."""
    return json.dumps(document, indent=2, ensure_ascii=True) + "\n"


def _check(ok, field, expected):
    if not ok:
        raise ValueError("%s must be %s" % (field, expected))


def _fields(item, where, texts, lists):
    for key in texts:
        _check(isinstance(item.get(key), str), where + key, "text")
    for key in lists:
        value = item.get(key)
        _check(isinstance(value, list) and all(isinstance(entry, str) for entry in value), where + key,
               "a list of text")


def _finite(value):
    """A number that is neither boolean, NaN nor infinite; an integer is always finite."""
    return type(value) is int or type(value) is float and math.isfinite(value)


def _finding(rule, severity, object_path, message, **details):
    return {"rule": rule, "severity": severity, "object_path": object_path, "message": message, "details": details}
