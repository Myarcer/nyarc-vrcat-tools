# Combined Flip Operator
# Makes mirrored copies of selected meshes and gives them opposite side bones.

import bpy
from bpy.types import Operator
from bpy.props import BoolProperty, EnumProperty

from ..utils.bone_mirroring import edit_armature, mirror_bones, world_reflection
from ..utils.mesh_mirroring import (
    armature_of, mirror_mesh_object, mirrored_object_name, remap_vertex_groups,
    rename_shape_keys, weighted_bone_names)

AXIS_ITEMS = [
    ('X', "X-Axis", "Mirror across X-axis (left/right)"),
    ('Y', "Y-Axis", "Mirror across Y-axis (front/back)"),
    ('Z', "Z-Axis", "Mirror across Z-axis (up/down)")
]


def flip_mesh_objects(operator, context, with_bones):
    """Shared body of both mesh flip operators. Returns operator result set."""
    axis = operator.mirror_axis
    view_layer = context.view_layer
    originals = [obj for obj in context.selected_objects if obj.type == 'MESH']
    original_active = view_layer.objects.active

    # Second click must not stack second copy on first copy.
    jobs = []
    for mesh_obj in originals:
        armature_obj = armature_of(mesh_obj)
        new_name = mirrored_object_name(mesh_obj, armature_obj, axis)
        if new_name and new_name in bpy.data.objects:
            operator.report(
                {'WARNING'},
                f"'{new_name}' exists already. Delete or rename it to flip '{mesh_obj.name}' again")
            continue
        jobs.append((mesh_obj, armature_obj, new_name))
    if not jobs:
        return {'CANCELLED'}

    # Bones go first. When armature cannot enter Edit mode, no mesh copy stays behind.
    mappings = {}
    created_bones = 0
    if with_bones:
        requests = {}
        for mesh_obj, armature_obj, _ in jobs:
            if armature_obj is None:
                continue
            significant, with_group = weighted_bone_names(mesh_obj, armature_obj)
            entry = requests.setdefault(armature_obj, ([], []))
            entry[0].extend(significant)
            entry[1].extend(with_group)
        for armature_obj, (significant, with_group) in requests.items():
            try:
                with edit_armature(context, armature_obj):
                    result = mirror_bones(armature_obj, significant, axis,
                                          whole_chains=True, map_only=with_group)
            except RuntimeError as error:
                operator.report({'ERROR'}, str(error))
                return {'CANCELLED'}
            mappings[armature_obj] = result.mapping
            created_bones += len(result.created)

    copies = []
    for mesh_obj, armature_obj, new_name in jobs:
        copy = mirror_mesh_object(mesh_obj, world_reflection(armature_obj, axis))
        if new_name:
            copy.name = new_name
        mapping = mappings.get(armature_obj)
        if mapping:
            remap_vertex_groups(copy, mapping)
            rename_shape_keys(copy, mapping)
        copies.append(copy)

    if not operator.keep_original_selected:
        for obj in originals:
            obj.select_set(False)
    for copy in copies:
        if copy.name in view_layer.objects:
            copy.select_set(True)
    if operator.keep_original_selected and original_active:
        view_layer.objects.active = original_active
    elif copies[0].name in view_layer.objects:
        view_layer.objects.active = copies[0]

    message = f"Flipped {len(copies)} mesh(es)"
    if with_bones:
        message += f", made {created_bones} new bone(s)"
    operator.report({'INFO'}, message)
    return {'FINISHED'}


class OBJECT_OT_flip_mesh_and_bones_combined(Operator):
    """Make mirrored copies of selected meshes with opposite side bones"""
    bl_idname = "object.flip_mesh_and_bones_combined"
    bl_label = "Flip Mesh & Bones (Combined)"
    bl_description = ("Make mirrored copy of each selected mesh. Its weights go to opposite "
                      "side bones, and missing bones are made")
    bl_options = {'REGISTER', 'UNDO'}

    auto_detect_bones: BoolProperty(
        name="Flip Bones Too",
        description=("Give mirrored mesh opposite side bones and make missing bones. "
                     "When off, copy keeps vertex groups of source mesh"),
        default=True
    )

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
        # POLL methods are called constantly - never add print statements here
        return (context.mode == 'OBJECT' and
                any(obj.type == 'MESH' for obj in context.selected_objects))

    def execute(self, context):
        return flip_mesh_objects(self, context, self.auto_detect_bones)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "mirror_axis")
        layout.prop(self, "auto_detect_bones")
        layout.prop(self, "keep_original_selected")


classes = (
    OBJECT_OT_flip_mesh_and_bones_combined,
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
