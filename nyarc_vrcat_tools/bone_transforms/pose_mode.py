# Start, Stop and Reset & Stop Pose Mode for the armature of the Quick Access picker.

from collections.abc import Iterator

import bpy
from bpy.types import Context, LayerCollection, Object, Operator
from mathutils import Matrix

from ..common import OpResult, armature_data, nyarc_props, scene_of


def _paths_to(
    layer: LayerCollection, obj: Object, above: list[LayerCollection]
) -> Iterator[list[LayerCollection]]:
    """Each layer collection that holds obj, as the list of layer collections from the root down to it."""
    path = [*above, layer]
    if obj.name in layer.collection.objects:
        yield path
    for child in layer.children:
        yield from _paths_to(child, obj, path)


def _make_reachable(context: Context, armature: Object) -> None:
    """Unhide the armature and turn on each collection above it.

    Blender cannot make an object active or enter Pose mode when the object or one of its collections is
    hidden or excluded.
    """
    view_layer = context.view_layer
    assert view_layer is not None
    if armature.hide_viewport:
        armature.hide_viewport = False
    if armature.hide_get():
        armature.hide_set(state=False)
    paths = list(_paths_to(view_layer.layer_collection, armature, []))
    if not paths:
        # The armature is in no collection of this view layer, so it joins the scene collection.
        scene_of(context).collection.objects.link(armature)
        paths = list(_paths_to(view_layer.layer_collection, armature, []))
    for path in paths:
        _show(path)
    view_layer.update()


def _show(path: list[LayerCollection]) -> None:
    # Including a parent also includes its children, so the order runs from the armature up to the root.
    for layer in reversed(path):
        if layer.exclude:
            layer.exclude = False
        if layer.hide_viewport:
            layer.hide_viewport = False
        if layer.collection.hide_viewport:
            layer.collection.hide_viewport = False


def select_for_pose(context: Context, armature: Object) -> None:
    """Make armature the only selected and active object, in Pose mode."""
    view_layer = context.view_layer
    assert view_layer is not None
    # object.select_all fails in Edit and Pose mode, so leave them first.
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(state=True)
    view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="POSE")


class ARMATURE_OT_toggle_pose_mode(Operator):
    """Toggle between pose mode and object mode for bone editing"""

    bl_idname = "armature.toggle_pose_mode"
    bl_label = "Toggle Pose Mode"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        armature = props.bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        try:
            if context.mode == "POSE" and context.object == armature and props.bone_editing_active:
                bpy.ops.object.mode_set(mode="OBJECT")
                armature_data(armature).pose_position = "REST"
                props.bone_editing_active = False
                self.report({"INFO"}, "Stopped pose mode editing")
            else:
                _make_reachable(context, armature)
                select_for_pose(context, armature)
                armature_data(armature).pose_position = "POSE"
                props.bone_editing_active = True
                self.report({"INFO"}, f"Started pose mode editing on {armature.name}")
        except RuntimeError as e:
            self.report({"ERROR"}, f"Failed to toggle pose mode: {e}")
            return {"CANCELLED"}
        return {"FINISHED"}


class ARMATURE_OT_reset_and_stop_pose_mode(Operator):
    """Clear all pose transforms and exit pose mode"""

    bl_idname = "armature.reset_and_stop_pose_mode"
    bl_label = "Reset & Stop Pose Mode"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        armature = props.bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        try:
            if context.mode != "POSE" or context.object != armature:
                _make_reachable(context, armature)
                select_for_pose(context, armature)
            # The operator clears the selected bones and adds keys when auto keying is on.
            bpy.ops.pose.select_all(action="SELECT")
            bpy.ops.pose.transforms_clear()
            # select_all skips hidden bones and bones in hidden bone collections, so clear those directly.
            pose = armature.pose
            assert pose is not None
            for pose_bone in pose.bones:
                pose_bone.matrix_basis = Matrix.Identity(4)
            bpy.ops.object.mode_set(mode="OBJECT")
            armature_data(armature).pose_position = "REST"
            self.report({"INFO"}, f"Reset pose and stopped pose mode editing on {armature.name}")
        except RuntimeError as e:
            self.report({"ERROR"}, f"Failed to reset and stop pose mode: {e}")
            return {"CANCELLED"}
        finally:
            props.bone_editing_active = False
        return {"FINISHED"}


CLASSES = (ARMATURE_OT_toggle_pose_mode, ARMATURE_OT_reset_and_stop_pose_mode)
