# Mirror Flip Module
# Flips accessories and bones from one side of avatar to opposite side

import bpy
from bpy.types import PropertyGroup
from bpy.props import BoolProperty, EnumProperty

# Import submodules
from . import operators, ui, utils
from .ui import draw_ui

# Module information for dynamic registration
MODULE_INFO = {
    'name': 'mirror_flip',
    'version': '2.0.0',
    'dependencies': ['core'],
    'operators': [
        'OBJECT_OT_flip_mesh',
        'ARMATURE_OT_flip_bones',
        'OBJECT_OT_flip_mesh_and_bones_combined'
    ],
    'ui_panels': [],
    'property_groups': [
        'MirrorFlipProperties'
    ]
}


class MirrorFlipProperties(PropertyGroup):
    """Options of Mirror Flip Tools section"""

    auto_detect_bones: BoolProperty(
        name="Flip Bones Too",
        description=("Give mirrored mesh opposite side bones and make missing bones. "
                     "When off, copy keeps vertex groups of source mesh"),
        default=True
    )

    keep_original_selected: BoolProperty(
        name="Keep Original Selected",
        description="Keep original objects selected after flipping",
        default=False
    )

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
        description="Bones Only: also flip all bones below selected bones",
        default=True
    )

    overwrite_existing: BoolProperty(
        name="Overwrite Existing",
        description=("Bones Only: move existing opposite side bones to their exact mirror "
                     "place. When off, only missing bones are made"),
        default=True
    )


# Registration functions
def register_module():
    """Register all module components"""
    bpy.utils.register_class(MirrorFlipProperties)
    if not hasattr(bpy.types.Scene, 'mirror_flip_props'):
        bpy.types.Scene.mirror_flip_props = bpy.props.PointerProperty(type=MirrorFlipProperties)
    operators.register()


def unregister_module():
    """Unregister all module components"""
    operators.unregister()
    if hasattr(bpy.types.Scene, 'mirror_flip_props'):
        del bpy.types.Scene.mirror_flip_props
    bpy.utils.unregister_class(MirrorFlipProperties)


# Keep compatibility with direct import
classes = (
    MirrorFlipProperties,
)


def register():
    register_module()


def unregister():
    unregister_module()
