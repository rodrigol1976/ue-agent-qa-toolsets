"""Generate the demo content: level /Game/UEAgentQADemo/Maps/QADemo and two materials.

Runs inside the editor, with or without a window (``-run=pythonscript -script=<this
file>``, PythonScriptCommandlet.cpp:20, or ``py <this file>`` in the editor Cmd).
Rebuilds /Game/UEAgentQADemo from scratch on every run, and is atomic: on any failure it
deletes /Game/UEAgentQADemo and ends with the error. Only when the run has already created
its own level does the cleanup first open a blank map, without saving, to unload that level;
a failure before that (while building the materials) leaves the open level untouched. Only
engine content is used (/Engine/BasicShapes and an /Engine/EngineMaterials texture); no
third-party asset. Mesh actors are spawned by class and get their mesh afterwards: the
spawn from a mesh object places no actor without RHI ("SpawnActorFromObject. No actor
was spawned.", EditorActorSubsystem.cpp:140-144).

Engine APIs, with the UE 5.8 header line each call was read from:
- AssetToolsHelpers.get_asset_tools: Developer/AssetTools/Public/IAssetTools.h:898
- AssetTools.create_asset: IAssetTools.h:349; MaterialFactoryNew: Editor/UnrealEd/Classes/Factories/MaterialFactoryNew.h:15
- MaterialEditingLibrary.create_material_expression, connect_material_property,
  recompile_material: Editor/MaterialEditor/Public/MaterialEditingLibrary.h:168, 232, 267
- MaterialExpressionConstant3Vector.constant: Runtime/Engine/Public/Materials/MaterialExpressionConstant3Vector.h:18
- MaterialExpressionTextureSample.texture: MaterialExpressionTextureSample.h:30, MaterialExpressionTextureBase.h:28
- MaterialProperty.MP_BASE_COLOR: Runtime/Engine/Public/SceneTypes.h:154
- EditorAssetLibrary.load_asset, delete_directory, save_asset, does_directory_exist:
  Plugins/Editor/EditorScriptingUtilities/Source/EditorScriptingUtilities/Public/EditorAssetLibrary.h:37, 156, 281, 301
- unreal.get_editor_subsystem, as the engine uses it:
  Plugins/Experimental/Toolsets/EditorToolset/Content/Python/editor_toolset/toolsets/scene.py:484, 496
- LevelEditorSubsystem.new_level, save_current_level: Editor/LevelEditor/Public/LevelEditorSubsystem.h:147, 174
- EditorActorSubsystem.spawn_actor_from_class: Editor/UnrealEd/Public/Subsystems/EditorActorSubsystem.h:228
- EditorLoadingAndSavingUtils.new_blank_map: Editor/UnrealEd/Public/FileHelpers.h:45
- Actor.set_actor_scale3d, set_actor_label, set_folder_path: Runtime/Engine/Classes/GameFramework/Actor.h:1706, 2742, 2783
- StaticMeshActor.static_mesh_component: Runtime/Engine/Classes/Engine/StaticMeshActor.h:26
- StaticMeshComponent.set_static_mesh: Runtime/Engine/Classes/Components/StaticMeshComponent.h:450
- DirectionalLight: Runtime/Engine/Classes/Engine/DirectionalLight.h:17
- PrimitiveComponent.set_material: Runtime/Engine/Classes/Components/PrimitiveComponent.h:1600
"""
import unreal

ROOT = "/Game/UEAgentQADemo"
MATERIALS = ROOT + "/Materials"
LEVEL = ROOT + "/Maps/QADemo"
ENGINE_TEXTURE = "/Engine/EngineMaterials/DefaultDiffuse"
FLAT_COLOR = unreal.LinearColor(0.8, 0.25, 0.1, 1.0)

# (label, basic shape, location, scale, folder or None, material key)
MESH_ACTORS = (
    ("QA_Floor", "Plane", (0.0, 0.0, 0.0), (20.0, 20.0, 1.0), "QA/Scene", "textured"),
    ("QA_Cube_A", "Cube", (-200.0, 0.0, 50.0), (1.0, 1.0, 1.0), "QA/Scene", "flat"),
    ("QA_Sphere_B", "Sphere", (200.0, 0.0, 50.0), (1.0, 1.0, 1.0), "QA/Scene", "textured"),
    ("QA_Unfoldered", "Cube", (0.0, 300.0, 50.0), (1.0, 1.0, 1.0), None, "textured"),
    ("QA_Giant", "Cube", (-40000.0, 0.0, 7500.0), (150.0, 150.0, 150.0), "QA/Fixtures", "textured"),
)


def require(value, what):
    if not value:
        raise RuntimeError("build_demo_level: %s failed" % what)
    return value


def new_material(name, build_base_color):
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    material = require(
        tools.create_asset(name, MATERIALS, unreal.Material, unreal.MaterialFactoryNew()),
        "create_asset %s" % name)
    build_base_color(material)
    errors = unreal.MaterialEditingLibrary.recompile_material(material)
    if errors:
        raise RuntimeError("build_demo_level: %s does not compile: %s" % (name, list(errors)))
    require(unreal.EditorAssetLibrary.save_asset(material.get_path_name(), only_if_is_dirty=False),
            "save_asset %s" % name)
    return material


def flat_base_color(material):
    mel = unreal.MaterialEditingLibrary
    color = mel.create_material_expression(material, unreal.MaterialExpressionConstant3Vector, -300, 0)
    color.set_editor_property("constant", FLAT_COLOR)
    require(mel.connect_material_property(color, "", unreal.MaterialProperty.MP_BASE_COLOR),
            "connect M_QA_Flat base color")


def textured_base_color(material):
    mel = unreal.MaterialEditingLibrary
    texture = require(unreal.EditorAssetLibrary.load_asset(ENGINE_TEXTURE), "load " + ENGINE_TEXTURE)
    sample = mel.create_material_expression(material, unreal.MaterialExpressionTextureSample, -300, 0)
    sample.set_editor_property("texture", texture)
    require(mel.connect_material_property(sample, "RGB", unreal.MaterialProperty.MP_BASE_COLOR),
            "connect M_QA_Textured base color")


def spawn_mesh(actors, label, shape, location, scale, folder, material):
    mesh = require(unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/" + shape), "load " + shape)
    actor = require(actors.spawn_actor_from_class(unreal.StaticMeshActor, unreal.Vector(*location)),
                    "spawn " + label)
    actor.set_actor_label(label)
    actor.set_actor_scale3d(unreal.Vector(*scale))
    if folder:
        actor.set_folder_path(folder)
    component = actor.static_mesh_component
    require(component.set_static_mesh(mesh), "set_static_mesh " + label)
    component.set_material(0, material)


def discard_partial_content(level_created):
    """Delete /Game/UEAgentQADemo: no partial content stays.

    Only if this run already created its own level, a blank map is opened first (without
    saving) to unload it; otherwise the level that was open is left as it is.
    """
    if level_created:
        unreal.EditorLoadingAndSavingUtils.new_blank_map(False)
    if unreal.EditorAssetLibrary.does_directory_exist(ROOT):
        require(unreal.EditorAssetLibrary.delete_directory(ROOT), "delete_directory " + ROOT)


def main():
    if unreal.EditorAssetLibrary.does_directory_exist(ROOT):
        require(unreal.EditorAssetLibrary.delete_directory(ROOT), "delete_directory " + ROOT)
    progress = {"level_created": False}
    try:
        build(progress)
    except Exception:
        discard_partial_content(progress["level_created"])
        raise


def build(progress):
    materials = {
        "flat": new_material("M_QA_Flat", flat_base_color),
        "textured": new_material("M_QA_Textured", textured_base_color),
    }
    levels = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    require(levels.new_level(LEVEL, False), "new_level " + LEVEL)
    progress["level_created"] = True
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    for label, shape, location, scale, folder, material_key in MESH_ACTORS:
        spawn_mesh(actors, label, shape, location, scale, folder, materials[material_key])
    sun = require(actors.spawn_actor_from_class(
        unreal.DirectionalLight, unreal.Vector(0.0, 0.0, 500.0),
        unreal.Rotator(roll=0.0, pitch=-45.0, yaw=30.0)), "spawn QA_Sun")
    sun.set_actor_label("QA_Sun")
    sun.set_folder_path("QA/Lighting")
    require(levels.save_current_level(), "save_current_level")
    unreal.log("build_demo_level: OK, %s with %d actors" % (LEVEL, len(MESH_ACTORS) + 1))


main()
