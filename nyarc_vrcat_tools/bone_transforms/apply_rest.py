# Apply as Rest Pose: the current pose becomes the new rest pose, and every skinned mesh keeps its shape.
# Each mesh and each of its shape keys gets the armature deformation baked in.
# Then pose.armature_apply moves each rest bone onto its posed bone.
# Blender does both steps, so the result is exact for every inherit_scale mode.

import bpy
import numpy as np
from bpy.types import ArmatureModifier, Context, Mesh, Object, Operator
from numpy.typing import NDArray

from ..common import OpResult, armature_data, nyarc_props, scene_of
from .pose_history import is_history_mesh, save_pose_history_snapshot


def _skinned_meshes(context: Context, armature: Object) -> list[Object]:
    view_layer = context.view_layer
    assert view_layer is not None
    # A mesh outside the view layer has no evaluated shape, so it keeps its old shape.
    in_layer = set(view_layer.objects)
    return [
        obj
        for obj in bpy.data.objects
        if obj in in_layer
        and obj.type == "MESH"
        # The pose history mesh uses its Armature modifier only as a link, so it has nothing to bake.
        and not is_history_mesh(obj)
        and any(isinstance(m, ArmatureModifier) and m.object == armature for m in obj.modifiers)
    ]


def _bake_blocker(meshes: list[Object]) -> str | None:
    """Why a mesh cannot take the bake. The check runs before any change, so a refusal changes nothing."""
    for obj in meshes:
        mesh = obj.data
        assert isinstance(mesh, Mesh)
        if not (obj.is_editable and mesh.is_editable):
            return f"Mesh '{obj.name}' comes from a linked library. Make it local first"
        # The bake writes mesh data, so every object that shares the data would move too.
        if mesh.users - int(mesh.use_fake_user) > 1:
            return f"Mesh '{obj.name}' shares its mesh data with other objects. Make it single user first"
    return None


def _read_posed(context: Context, obj: Object, out: NDArray[np.float32]) -> None:
    depsgraph = context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph).data
    assert isinstance(evaluated, Mesh)
    evaluated.vertices.foreach_get("co", out)  # pyright: ignore[reportUnknownMemberType] -- stub leaves the array type open


def _bake(context: Context, armature: Object, obj: Object) -> None:
    """Write the posed shape of obj into its vertices and into each of its shape keys."""
    mesh = obj.data
    assert isinstance(mesh, Mesh)
    keys = list(mesh.shape_keys.key_blocks) if mesh.shape_keys else []
    shown = [modifier for modifier in obj.modifiers if modifier.show_viewport]
    key_state = [(key.vertex_group, key.mute) for key in keys]
    obj_state = (obj.active_shape_key_index, obj.show_only_shape_key, obj.hide_viewport)
    temp = obj.modifiers.new(name="TempPoseToRest", type="ARMATURE")
    try:
        assert isinstance(temp, ArmatureModifier)
        temp.object = armature
        # Only the temporary modifier deforms, so no other modifier gets baked in.
        for modifier in shown:
            modifier.show_viewport = False
        # Blender does not evaluate an object that is off in viewports.
        obj.hide_viewport = False
        # Each shape key shows alone and at full strength while its posed shape is read.
        obj.show_only_shape_key = True
        for key in keys:
            key.vertex_group = ""
            key.mute = False
        co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        # The first shape key is the basis, and a mesh without keys is its own basis.
        for index in range(len(keys) or 1):
            obj.active_shape_key_index = index
            _read_posed(context, obj, co)
            if keys:
                keys[index].data.foreach_set("co", co)  # pyright: ignore[reportUnknownMemberType] -- stub leaves the array type open
            if index == 0:
                mesh.vertices.foreach_set("co", co)  # pyright: ignore[reportUnknownMemberType] -- stub leaves the array type open
    finally:
        obj.modifiers.remove(temp)
        for modifier in shown:
            modifier.show_viewport = True
        for key, (group, mute) in zip(keys, key_state, strict=True):
            key.vertex_group, key.mute = group, mute
        obj.active_shape_key_index, obj.show_only_shape_key, obj.hide_viewport = obj_state
        mesh.update()


def _bake_all(context: Context, armature: Object, meshes: list[Object]) -> None:
    # Blender does not evaluate objects in a collection that is off in viewports.
    # So those collections turn on for the bake.
    scene = scene_of(context)
    off = [
        collection
        for collection in scene.collection.children_recursive
        if collection.hide_viewport and any(obj.name in collection.all_objects for obj in meshes)
    ]
    try:
        for collection in off:
            collection.hide_viewport = False
        for obj in meshes:
            _bake(context, armature, obj)
    finally:
        for collection in off:
            collection.hide_viewport = True


def apply_rest_pose(context: Context, armature: Object, op: Operator) -> OpResult:
    """Bake the pose into every skinned mesh, then make it the rest pose. Ends in Object mode."""
    meshes = _skinned_meshes(context, armature)
    blocker = _bake_blocker(meshes)
    if blocker is not None:
        op.report({"ERROR"}, blocker)
        return {"CANCELLED"}
    view_layer = context.view_layer
    assert view_layer is not None
    try:
        # Object mode first: Edit mode keeps its own bone copies, and object.select_all needs it.
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        armature.select_set(state=True)
        view_layer.objects.active = armature
        bpy.ops.object.mode_set(mode="POSE")
    except RuntimeError as e:
        op.report({"ERROR"}, f"Failed to apply as rest pose: {e}")
        return {"CANCELLED"}
    props = nyarc_props(context)
    if props.pose_history_enabled and save_pose_history_snapshot(armature, "Pose", "before_apply_rest"):
        op.report({"INFO"}, "Pose history auto-saved before applying rest pose")
    _bake_all(context, armature, meshes)
    bpy.ops.pose.select_all(action="SELECT")
    # With selected=False every bone moves, also hidden ones, and each pose goes back to identity.
    bpy.ops.pose.armature_apply(selected=False)
    armature_data(armature).pose_position = "REST"
    bpy.ops.object.mode_set(mode="OBJECT")
    props.bone_editing_active = False
    view_layer.update()
    op.report({"INFO"}, f"Applied pose as rest pose for {armature.name} and stopped pose mode")
    return {"FINISHED"}


class _ApplyRestOperator(Operator):
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: Context) -> bool:
        armature = nyarc_props(context).bone_armature_object
        return armature is not None and armature.type == "ARMATURE" and len(armature_data(armature).bones) > 0

    def execute(self, context: Context) -> OpResult:
        armature = nyarc_props(context).bone_armature_object
        assert armature is not None
        return apply_rest_pose(context, armature, self)


class ARMATURE_OT_apply_as_rest_pose(_ApplyRestOperator):
    """Apply current pose transforms as the new rest pose"""

    bl_idname = "armature.apply_as_rest_pose"
    bl_label = "Apply as Rest Pose"


class ARMATURE_OT_apply_rest_continue_anyway(_ApplyRestOperator):
    """Apply as rest pose without changing inherit scale settings"""

    bl_idname = "armature.apply_rest_continue_anyway"
    bl_label = "Continue Anyway"


class ARMATURE_OT_apply_rest_with_flattening(_ApplyRestOperator):
    """Apply current pose transforms as the new rest pose. Inherit scale settings stay"""

    bl_idname = "armature.apply_rest_with_flattening"
    bl_label = "Apply as Rest (Flattened)"


class ARMATURE_OT_apply_rest_set_none_first(_ApplyRestOperator):
    """Set all bones inherit scale to 'None' (does not apply rest pose)"""

    bl_idname = "armature.apply_rest_set_none_first"
    bl_label = "Set All to None"

    def execute(self, context: Context) -> OpResult:
        armature = nyarc_props(context).bone_armature_object
        view_layer = context.view_layer
        assert armature is not None and view_layer is not None
        view_layer.objects.active = armature
        try:
            # Edit mode keeps its own bone copies and writes them back on exit, so leave it first.
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            self.report({"ERROR"}, "Failed to set bones to inherit_scale=None")
            return {"CANCELLED"}
        for bone in armature_data(armature).bones:
            bone.inherit_scale = "NONE"
        self.report({"INFO"}, "Set all bones to inherit_scale=None. You can now apply rest pose safely.")
        return {"FINISHED"}


CLASSES = (
    ARMATURE_OT_apply_as_rest_pose,
    ARMATURE_OT_apply_rest_continue_anyway,
    ARMATURE_OT_apply_rest_set_none_first,
    ARMATURE_OT_apply_rest_with_flattening,
)
