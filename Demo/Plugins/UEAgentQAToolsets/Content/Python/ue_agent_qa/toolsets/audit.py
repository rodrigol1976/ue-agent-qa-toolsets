"""Scene audit tool: audit the level open in the editor with getters only; the rules are ``core.audit`` (pure).

Actors: ``GetAllLevelActors`` (``EditorActorSubsystem.h:166``). Textures: ``GetMaterialUsedTextures``
(``MaterialEditingLibrary.h:355-357``), empty without a renderer (``ParseParam`` of ``GetCommandLine``,
``KismetSystemLibrary.h:2046-2047``, ``:2064-2065``), where the asset registry takes over: ``WaitForPackage``
(``IAssetRegistry.h:844-846``), hard package references (``:155-160``, ``:563-566``), assets on disk (``:297-299``)
and class ancestors (``:653-656``). Dirty packages: ``FileHelpers.h:136``, ``:144``.
"""
import json
import os

import unreal

import toolset_registry

from ..core import audit
from . import _paths

_KINDS = (("Texture", "texture"), ("MaterialInterface", "material"))  # ancestor class in /Script/Engine, kind


def _dirty():
    utils = unreal.EditorLoadingAndSavingUtils
    packages = list(utils.get_dirty_map_packages()) + list(utils.get_dirty_content_packages())
    return sorted(package.get_name() for package in packages)


def _registry():
    """``dependencies`` and ``assets`` of ``core.audit.material_textures``, each waiting for its package first."""
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    options = unreal.AssetRegistryDependencyOptions(include_soft_package_references=False)

    def kind_of(class_path):
        names = {(str(path.package_name), str(path.asset_name))
                 for path in registry.get_ancestor_class_names(class_path) or []}
        return next((kind for name, kind in _KINDS if ("/Script/Engine", name) in names), "other")

    def dependencies(package):
        registry.wait_for_package(package)
        return [str(name) for name in registry.get_dependencies(package, options) or []]

    def assets(package):
        registry.wait_for_package(package)
        return [("%s.%s" % (data.package_name, data.asset_name), kind_of(data.asset_class_path))
                for data in registry.get_assets_by_package_name(package, True) or []]

    return dependencies, assets


def _snapshot(level):
    """Snapshot v1 of the open level: actors and materials by path, each once, inner lists sorted and once."""
    no_rhi = unreal.SystemLibrary.parse_param(unreal.SystemLibrary.get_command_line(), "nullrhi")
    dependencies, assets = _registry()
    actors, materials = {}, {}
    for actor in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
        used = {}
        for component in actor.get_components_by_class(unreal.PrimitiveComponent):
            for index in range(component.get_num_materials()):
                material = component.get_material(index)
                if material is not None:
                    used[material.get_path_name()] = material
        scale = actor.get_actor_scale3d()
        actors[actor.get_path_name()] = {
            "path": actor.get_path_name(), "class": actor.get_class().get_name(), "label": actor.get_actor_label(),
            "folder": str(actor.get_folder_path()), "scale": [scale.x, scale.y, scale.z], "materials": sorted(used)}
        materials.update(used)
    getter = unreal.MaterialEditingLibrary.get_material_used_textures
    found = [{"path": path, "textures": audit.material_textures(
        path, [texture.get_path_name() for texture in getter(materials[path]) if texture is not None], no_rhi,
        dependencies, assets)} for path in sorted(materials)]
    return {"schema": audit.SNAPSHOT_SCHEMA, "schema_version": audit.SCHEMA_VERSION, "level": level,
            "actors": [actors[path] for path in sorted(actors)], "materials": found}


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:  # line ends as they are, on any system
        handle.write(text)


@unreal.uclass()
class SceneAuditTools(unreal.ToolsetDefinition):
    """Read-only audit of the level open in the editor."""

    @toolset_registry.tool_call
    @staticmethod
    def audit_current_level(rules: str = "") -> str:
        """Audit the level open in the editor against the scene rules, changing nothing. [access: READ]

        Writes ``snapshot.json`` and ``findings.json``, the same bytes for the same level, to
        ``<Project>/Saved/UEAgentQA/audits/<run_id>/``; the call fails if the dirty packages differ after it.

        Args:
            rules: rule names separated by commas, spaces trimmed; ``""`` runs all five. An unknown name is refused
                listing the five, and a value that is not text is a TypeError, both before anything is written.

        Returns:
            JSON with ``summary``, ``level`` (the map package), ``run_id``, ``evidence_dir`` (the run folder
                relative to the project), ``counts_by_rule`` (findings per rule that ran, zero included),
                ``dirty_before`` and ``dirty_after``.
        """
        audit.parse_rules(rules)
        dirty_before = _dirty()
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
        snapshot = _snapshot(world.get_path_name().split(".")[0])
        document = audit.audit(snapshot, rules)
        run_id, run_dir = _paths._reserve_run(os.path.join(_paths.saved_dir(), "UEAgentQA", "audits"))
        _write(os.path.join(run_dir, "snapshot.json"), json.dumps(snapshot, indent=2, ensure_ascii=True) + "\n")
        _write(os.path.join(run_dir, "findings.json"), audit.dumps_findings(document))
        dirty_after = _dirty()
        if dirty_after != dirty_before:
            raise RuntimeError("dirty packages changed: before %s, after %s" % (dirty_before, dirty_after))
        counts = audit.counts_by_rule(document)
        summary = "%s: %d findings from %d rules" % (snapshot["level"], len(document["findings"]), len(counts))
        rel_dir = os.path.relpath(run_dir, _paths.project_dir()).replace(os.sep, "/")
        return json.dumps({"summary": summary, "level": snapshot["level"], "run_id": run_id, "evidence_dir": rel_dir,
                           "counts_by_rule": counts, "dirty_before": dirty_before, "dirty_after": dirty_after})
