# Mesh Flip Operator
# Makes mirrored copies of selected meshes. Bones and vertex groups do not change.

import bpy
from bpy.types import Operator
from bpy.props import BoolProperty, EnumProperty

from .flip_combined import AXIS_ITEMS, flip_mesh_objects


class OBJECT_OT_flip_mesh(Operator):
    """Make mirrored copies of selected mesh objects"""
    bl_idname = "object.flip_mesh"
    bl_label = "Flip Mesh"
    bl_description = "Make mirrored copy of each selected mesh. Bones and vertex groups do not change"
    bl_options = {'REGISTER', 'UNDO'}

    keep_original_selected: BoolProperty(
        name="Keep Original Selected",
        description="Keep original objects selected after operation",
        default=False
    )

    mirror_axis: EnumProperty(
        name="Mirror Axis",
        description="Axis to mirror across",
        items=AXIS_ITEMS,
        default='X'
    )

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and
                any(obj.type == 'MESH' for obj in context.selected_objects))

    def execute(self, context):
        return flip_mesh_objects(self, context, False)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "mirror_axis")
        layout.prop(self, "keep_original_selected")


classes = (
    OBJECT_OT_flip_mesh,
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
