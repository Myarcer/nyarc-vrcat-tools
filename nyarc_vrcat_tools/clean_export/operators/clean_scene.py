# Clean Export Scene Operator
# Writes selected armature + child meshes to a fresh temp .blend file,
# strips .001/.016-style numeric suffixes from object, mesh and material names,
# then opens that file in a new Blender process.
# Bone names stay as they are: avatar rigs use names like 'Breast_L.001', and
# Unity setups, outfits and animations find bones by these names.

import bpy
import math
import os
import sys
import re
import tempfile
import subprocess
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper
from bpy.props import StringProperty

from ..utils.name_cleaner import strip_numeric_suffix
from ...bone_transforms.utils.unit_scale import armature_world_scale

# Pose history keeps its data on a hidden mesh with an Armature modifier.
# That mesh must not go into the exported avatar.
POSE_HISTORY_NAME_TAG = "VRCAT_PoseHistory"


def _fbx_scale_option(armature_obj):
    """Return (apply_scale_options, armature_scale) that give Unity an armature at scale 1.

    apply_scale_options is None when no FBX option can give scale 1.
    """
    scale, is_uniform = armature_world_scale(armature_obj)
    if not is_uniform or scale <= 0.0:
        return None, scale
    # A cm rig (FBX from Unity, object scale 0.01) needs FBX_SCALE_NONE.
    # Then the file is in cm and the root scale of 100 cancels the object scale.
    # A metre rig (object scale 1.0) needs FBX_SCALE_ALL, as CATS uses.
    # With the wrong option, Unity gets the armature at scale 0.01 or 100.
    # Only the power of ten counts, so a 5 % fit scale (0.0105) stays in the export.
    exponent = round(math.log10(scale))
    return {-2: 'FBX_SCALE_NONE', 0: 'FBX_SCALE_ALL'}.get(exponent), scale


def _images_not_embedded(meshes):
    """Return names of material images that the FBX export cannot embed as they look in Blender.

    The FBX exporter embeds the packed data or the file on disk.
    An image without both, or with unsaved paint, arrives in Unity missing or old.
    """
    problems = []
    seen = set()
    for obj in meshes:
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or not mat.use_nodes or mat.node_tree is None:
                continue
            for node in mat.node_tree.nodes:
                img = getattr(node, 'image', None) if node.type == 'TEX_IMAGE' else None
                if img is None or img.name in seen:
                    continue
                seen.add(img.name)
                if img.is_dirty:
                    problems.append(f"{img.name} (unsaved changes)")
                elif img.packed_file is None and not os.path.isfile(
                        bpy.path.abspath(img.filepath, library=img.library)):
                    problems.append(f"{img.name} (no file, not packed)")
    return problems


def _get_mesh_children_recursive(armature_obj, scene):
    """Find all mesh objects belonging to armature_obj in the scene.

    Includes:
    - meshes parented to the armature (or to any of its child meshes)
    - meshes that reference the armature via an Armature modifier but are
      not directly parented (common when built outside of 'Parent with
      Armature Deform' workflow)
    Pose history storage meshes are left out.
    """
    meshes = []
    seen = set()

    def recurse_children(parent):
        for obj in scene.objects:
            if obj.parent == parent and obj.type == 'MESH' and obj not in seen:
                seen.add(obj)
                if POSE_HISTORY_NAME_TAG not in obj.name:
                    meshes.append(obj)
                recurse_children(obj)

    recurse_children(armature_obj)

    # Also pick up meshes linked via Armature modifier (no parent relationship)
    for obj in scene.objects:
        if obj.type != 'MESH' or obj in seen or POSE_HISTORY_NAME_TAG in obj.name:
            continue
        for mod in obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object == armature_obj:
                seen.add(obj)
                meshes.append(obj)
                break

    return meshes


# Bootstrap script written into the temp file's directory and passed to the
# new Blender process via --python. After the file loads it:
#   1. Links every orphan object to the active scene's master collection
#   2. Restores parent relationships
#   3. Renames every datablock to strip trailing .NNN suffixes
#   4. Saves the .blend so re-opens are clean
#   5. Writes a detailed log next to the .blend file
BOOTSTRAP_SCRIPT = r'''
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
'''


class EXPORT_OT_create_clean_scene(Operator):
    """Write selected armature + meshes to a new .blend, strip suffixes, open in new Blender."""

    bl_idname = "export.create_clean_scene"
    bl_label = "Open Clean Export in New Blender"
    bl_description = (
        "Save selected armature + child meshes to a new .blend file with "
        ".001/.016-style suffixes stripped, then launch in a new Blender window"
    )
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if props is None:
            return False
        armature = getattr(props, 'bone_armature_object', None)
        return armature is not None and armature.type == 'ARMATURE'

    def execute(self, context):
        props = context.scene.nyarc_tools_props
        source_armature = props.bone_armature_object

        if source_armature is None or source_armature.type != 'ARMATURE':
            self.report({'ERROR'}, "No armature selected in Quick Access.")
            return {'CANCELLED'}

        meshes = _get_mesh_children_recursive(source_armature, context.scene)
        all_objects = [source_armature] + meshes

        datablocks = set()
        for obj in all_objects:
            datablocks.add(obj)
            if obj.data is not None:
                datablocks.add(obj.data)
            for slot in getattr(obj, 'material_slots', []):
                if slot.material is not None:
                    datablocks.add(slot.material)
            if obj.type == 'MESH' and obj.data and obj.data.shape_keys is not None:
                datablocks.add(obj.data.shape_keys)

        clean_arm_name = strip_numeric_suffix(source_armature.name)
        safe_name = re.sub(r'[^A-Za-z0-9_\-]', '_', clean_arm_name) or "Armature"

        temp_dir = os.path.join(tempfile.gettempdir(), "nyarc_clean_export")
        os.makedirs(temp_dir, exist_ok=True)
        temp_blend = os.path.join(temp_dir, f"{safe_name}_Export.blend")
        bootstrap_path = os.path.join(temp_dir, "rename_bootstrap.py")

        try:
            with open(bootstrap_path, 'w', encoding='utf-8') as f:
                f.write(BOOTSTRAP_SCRIPT)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to write bootstrap script: {e}")
            return {'CANCELLED'}

        try:
            bpy.data.libraries.write(
                temp_blend,
                datablocks,
                fake_user=True,
                path_remap='ABSOLUTE',
            )
        except Exception as e:
            self.report({'ERROR'}, f"Failed to write .blend file: {e}")
            return {'CANCELLED'}

        blender_exe = bpy.app.binary_path
        if not blender_exe or not os.path.exists(blender_exe):
            self.report(
                {'ERROR'},
                f"Could not locate Blender executable. File saved at: {temp_blend}",
            )
            return {'CANCELLED'}

        try:
            popen_kwargs = {}
            if sys.platform.startswith('win'):
                popen_kwargs['creationflags'] = 0x00000008 | 0x00000200
                popen_kwargs['close_fds'] = True
            else:
                popen_kwargs['start_new_session'] = True

            subprocess.Popen(
                [blender_exe, temp_blend, "--python", bootstrap_path],
                **popen_kwargs,
            )
        except Exception as e:
            self.report(
                {'ERROR'},
                f"Failed to launch new Blender ({e}). File saved at: {temp_blend}",
            )
            return {'CANCELLED'}

        suffix_count = sum(
            1 for obj in all_objects if strip_numeric_suffix(obj.name) != obj.name
        )
        log_path = os.path.join(temp_dir, "clean_export_log.txt")
        # Print to console too so user sees it without opening the file
        print(f"[Nyarc Clean Export] Wrote {len(datablocks)} datablocks to: {temp_blend}")
        print(f"[Nyarc Clean Export] Bootstrap log will be at: {log_path}")
        print(f"[Nyarc Clean Export] Launching: {blender_exe} {temp_blend}")
        self.report(
            {'INFO'},
            f"Launched new Blender ({len(all_objects)} objs, {len(datablocks)} datablocks, "
            f"{suffix_count} suffixes). Log: {log_path}",
        )
        return {'FINISHED'}


class EXPORT_OT_export_clean_fbx(Operator, ExportHelper):
    """Export selected armature + meshes as FBX (CATS/Avatar Toolkit-style settings) with .001 suffixes stripped."""

    bl_idname = "export.nyarc_clean_fbx"
    bl_label = "Export Clean FBX (CATS-Style)"
    bl_description = (
        "Export armature + child meshes as FBX with CATS/Avatar Toolkit-compatible settings "
        "and .001/.016-style suffixes stripped. Names are renamed temporarily and restored after export"
    )
    bl_options = {'REGISTER'}

    filename_ext = ".fbx"
    filter_glob: StringProperty(default="*.fbx", options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if props is None:
            return False
        armature = getattr(props, 'bone_armature_object', None)
        return armature is not None and armature.type == 'ARMATURE'

    def execute(self, context):
        props = context.scene.nyarc_tools_props
        source_armature = props.bone_armature_object

        if source_armature is None or source_armature.type != 'ARMATURE':
            self.report({'ERROR'}, "No armature selected in Quick Access.")
            return {'CANCELLED'}

        scale_option, armature_scale = _fbx_scale_option(source_armature)
        if scale_option is None:
            self.report(
                {'ERROR'},
                f"Armature '{source_armature.name}' has scale {armature_scale:.4g}. "
                f"Export needs scale 1.0 (metre rig) or 0.01 (cm rig), the same on all axes. "
                f"Apply the scale (Object > Apply > Scale) and export again.",
            )
            return {'CANCELLED'}

        meshes = _get_mesh_children_recursive(source_armature, context.scene)
        all_objects = [source_armature] + meshes

        # datablock_renames: [(item, old_name, blocker_item_or_None, blocker_old_or_None), ...]
        # For global datablocks (objects, meshes, armatures, materials) where a clean-name
        # blocker might exist that needs a temporary rename to make room.
        datablock_renames = []
        processed_ids = set()

        # vis_overrides: [(obj, hide_viewport, hide_select, was_hidden_vl), ...]
        # Saved so we can restore after export even if export raises an exception.
        vis_overrides = []

        def try_rename_datablock(item, global_coll):
            if id(item) in processed_ids:
                return
            processed_ids.add(id(item))
            clean = strip_numeric_suffix(item.name)
            if clean == item.name:
                return
            blocker_item = global_coll.get(clean)
            blocker_old = None
            if blocker_item is not None and blocker_item is not item:
                tmp = f"__nyarc_tmp_{len(datablock_renames):04d}__"
                old_b = blocker_item.name
                blocker_item.name = tmp
                if blocker_item.name != tmp:
                    return  # can't move blocker, give up
                blocker_old = old_b
            old = item.name
            item.name = clean
            if item.name == clean:
                datablock_renames.append((item, old, blocker_item if blocker_old else None, blocker_old))
            else:
                # Blender re-suffixed it; undo blocker move
                item.name = old
                if blocker_item and blocker_old:
                    blocker_item.name = blocker_old

        try:
            # 1. Bones keep their names. Avatar rigs use names like 'Breast_L.001',
            #    and Unity setups, outfits and animations find bones by these names.

            # 2. Armature data block
            try_rename_datablock(source_armature.data, bpy.data.armatures)

            # 3. Mesh data + materials (deduplicated via processed_ids)
            for obj in meshes:
                if obj.data:
                    try_rename_datablock(obj.data, bpy.data.meshes)
                for slot in getattr(obj, 'material_slots', []):
                    if slot.material:
                        try_rename_datablock(slot.material, bpy.data.materials)

            # 4. Object names last (most visible in FBX node names)
            for obj in all_objects:
                try_rename_datablock(obj, bpy.data.objects)

            # 5. Select only export objects.
            # Temporarily clear hide_viewport / hide_select / per-vl hide so that
            # select_set(True) doesn't silently no-op for objects the user hid or
            # made non-selectable in the outliner.
            prev_active = context.view_layer.objects.active
            prev_selected = [(o, o.select_get()) for o in context.scene.objects]

            # Switch to Object Mode if needed — bpy.ops.export_scene.fbx
            # requires it, and we can't select objects from Edit/Pose mode.
            prev_mode = None
            if context.active_object and context.active_object.mode != 'OBJECT':
                prev_mode = context.active_object.mode
                bpy.ops.object.mode_set(mode='OBJECT')

            for obj in all_objects:
                old_vp = obj.hide_viewport
                old_sel = obj.hide_select
                try:
                    old_vl = obj.hide_get()
                except Exception:
                    old_vl = False
                obj.hide_viewport = False
                obj.hide_select = False
                if old_vl:
                    try:
                        obj.hide_set(False)
                    except Exception:
                        pass
                vis_overrides.append((obj, old_vp, old_sel, old_vl))

            for o in context.view_layer.objects:
                o.select_set(False)
            for obj in all_objects:
                try:
                    obj.select_set(True)
                except RuntimeError:
                    pass  # object excluded from view layer — skip gracefully
            context.view_layer.objects.active = source_armature

            # 6. Export FBX — settings matched to CATS Blender Plugin / Avatar Toolkit
            # for VRChat/Unity compatibility.
            # Reference: github.com/teamneoneko/Cats-Blender-Plugin (blender-42 branch)
            #            git.disroot.org/Neoneko/Avatar-Toolkit
            # Key CATS-style settings:
            #   bake_anim=False           → no animation bake (avatar export, not anim)
            #   apply_scale_options       → FBX_SCALE_ALL (CATS default) on a metre rig,
            #                               FBX_SCALE_NONE on a cm rig, see _fbx_scale_option
            #   use_mesh_modifiers=False   → CATS expects modifiers already applied
            #   use_custom_props=False     → CATS doesn't export custom properties
            #   mesh_smooth_type='OFF'     → Unity computes normals itself
            #   path_mode='COPY' + embed_textures=True → images go into the FBX, so
            #                               Unity "Extract Textures" finds them. Blender
            #                               ignores embed_textures in every other path mode.
            #   armature_nodetype='NULL'   → cleaner rig import in Unity
            #   object_types includes 'OTHER' → matches CATS behavior
            bpy.ops.export_scene.fbx(
                filepath=self.filepath,
                use_selection=True,
                axis_forward='-Z',
                axis_up='Y',
                global_scale=1.0,
                apply_unit_scale=True,
                apply_scale_options=scale_option,
                object_types={'ARMATURE', 'MESH', 'EMPTY', 'OTHER'},
                use_mesh_modifiers=False,
                mesh_smooth_type='OFF',
                use_mesh_edges=False,
                use_tspace=False,
                use_custom_props=False,
                add_leaf_bones=False,
                primary_bone_axis='Y',
                secondary_bone_axis='X',
                use_armature_deform_only=False,
                armature_nodetype='NULL',
                bake_anim=False,
                path_mode='COPY',
                embed_textures=True,
                batch_mode='OFF',
            )

            # Restore selection
            for o, sel in prev_selected:
                try:
                    o.select_set(sel)
                except Exception:
                    pass
            try:
                context.view_layer.objects.active = prev_active
            except Exception:
                pass

            renamed_count = len(
                [r for r in datablock_renames if not (r[1] or "").startswith("__nyarc_tmp_")]
            )
            missing = _images_not_embedded(meshes)
            if missing:
                self.report(
                    {'WARNING'},
                    f"Clean FBX exported, but {len(missing)} texture(s) are not embedded as seen in "
                    f"Blender: {', '.join(missing)}. Save or pack them (Image > Save / Pack) and export again.",
                )
                return {'FINISHED'}
            self.report(
                {'INFO'},
                f"Clean FBX exported ({renamed_count} name(s) stripped). {self.filepath}",
            )
            return {'FINISHED'}

        finally:
            # Restore visibility/selectability overrides
            for obj, old_vp, old_sel, old_vl in vis_overrides:
                try:
                    obj.hide_viewport = old_vp
                    obj.hide_select = old_sel
                    if old_vl:
                        obj.hide_set(True)
                except Exception:
                    pass

            # Restore datablock renames in reverse: free clean name first, then restore blocker
            for item, old, blocker_item, blocker_old in reversed(datablock_renames):
                try:
                    item.name = old
                except Exception:
                    pass
                if blocker_item and blocker_old:
                    try:
                        blocker_item.name = blocker_old
                    except Exception:
                        pass

            # Restore previous mode (e.g. Edit Mode, Pose Mode)
            if prev_mode is not None:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass


classes = (
    EXPORT_OT_create_clean_scene,
    EXPORT_OT_export_clean_fbx,
)
