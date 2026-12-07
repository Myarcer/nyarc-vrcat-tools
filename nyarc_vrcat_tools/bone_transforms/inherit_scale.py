# Inherit Scale buttons: set NONE or FULL on all bones or on the bones selected in Edit or Pose mode.

from typing import TYPE_CHECKING, ClassVar, Literal

import bpy
from bpy.types import Context, Object, Operator

from ..common import OpResult, armature_data, nyarc_props

Target = Literal["ALL", "SELECTED"]
Action = Literal["NONE", "FULL", "TOGGLE"]

_mixed_cache: dict[str, bool] = {}


def has_mixed_inherit_scale(armature: Object) -> bool:
    """True when some bones use inherit_scale NONE and others FULL."""
    data = armature_data(armature)
    # Edit mode holds its own bone copies until it ends.
    bones = data.edit_bones if armature.mode == "EDIT" else data.bones
    modes = {bone.inherit_scale for bone in bones}
    return "NONE" in modes and "FULL" in modes


def update_inherit_scale_warning(armature: Object) -> None:
    _mixed_cache[armature.name] = has_mixed_inherit_scale(armature)


def get_inherit_scale_warning(armature: Object) -> bool:
    return _mixed_cache.get(armature.name, False)


class _InheritScaleOperator(Operator):
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        target: ClassVar[Target]
        action: ClassVar[Action]

    def execute(self, context: Context) -> OpResult:
        armature = nyarc_props(context).bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        view_layer = context.view_layer
        assert view_layer is not None
        start_mode = context.mode
        start_active = view_layer.objects.active
        start_selected = list(context.selected_objects)
        try:
            # Selected bones are read in Edit mode, because Pose mode selection reaches edit bones only there.
            if start_mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.ops.object.select_all(action="DESELECT")
            armature.select_set(state=True)
            view_layer.objects.active = armature
            bpy.ops.object.mode_set(mode="EDIT")
            return self._set_modes(context, armature)
        except RuntimeError as e:
            verb = "toggle" if self.action == "TOGGLE" else "set"
            where = " for selected bones" if self.target == "SELECTED" else ""
            self.report({"ERROR"}, f"Failed to {verb} inherit scale{where}: {e}")
            return {"CANCELLED"}
        finally:
            # object.select_all fails in Edit and Pose mode, so only an Object mode start gets its selection.
            if start_mode == "POSE":
                bpy.ops.object.mode_set(mode="POSE")
            elif start_mode == "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.ops.object.select_all(action="DESELECT")
                for obj in start_selected:
                    obj.select_set(state=True)
                view_layer.objects.active = start_active

    def _set_modes(self, context: Context, armature: Object) -> OpResult:
        bones = list(armature_data(armature).edit_bones)
        if self.target == "SELECTED":
            bones = [bone for bone in bones if bone.select]
            if not bones:
                self.report({"WARNING"}, "No bones selected. Please select bones first.")
                return {"CANCELLED"}
        elif not bones:
            self.report({"ERROR"}, "No bones found in armature")
            return {"CANCELLED"}
        mode = self.action
        if mode == "TOGGLE":
            mode = "FULL" if sum(bone.inherit_scale == "NONE" for bone in bones) > len(bones) / 2 else "NONE"
        changed = [bone for bone in bones if bone.inherit_scale != mode]
        for bone in changed:
            bone.inherit_scale = mode
        where = "selected bones" if self.target == "SELECTED" else "bones"
        self.report({"INFO"}, f"Set inherit scale to '{mode}' for {len(changed)} {where}")
        update_inherit_scale_warning(armature)
        screen = context.screen
        assert screen is not None
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
        return {"FINISHED"}


class ARMATURE_OT_toggle_inherit_scale(_InheritScaleOperator):
    """Toggle inherit scale between 'None' and 'Full' for all bones in the armature"""

    bl_idname = "armature.toggle_inherit_scale"
    bl_label = "Toggle Inherit Scale (All Bones)"
    target = "ALL"
    action = "TOGGLE"


class ARMATURE_OT_set_inherit_scale_all_none(_InheritScaleOperator):
    """Set inherit scale to 'None' for all bones in the armature"""

    bl_idname = "armature.set_inherit_scale_all_none"
    bl_label = "Set All Bones to None"
    target = "ALL"
    action = "NONE"


class ARMATURE_OT_set_inherit_scale_all_full(_InheritScaleOperator):
    """Set inherit scale to 'Full' for all bones in the armature"""

    bl_idname = "armature.set_inherit_scale_all_full"
    bl_label = "Set All Bones to Full"
    target = "ALL"
    action = "FULL"


class ARMATURE_OT_set_inherit_scale_selected_none(_InheritScaleOperator):
    """Set inherit scale to 'None' for currently selected bones only"""

    bl_idname = "armature.set_inherit_scale_selected_none"
    bl_label = "Set Selected Bones to None"
    target = "SELECTED"
    action = "NONE"


class ARMATURE_OT_set_inherit_scale_selected_full(_InheritScaleOperator):
    """Set inherit scale to 'Full' for currently selected bones only"""

    bl_idname = "armature.set_inherit_scale_selected_full"
    bl_label = "Set Selected Bones to Full"
    target = "SELECTED"
    action = "FULL"


class ARMATURE_OT_toggle_inherit_scale_selected(_InheritScaleOperator):
    """Toggle inherit scale between 'None' and 'Full' for currently selected bones only"""

    bl_idname = "armature.toggle_inherit_scale_selected"
    bl_label = "Toggle Inherit Scale (Selected Bones)"
    target = "SELECTED"
    action = "TOGGLE"


CLASSES = (
    ARMATURE_OT_toggle_inherit_scale,
    ARMATURE_OT_set_inherit_scale_all_none,
    ARMATURE_OT_set_inherit_scale_all_full,
    ARMATURE_OT_set_inherit_scale_selected_none,
    ARMATURE_OT_set_inherit_scale_selected_full,
    ARMATURE_OT_toggle_inherit_scale_selected,
)
