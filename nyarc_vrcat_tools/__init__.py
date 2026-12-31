bl_info = {
    "name": "Nyarc VRCat Tools",
    "blender": (4, 0, 0),
    "category": "3D View",
    "version": (0, 4, 0),
    "author": "Nyarc",
    "description": (
        "Small quality-of-life addons for heavy VRCat avatar editing"
        " - Shape Key Transfer, Bone Transform Saver, Armature Diff Export, and more!"
    ),
    "location": "View3D > Sidebar > Nyarc VRCat Tools",
    "support": "COMMUNITY",
    "license": "GPL-3.0",
}

# Install of a new version and script reload run this file again in the same Python.
# Old submodules stay in sys.modules and as names in this package. While either is left, the imports below
# can return the old code.
if "bpy" in locals():
    import sys

    for _name in [name for name in sys.modules if name.startswith(f"{__package__}.")]:
        del sys.modules[_name]
        globals().pop(_name.removeprefix(f"{__package__}."), None)

from collections.abc import Callable

import bpy
from bpy.types import Context, UILayout

from . import (
    bone_transforms,
    details_companion_tools,
    export_clean,
    mirror_flip,
    shapekey_transfer,
    skirt_bones,
)
from .common import (
    Icon,
    add_scene_pointer,
    nyarc_props,
    register_classes,
    remove_scene_pointer,
    unregister_classes,
)
from .props import CLASSES as PROP_CLASSES
from .props import NyarcToolsProperties

# Each entry: property that opens the section, title, icon, draw function of the tool.
_SECTIONS: tuple[tuple[str, str, Icon, Callable[[UILayout, Context], None]], ...] = (
    ("shapekey_show_ui", "Shape Key Transfer", "SHAPEKEY_DATA", shapekey_transfer.draw_ui),
    ("bone_show_ui", "Pose Mode Bone Editor", "POSE_HLT", bone_transforms.draw_ui),
    ("clean_export_show_ui", "Clean Export", "EXPORT", export_clean.draw_ui),
    ("mirror_flip_show_ui", "Mirror Flip Tools", "MOD_MIRROR", mirror_flip.draw_ui),
    ("skirt_show_ui", "Skirt Bones", "MOD_CLOTH", skirt_bones.draw_ui),
)

# Registration order. Unregister runs in reverse.
_TOOLS = (shapekey_transfer, bone_transforms, details_companion_tools, mirror_flip, export_clean, skirt_bones)


class VIEW3D_PT_nyarc_tools_manager(bpy.types.Panel):
    """Main panel for Nyarc VRCat Tools"""

    bl_label = "Nyarc VRCat Tools"
    bl_idname = "VIEW3D_PT_nyarc_tools_manager"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Nyarc VRCat Tools"

    def draw_header(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.label(text="", icon="TOOL_SETTINGS")

    def draw(self, context: Context) -> None:
        layout = self.layout
        assert layout is not None
        props = nyarc_props(context)

        header = layout.box()
        row = header.row()
        version = ".".join(str(part) for part in bl_info["version"])
        row.label(text=f"Nyarc VRCat Tools v{version}", icon="TOOL_SETTINGS")
        row.label(text="🐱 Meow!")
        # Quick Access: one armature for every tool except Armature Diff Export, which compares two.
        row = header.row(align=True)
        row.label(text="Armature:", icon="OUTLINER_OB_ARMATURE")
        row.prop(props, "bone_armature_object", text="")
        layout.separator()

        for toggle, title, icon, draw_tool in _SECTIONS:
            box = layout.box()
            row = box.row()
            is_open = bool(getattr(props, toggle))
            row.prop(props, toggle, icon="TRIA_DOWN" if is_open else "TRIA_RIGHT", icon_only=True)
            row.label(text=title, icon=icon)
            if is_open:
                draw_tool(box, context)

        details_companion_tools.draw_ui(layout, context)


def register() -> None:
    register_classes((*PROP_CLASSES, VIEW3D_PT_nyarc_tools_manager))
    add_scene_pointer("nyarc_tools_props", NyarcToolsProperties)
    for tool in _TOOLS:
        tool.register()


def unregister() -> None:
    for tool in reversed(_TOOLS):
        tool.unregister()
    remove_scene_pointer("nyarc_tools_props")
    unregister_classes((*PROP_CLASSES, VIEW3D_PT_nyarc_tools_manager))
