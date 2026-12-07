# Clean Export: the Quick Access armature and its meshes without Blender number suffixes.
# Export Clean FBX renames object, mesh and material names for the export, then restores them.
# Export Scene writes a new .blend, and a new Blender strips the suffixes in that file.
# Bone names stay as they are: avatar rigs use names like "Breast_L.001", and
# Unity setups, outfits and animations find bones by these names.

import contextlib
import math
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import bpy
from bpy.types import (
    ID,
    ArmatureModifier,
    Context,
    Image,
    Mesh,
    Object,
    Operator,
    Scene,
    ShaderNodeTexImage,
    UILayout,
    ViewLayer,
)
from bpy_extras.io_utils import ExportHelper

from .bone_transforms.unit_scale import armature_world_scale
from .common import OpResult, armature_data, nyarc_props, register_classes, scene_of, unregister_classes

if TYPE_CHECKING:
    from bpy.stub_internal.rna_enums import ObjectModeItems
    from bpy.types import bpy_prop_collection

# Pose history keeps its data on a hidden mesh with an Armature modifier.
# That mesh must not go into the exported avatar.
POSE_HISTORY_NAME_TAG = "VRCAT_PoseHistory"
_NUMBER_SUFFIX = re.compile(r"\.\d+$")

FbxScale = Literal["FBX_SCALE_NONE", "FBX_SCALE_ALL"]


@dataclass(frozen=True)
class _BadScale:
    scale: float


@dataclass(frozen=True)
class _Rename:
    item: ID
    old_name: str
    # Datablock that had the clean name. It has a temporary name until the export ends.
    blocker: ID | None
    blocker_name: str


def strip_numeric_suffix(name: str) -> str:
    """Return name without Blender number suffix: "Body.001" gives "Body"."""
    return _NUMBER_SUFFIX.sub("", name)


def _quick_armature(context: Context) -> Object | None:
    armature = nyarc_props(context).bone_armature_object
    return armature if armature and armature.type == "ARMATURE" else None


def _fbx_scale_option(armature: Object) -> FbxScale | _BadScale:
    """Return FBX scale option that gives Unity an armature at scale 1."""
    scale, is_uniform = armature_world_scale(armature)
    if not is_uniform or scale <= 0.0:
        return _BadScale(scale)
    # A cm rig (FBX from Unity, object scale 0.01) needs FBX_SCALE_NONE.
    # Then the file is in cm and the root scale of 100 cancels the object scale.
    # A metre rig (object scale 1.0) needs FBX_SCALE_ALL, as CATS uses.
    # With the wrong option, Unity gets the armature at scale 0.01 or 100.
    # Only the power of ten counts, so a 5 % fit scale (0.0105) stays in the export.
    match round(math.log10(scale)):
        case -2:
            return "FBX_SCALE_NONE"
        case 0:
            return "FBX_SCALE_ALL"
        case _:
            return _BadScale(scale)


def _absolute_path(img: Image) -> str:
    return bpy.path.abspath(img.filepath, library=img.library)  # pyright: ignore[reportUnknownMemberType] -- stub leaves path untyped


def _images_not_embedded(meshes: list[Object]) -> list[str]:
    """Return names of material images that the FBX export cannot embed as they look in Blender.

    The FBX exporter embeds the packed data or the file on disk.
    An image without both, or with unsaved paint, arrives in Unity missing or old.
    """
    materials = [slot.material for obj in meshes for slot in obj.material_slots if slot.material]
    trees = [mat.node_tree for mat in materials if mat.use_nodes]
    images: dict[str, Image] = {}
    for node in (node for tree in trees if tree for node in tree.nodes):
        if isinstance(node, ShaderNodeTexImage) and node.image:
            images.setdefault(node.image.name, node.image)
    problems: list[str] = []
    for name, img in images.items():
        if img.is_dirty:
            problems.append(f"{name} (unsaved changes)")
        elif img.packed_file is None and not os.path.isfile(_absolute_path(img)):
            problems.append(f"{name} (no file, not packed)")
    return problems


def _child_meshes(parent: Object, scene: Scene) -> list[Object]:
    """Return meshes parented to parent or to its child meshes, depth first."""
    meshes: list[Object] = []
    for obj in scene.objects:
        if obj.parent == parent and obj.type == "MESH":
            meshes += [obj, *_child_meshes(obj, scene)]
    return meshes


def _export_meshes(armature: Object, scene: Scene) -> list[Object]:
    """Return child meshes, then meshes that use armature only through an Armature modifier.

    Pose history storage meshes stay out.
    """
    tree = _child_meshes(armature, scene)
    linked = [
        obj
        for obj in scene.objects
        if obj.type == "MESH"
        and obj not in tree
        and any(isinstance(mod, ArmatureModifier) and mod.object == armature for mod in obj.modifiers)
    ]
    return [obj for obj in tree + linked if POSE_HISTORY_NAME_TAG not in obj.name]


def _strip_name(item: ID, ids: "bpy_prop_collection[Any]", renames: list[_Rename]) -> None:
    """Give item its name without number suffix, and add the rename to renames."""
    clean = strip_numeric_suffix(item.name)
    if clean == item.name:
        return
    index = ids.find(clean)
    blocker: ID | None = ids[index] if index >= 0 else None
    blocker_name = ""
    if blocker is not None:
        tmp = f"__nyarc_tmp_{len(renames):04d}__"
        blocker_name = blocker.name
        blocker.name = tmp
        if blocker.name != tmp:
            return
    old_name = item.name
    item.name = clean
    if item.name == clean:
        renames.append(_Rename(item, old_name, blocker, blocker_name))
        return
    # Blender gave item a suffix again, so both names go back.
    item.name = old_name
    if blocker is not None:
        blocker.name = blocker_name


def _strip_names(armature: Object, meshes: list[Object], renames: list[_Rename]) -> None:
    """Strip suffixes from armature data, mesh data and materials, then from object names."""
    items: list[tuple[ID, bpy_prop_collection[Any]]] = [(armature_data(armature), bpy.data.armatures)]
    for obj in meshes:
        if isinstance(obj.data, Mesh):
            items.append((obj.data, bpy.data.meshes))
        items += [(slot.material, bpy.data.materials) for slot in obj.material_slots if slot.material]
    items += [(obj, bpy.data.objects) for obj in (armature, *meshes)]
    for item, ids in items:
        _strip_name(item, ids, renames)


def _show_and_select(objects: list[Object], view_layer: ViewLayer) -> list[tuple[Object, bool, bool, bool]]:
    """Show and select only objects. Return their old (object, hide_viewport, hide_select, hidden) state."""
    # Hidden or unselectable objects ignore select_set(True), so they show for the export.
    shown = [(obj, obj.hide_viewport, obj.hide_select, obj.hide_get()) for obj in objects]
    for obj, _, _, hidden in shown:
        obj.hide_viewport = obj.hide_select = False
        if hidden:
            obj.hide_set(state=False)
    for obj in view_layer.objects:
        obj.select_set(state=False)
    for obj in objects:
        # An object in an excluded collection cannot be selected.
        with contextlib.suppress(RuntimeError):
            obj.select_set(state=True)
    return shown


def _write_fbx(filepath: str, scale_option: FbxScale) -> None:
    # Settings match CATS Blender Plugin and Avatar Toolkit for VRChat and Unity.
    # Modifiers stay unapplied and custom properties stay out, as CATS expects.
    # Unity computes normals itself, so smoothing is off.
    # COPY path mode with embed_textures puts images into the FBX, so Unity "Extract Textures" finds them.
    # Blender ignores embed_textures in every other path mode.
    # NULL armature node type gives a cleaner rig import in Unity.
    bpy.ops.export_scene.fbx(
        filepath=filepath,
        use_selection=True,
        axis_forward="-Z",
        axis_up="Y",
        global_scale=1.0,
        apply_unit_scale=True,
        apply_scale_options=scale_option,
        object_types={"ARMATURE", "MESH", "EMPTY", "OTHER"},
        use_mesh_modifiers=False,
        mesh_smooth_type="OFF",
        use_mesh_edges=False,
        use_tspace=False,
        use_custom_props=False,
        add_leaf_bones=False,
        primary_bone_axis="Y",
        secondary_bone_axis="X",
        use_armature_deform_only=False,
        armature_nodetype="NULL",
        bake_anim=False,
        path_mode="COPY",
        embed_textures=True,
        batch_mode="OFF",
    )


def _export_fbx(
    context: Context, filepath: str, armature: Object, meshes: list[Object], scale: FbxScale
) -> int:
    """Export armature and meshes with clean names. Return count of stripped names.

    Names, visibility and mode return to their old state after the export.
    """
    view_layer = context.view_layer
    assert view_layer is not None
    renames: list[_Rename] = []
    shown: list[tuple[Object, bool, bool, bool]] = []
    try:
        _strip_names(armature, meshes, renames)
        previous_active = view_layer.objects.active
        previous_selected = {obj for obj in view_layer.objects if obj.select_get()}
        # The FBX export needs Object mode.
        previous_mode: ObjectModeItems | None = None
        if previous_active and previous_active.mode != "OBJECT":
            previous_mode = previous_active.mode
            bpy.ops.object.mode_set(mode="OBJECT")
        shown = _show_and_select([armature, *meshes], view_layer)
        view_layer.objects.active = armature
        _write_fbx(filepath, scale)
        for obj in view_layer.objects:
            obj.select_set(state=obj in previous_selected)
        view_layer.objects.active = previous_active
        return len(renames)
    finally:
        for obj, hide_viewport, hide_select, hidden in shown:
            obj.hide_viewport = hide_viewport
            obj.hide_select = hide_select
            if hidden:
                obj.hide_set(state=True)
        # Each item frees the clean name before its blocker takes it back.
        for rename in reversed(renames):
            rename.item.name = rename.old_name
            if rename.blocker is not None:
                rename.blocker.name = rename.blocker_name
        if previous_mode is not None:
            bpy.ops.object.mode_set(mode=previous_mode)


class EXPORT_OT_export_clean_fbx(Operator, ExportHelper):  # pyright: ignore[reportIncompatibleMethodOverride] -- ExportHelper stub returns None from check and invoke
    bl_idname = "export.nyarc_clean_fbx"
    bl_label = "Export Clean FBX (CATS-Style)"
    bl_description = (
        "Export armature + child meshes as FBX with CATS/Avatar Toolkit-compatible settings "
        "and .001/.016-style suffixes stripped. Names are renamed temporarily and restored after export"
    )
    bl_options = {"REGISTER"}

    filename_ext = ".fbx"
    if TYPE_CHECKING:
        filepath: str
        filter_glob: str
    else:
        filter_glob: bpy.props.StringProperty(default="*.fbx", options={"HIDDEN"})

    @classmethod
    def poll(cls, context: Context) -> bool:
        return _quick_armature(context) is not None

    def execute(self, context: Context) -> OpResult:
        armature = _quick_armature(context)
        if armature is None:
            self.report({"ERROR"}, "No armature selected in Quick Access.")
            return {"CANCELLED"}
        scale = _fbx_scale_option(armature)
        if isinstance(scale, _BadScale):
            self.report(
                {"ERROR"},
                f"Armature '{armature.name}' has scale {scale.scale:.4g}. "
                "Export needs scale 1.0 (metre rig) or 0.01 (cm rig), the same on all axes. "
                "Apply the scale (Object > Apply > Scale) and export again.",
            )
            return {"CANCELLED"}
        meshes = _export_meshes(armature, scene_of(context))
        stripped = _export_fbx(context, self.filepath, armature, meshes, scale)
        missing = _images_not_embedded(meshes)
        if missing:
            self.report(
                {"WARNING"},
                f"Clean FBX exported, but {len(missing)} texture(s) are not embedded as seen in "
                f"Blender: {', '.join(missing)}. Save or pack them (Image > Save / Pack) and export again.",
            )
        else:
            self.report({"INFO"}, f"Clean FBX exported ({stripped} name(s) stripped). {self.filepath}")
        return {"FINISHED"}


# The new Blender runs this script after it opens the exported file. The script links objects
# to the scene, strips number suffixes from datablock names, saves the file and writes a log.
# It runs without the addon, so it has its own copy of the suffix rule.
BOOTSTRAP_SCRIPT = r"""
import bpy
import os
import re
import sys
import traceback

LOG_PATH = os.path.join(os.path.dirname(bpy.data.filepath), "clean_export_log.txt")
_log_lines = []

def log(msg):
    line = f"[Nyarc Clean Export] {msg}"
    _log_lines.append(line)
    print(line)

def flush_log():
    try:
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(_log_lines) + "\n")
    except Exception as e:
        print(f"[Nyarc Clean Export] Failed to write log: {e}")

try:
    log(f"Bootstrap started. File: {bpy.data.filepath}")
    log(f"Blender version: {bpy.app.version_string}")

    # --- Stats before ---
    log(f"Pre-link counts: objects={len(bpy.data.objects)} "
        f"meshes={len(bpy.data.meshes)} armatures={len(bpy.data.armatures)} "
        f"materials={len(bpy.data.materials)} scenes={len(bpy.data.scenes)}")

    scene = bpy.context.scene
    log(f"Active scene: '{scene.name}'")
    master_coll = scene.collection

    # --- 1. Link orphan objects to master collection ---
    linked_count = 0
    already_count = 0
    for obj in list(bpy.data.objects):
        if obj.name not in master_coll.objects and not any(
            obj.name in c.objects for c in bpy.data.collections
        ):
            try:
                master_coll.objects.link(obj)
                linked_count += 1
                log(f"  Linked '{obj.name}' ({obj.type}) to scene")
            except Exception as e:
                log(f"  FAILED to link '{obj.name}': {e}")
        else:
            already_count += 1
    log(f"Linking done: {linked_count} newly linked, {already_count} already in a collection")

    # --- 2. Strip suffixes ---
    pattern = re.compile(r"\.\d+$")

    def strip_collection(coll, label):
        renamed = 0
        skipped = 0
        # Build a set of all current names BEFORE any rename so we don't
        # accidentally consider a name "free" that another item is about to take.
        existing = {item.name for item in coll}
        targets = []
        for item in coll:
            new_name = pattern.sub("", item.name)
            if new_name != item.name:
                targets.append((item, new_name))
        for item, new_name in targets:
            if new_name in existing and new_name != item.name:
                log(f"  [{label}] SKIP '{item.name}' -> '{new_name}' (collision)")
                skipped += 1
                continue
            existing.discard(item.name)
            item.name = new_name
            existing.add(item.name)
            log(f"  [{label}] '{item.name}' (was suffix-stripped)")
            renamed += 1
        return renamed, skipped

    total_renamed = 0
    for coll, label in (
        (bpy.data.meshes, "mesh"),
        (bpy.data.armatures, "armature_data"),
        (bpy.data.materials, "material"),
        (bpy.data.actions, "action"),
        (bpy.data.objects, "object"),
        (bpy.data.collections, "collection"),
        (bpy.data.scenes, "scene"),
    ):
        try:
            r, s = strip_collection(coll, label)
            log(f"{label}: renamed={r} skipped={s}")
            total_renamed += r
        except Exception as e:
            log(f"{label}: ERROR {e}")
            log(traceback.format_exc())

    # Shape key (Key) datablocks need separate handling because their name
    # often references the mesh name pattern
    try:
        shape_key_renamed = 0
        for key in bpy.data.shape_keys:
            new_name = pattern.sub("", key.name)
            if new_name != key.name:
                key.name = new_name
                shape_key_renamed += 1
        log(f"shape_keys: renamed={shape_key_renamed}")
    except Exception as e:
        log(f"shape_keys: ERROR {e}")

    # Bones and vertex groups keep their names. Avatar rigs use names like
    # 'Breast_L.001', and Unity setups and outfits find bones by these names.

    log(f"TOTAL datablock renames: {total_renamed}")

    # --- 3. Save the cleaned file ---
    try:
        bpy.ops.wm.save_mainfile()
        log(f"Saved cleaned file: {bpy.data.filepath}")
    except Exception as e:
        log(f"Save failed: {e}")

    log("Bootstrap complete.")

except Exception as e:
    log(f"FATAL: {e}")
    log(traceback.format_exc())
finally:
    flush_log()
"""


def _datablocks(objects: list[Object]) -> set[ID]:
    """Return objects with their data, shape keys and materials."""
    blocks: set[ID] = set()
    for obj in objects:
        data = obj.data
        keys = data.shape_keys if isinstance(data, Mesh) else None
        materials = [slot.material for slot in obj.material_slots]
        blocks.update(block for block in (obj, data, keys, *materials) if block is not None)
    return blocks


def _launch(args: list[str]) -> None:
    # The new Blender keeps running when this Blender closes.
    if sys.platform == "win32":
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(args, creationflags=0x00000008 | 0x00000200, close_fds=True)
    else:
        subprocess.Popen(args, start_new_session=True)


def _write_and_launch(temp_dir: str, blend_path: str, datablocks: set[ID]) -> str | None:
    """Write the .blend and its bootstrap script, then open them in a new Blender. Return error text."""
    bootstrap_path = os.path.join(temp_dir, "rename_bootstrap.py")
    step = "bootstrap script"
    try:
        with open(bootstrap_path, "w", encoding="utf-8") as file:
            file.write(BOOTSTRAP_SCRIPT)
        step = ".blend file"
        bpy.data.libraries.write(blend_path, datablocks, fake_user=True, path_remap="ABSOLUTE")  # pyright: ignore[reportUnknownMemberType] -- stub leaves set item type open
    except OSError as error:
        return f"Failed to write {step}: {error}"
    blender = bpy.app.binary_path
    if not blender or not os.path.exists(blender):
        return f"Could not locate Blender executable. File saved at: {blend_path}"
    try:
        _launch([blender, blend_path, "--python", bootstrap_path])
    except OSError as error:
        return f"Failed to launch new Blender ({error}). File saved at: {blend_path}"
    return None


class EXPORT_OT_create_clean_scene(Operator):
    bl_idname = "export.create_clean_scene"
    bl_label = "Open Clean Export in New Blender"
    bl_description = (
        "Save selected armature + child meshes to a new .blend file with "
        ".001/.016-style suffixes stripped, then launch in a new Blender window"
    )
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context: Context) -> bool:
        return _quick_armature(context) is not None

    def execute(self, context: Context) -> OpResult:
        armature = _quick_armature(context)
        if armature is None:
            self.report({"ERROR"}, "No armature selected in Quick Access.")
            return {"CANCELLED"}
        objects = [armature, *_export_meshes(armature, scene_of(context))]
        datablocks = _datablocks(objects)
        safe_name = re.sub(r"[^A-Za-z0-9_\-]", "_", strip_numeric_suffix(armature.name)) or "Armature"
        temp_dir = os.path.join(tempfile.gettempdir(), "nyarc_clean_export")
        os.makedirs(temp_dir, exist_ok=True)
        error = _write_and_launch(temp_dir, os.path.join(temp_dir, f"{safe_name}_Export.blend"), datablocks)
        if error:
            self.report({"ERROR"}, error)
            return {"CANCELLED"}
        suffixes = sum(1 for obj in objects if strip_numeric_suffix(obj.name) != obj.name)
        log_path = os.path.join(temp_dir, "clean_export_log.txt")
        self.report(
            {"INFO"},
            f"Launched new Blender ({len(objects)} objs, {len(datablocks)} datablocks, "
            f"{suffixes} suffixes). Log: {log_path}",
        )
        return {"FINISHED"}


def draw_ui(layout: UILayout, context: Context) -> None:
    armature = nyarc_props(context).bone_armature_object
    if not armature:
        layout.label(text="Select an armature in Quick Access above.", icon="INFO")
        return

    # Preview of names. It lists parented meshes only, pose history storage included.
    box = layout.box()
    box.label(text="Objects to copy:", icon="OUTLINER_OB_ARMATURE")
    col = box.column(align=True)
    objects = [armature, *_child_meshes(armature, scene_of(context))]
    for obj in objects:
        row = col.row(align=True)
        row.label(text=obj.name, icon="DOT")
        if strip_numeric_suffix(obj.name) != obj.name:
            row.label(text=f"→ {strip_numeric_suffix(obj.name)}")
    if all(strip_numeric_suffix(obj.name) == obj.name for obj in objects):
        box.row().label(text="No suffixes found — names already clean.", icon="INFO")

    layout.separator(factor=0.5)
    row = layout.row(align=True)
    row.scale_y = 1.6
    row.operator(EXPORT_OT_export_clean_fbx.bl_idname, text="Export Clean FBX", icon="EXPORT")
    row.operator(EXPORT_OT_create_clean_scene.bl_idname, text="Export Scene", icon="SCENE_DATA")
    info = layout.column(align=True)
    info.scale_y = 0.8
    info.label(text="FBX: CATS/Avatar Toolkit-compatible, clean names, textures embedded.", icon="INFO")
    scene_text = f"Scene: opens {strip_numeric_suffix(armature.name)}_Export.blend in new Blender."
    info.label(text=scene_text, icon="INFO")


_CLASSES = (EXPORT_OT_create_clean_scene, EXPORT_OT_export_clean_fbx)


def register() -> None:
    register_classes(_CLASSES)


def unregister() -> None:
    unregister_classes(_CLASSES)
