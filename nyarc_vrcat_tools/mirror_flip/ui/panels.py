# Mirror Flip UI
# Main tools panel draws it.


def draw_ui(layout, context):
    """Draw Mirror Flip Tools section."""
    props = getattr(context.scene, 'mirror_flip_props', None)
    if props is None:
        layout.label(text="Mirror Flip module not available!", icon='ERROR')
        return

    layout.prop(props, "mirror_axis", text="Axis")

    # Mesh with its bones.
    box = layout.box()
    col = box.column(align=True)
    col.label(text="Mesh with Bones", icon='MESH_DATA')
    mesh_count = sum(1 for obj in context.selected_objects if obj.type == 'MESH')
    row = col.row(align=True)
    row.scale_y = 1.2
    mesh_op = row.operator("object.flip_mesh_and_bones_combined", text="Flip to Other Side", icon='MOD_MIRROR')
    mesh_op.auto_detect_bones = props.auto_detect_bones
    mesh_op.keep_original_selected = props.keep_original_selected
    mesh_op.mirror_axis = props.mirror_axis
    if context.mode != 'OBJECT':
        col.label(text="Go to Object Mode to flip meshes", icon='INFO')
    elif mesh_count:
        col.label(text=f"Will flip: {mesh_count} mesh(es)", icon='INFO')
    else:
        col.label(text="Select meshes to flip", icon='INFO')
    col.prop(props, "auto_detect_bones")
    col.prop(props, "keep_original_selected")

    # Bones without mesh.
    box = layout.box()
    col = box.column(align=True)
    col.label(text="Bones Only", icon='BONE_DATA')
    row = col.row(align=True)
    row.scale_y = 1.2
    bone_op = row.operator("armature.flip_bones", text="Flip Selected Bones", icon='MOD_MIRROR')
    bone_op.mirror_axis = props.mirror_axis
    bone_op.include_children = props.include_children
    bone_op.overwrite_existing = props.overwrite_existing
    col.label(text=_bone_selection_text(context), icon='INFO')
    col.prop(props, "include_children")
    col.prop(props, "overwrite_existing")


def _bone_selection_text(context):
    obj = context.active_object
    if obj is None or obj.type != 'ARMATURE':
        return "Select armature, then its bones"
    if context.mode == 'EDIT_ARMATURE':
        count = sum(1 for bone in obj.data.edit_bones if bone.select)
    elif context.mode == 'POSE':
        count = len(context.selected_pose_bones or ())
    else:
        return "Uses bones selected in Edit Mode"
    if not count:
        return "Select bones to flip"
    return f"Will flip: {count} selected bone(s)"
