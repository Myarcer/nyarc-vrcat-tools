# Bone Flip Operator
# Mirrors selected bones of active armature. It needs no mesh.

import bpy
from bpy.types import Operator
from bpy.props import BoolProperty, EnumProperty

from ..utils.bone_mirroring import (
    axis_index, edit_armature, is_pose_bone_selected, mirror_bones, mirror_frame)
from ..utils.naming import flip_side_name


class ARMATURE_OT_flip_bones(Operator):
    """Mirror selected bones to opposite side of armature"""
    bl_idname = "armature.flip_bones"
    bl_label = "Flip Bones"
    bl_description = ("Make or update opposite side bones for selected bones. "
                      "Select bones in Edit Mode or Pose Mode. No mesh is necessary")
    bl_options = {'REGISTER', 'UNDO'}

    mirror_axis: EnumProperty(
        name="Mirror Axis",
        description="Axis to mirror across",
        items=[
            ('X', "X-Axis (Left ↔ Right)", "Mirror across X-axis"),
            ('Y', "Y-Axis (Front ↔ Back)", "Mirror across Y-axis"),
            ('Z', "Z-Axis (Up ↔ Down)", "Mirror across Z-axis")
        ],
        default='X'
    )

    include_children: BoolProperty(
        name="Include Child Bones",
        description="Also flip all bones below selected bones",
        default=True
    )

    overwrite_existing: BoolProperty(
        name="Overwrite Existing",
        description=("Move existing opposite side bones to their exact mirror place. "
                     "When off, only missing bones are made"),
        default=True
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (obj is not None and obj.type == 'ARMATURE'
                and context.mode in {'OBJECT', 'EDIT_ARMATURE', 'POSE'})

    def execute(self, context):
        armature_obj = context.active_object
        # Edit mode does not show pose selection on Blender 5, so read it before mode change.
        pose_selection = None
        pose_active = None
        if context.mode == 'POSE':
            pose_selection = [pose_bone.name for pose_bone in armature_obj.pose.bones
                              if is_pose_bone_selected(pose_bone)]
            active_bone = armature_obj.data.bones.active
            pose_active = active_bone.name if active_bone else None

        try:
            with edit_armature(context, armature_obj):
                edit_bones = armature_obj.data.edit_bones
                if pose_selection is None:
                    names = [bone.name for bone in edit_bones if bone.select]
                    active_name = edit_bones.active.name if edit_bones.active else None
                else:
                    names, active_name = pose_selection, pose_active
                if not names:
                    self.report({'ERROR'}, "No bones selected. Select bones in Edit Mode or Pose Mode")
                    return {'CANCELLED'}

                if self.include_children:
                    for name in list(names):
                        names.extend(child.name for child in edit_bones[name].children_recursive)
                    names = list(dict.fromkeys(names))
                names = self._sources_only(armature_obj, names, active_name)

                result = mirror_bones(armature_obj, names, self.mirror_axis,
                                      overwrite=self.overwrite_existing)

                targets = {result.mapping[name] for name in names
                           if result.mapping.get(name) not in (None, name)}
                if result.created or result.updated:
                    # Flipped bones become selection, same as Blender's Symmetrize.
                    for bone in edit_bones:
                        bone.select = bone.select_head = bone.select_tail = bone.name in targets
        except RuntimeError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}

        if not result.created and not result.updated:
            if targets:
                self.report({'INFO'}, f"{len(targets)} bone(s) have mirror bones already. Nothing changed")
            else:
                self.report({'WARNING'}, "Selected bones are on mirror plane. Nothing to flip")
            return {'CANCELLED'}

        message = f"Flipped bones: {len(result.created)} new, {len(result.updated)} updated"
        centred = sum(1 for name in names if result.mapping.get(name) == name)
        if centred:
            message += f", {centred} centre bone(s) kept"
        self.report({'INFO'}, message)
        return {'FINISHED'}

    def _sources_only(self, armature_obj, names, active_name):
        """Drop one bone of each selected left and right pair, so each pair has one source.

        Source side is side of active bone. When active bone has no side, source side
        is positive axis side.
        """
        edit_bones = armature_obj.data.edit_bones
        frame = mirror_frame(armature_obj)
        index = axis_index(self.mirror_axis)

        def side(name):
            bone = edit_bones[name]
            return (frame @ bone.head)[index] + (frame @ bone.tail)[index]

        source_sign = 1.0
        if active_name in names and abs(side(active_name)) > 1e-7:
            source_sign = 1.0 if side(active_name) > 0.0 else -1.0

        selected = set(names)
        kept = []
        for name in names:
            partner = flip_side_name(name, self.mirror_axis)
            if partner in selected and side(name) * source_sign < 0.0:
                continue
            kept.append(name)
        return kept

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "mirror_axis")
        layout.prop(self, "include_children")
        layout.prop(self, "overwrite_existing")


classes = (
    ARMATURE_OT_flip_bones,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except (RuntimeError, ValueError):
            # Class not registered - safe to ignore
            pass
