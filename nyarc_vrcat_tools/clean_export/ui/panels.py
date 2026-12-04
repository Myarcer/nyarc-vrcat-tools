# Clean Export UI Panel

import bpy

from ..utils.name_cleaner import strip_numeric_suffix


def _get_mesh_children_recursive(armature_obj):
    """Recursively find all mesh children."""
    meshes = []
    def recurse(parent):
        for obj in bpy.context.scene.objects:
            if obj.parent == parent and obj.type == 'MESH':
                meshes.append(obj)
                recurse(obj)
    recurse(armature_obj)
    return meshes


def draw_ui(layout, context):
    """Draw the Clean Export UI content (called from modules.py)."""
    props = getattr(context.scene, 'nyarc_tools_props', None)
    if not props:
        layout.label(text="Nyarc Tools properties not found!", icon='ERROR')
        return

    armature = getattr(props, 'bone_armature_object', None)
    if not armature:
        layout.label(text="Select an armature in Quick Access above.", icon='INFO')
        return

    # Preview: what will be copied and renamed
    meshes = _get_mesh_children_recursive(armature)
    all_objs = [armature] + meshes

    preview_box = layout.box()
    preview_box.label(text="Objects to copy:", icon='OUTLINER_OB_ARMATURE')
    col = preview_box.column(align=True)

    has_any_suffix = False
    for obj in all_objs:
        clean = strip_numeric_suffix(obj.name)
        row = col.row(align=True)
        if clean != obj.name:
            has_any_suffix = True
            row.label(text=obj.name, icon='DOT')
            row.label(text=f"→ {clean}")
        else:
            row.label(text=obj.name, icon='DOT')

    if not has_any_suffix:
        info_row = preview_box.row()
        info_row.label(text="No suffixes found — names already clean.", icon='INFO')

    layout.separator(factor=0.5)

    # Both actions side by side, the direct FBX export (CATS/Avatar Toolkit-style settings) first.
    row = layout.row(align=True)
    row.scale_y = 1.6
    row.operator("export.nyarc_clean_fbx", text="Export Clean FBX", icon='EXPORT')
    row.operator("export.create_clean_scene", text="Export Scene", icon='SCENE_DATA')

    info = layout.column(align=True)
    info.scale_y = 0.8
    info.label(text="FBX: CATS/Avatar Toolkit-compatible, clean names, textures embedded.", icon='INFO')
    info.label(text=f"Scene: opens {strip_numeric_suffix(armature.name)}_Export.blend in new Blender.", icon='INFO')
