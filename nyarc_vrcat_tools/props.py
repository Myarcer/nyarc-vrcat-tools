# One property group at scene.nyarc_tools_props.
# Each tool declares its own properties in a mixin class. Blender reads annotations of all base classes,
# so property names and saved values stay the same as when one class held them all.

from typing import TYPE_CHECKING

import bpy
from bpy.types import PropertyGroup

from .bone_transforms.props import BoneProps, PresetListItem
from .details_companion_tools import DetailsProps
from .shapekey_transfer.props import ShapeKeyProps, ShapeKeySelectionItem, ShapeKeyTargetItem
from .skirt_bones import SkirtProps


class NyarcToolsProperties(ShapeKeyProps, BoneProps, DetailsProps, SkirtProps, PropertyGroup):
    """Main properties container for all Nyarc Tools"""

    # Open or closed state of each tool section in the main panel.
    if TYPE_CHECKING:
        shapekey_show_ui: bool
        bone_show_ui: bool
        mirror_flip_show_ui: bool
        clean_export_show_ui: bool
        skirt_show_ui: bool
    else:
        shapekey_show_ui: bpy.props.BoolProperty(
            name="Show Shape Key Transfer",
            description="Show/hide Shape Key Transfer panel",
            default=True,
        )
        bone_show_ui: bpy.props.BoolProperty(
            name="Show Bone Transform Saver",
            description="Show/hide Bone Transform Saver panel",
            default=False,
        )
        mirror_flip_show_ui: bpy.props.BoolProperty(
            name="Show Mirror Flip Tools",
            description="Show/hide Mirror Flip Tools section",
            default=True,
        )
        clean_export_show_ui: bpy.props.BoolProperty(
            name="Show Clean Export",
            description="Show/hide Clean Export section",
            default=True,
        )
        skirt_show_ui: bpy.props.BoolProperty(
            name="Show Skirt Bones",
            description="Show/hide Skirt Bones section",
            default=False,
        )


# Item groups first: NyarcToolsProperties holds collections of them.
CLASSES = (ShapeKeyTargetItem, ShapeKeySelectionItem, PresetListItem, NyarcToolsProperties)
