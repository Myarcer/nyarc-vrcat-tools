# Scene properties of the bone tools, with their update callbacks.
# NyarcToolsProperties in props.py inherits BoneProps, so every name stays at scene.nyarc_tools_props.

from collections.abc import Callable
from typing import TYPE_CHECKING

import bpy
from bpy.types import Context, Object, PropertyGroup

from ..common import armature_poll
from .inherit_scale import update_inherit_scale_warning
from .pose_history import has_shape_key_pose_history


def _armature_op(name: str) -> Callable[[str], object]:
    # The addon adds these operators at register, so the stubs do not know them.
    return getattr(bpy.ops.armature, name)


class PresetListItem(PropertyGroup):
    """Single preset entry in the scrollable presets list"""

    if TYPE_CHECKING:
        name: str
    else:
        name: bpy.props.StringProperty(
            name="Preset Name", description="Name of the bone transform preset", default=""
        )


class BoneProps:
    """Bone tools part of NyarcToolsProperties"""

    def armature_update_callback(self, context: Context) -> None:
        """Called when armature selection changes - update inherit scale warning"""
        if self.bone_armature_object:
            update_inherit_scale_warning(self.bone_armature_object)

    def pose_history_enabled_callback(self, context: Context) -> None:
        # Turning history on explains it. Turning it off with stored entries says that they stay.
        if self.pose_history_enabled:
            _armature_op("pose_history_education_popup")("INVOKE_DEFAULT")
        elif self.bone_armature_object and has_shape_key_pose_history(self.bone_armature_object):
            _armature_op("pose_history_disable_warning")("INVOKE_DEFAULT")

    if TYPE_CHECKING:
        bone_diff_show_ui: bool
        bone_diff_enable_xz_scaling: bool
        bone_armature_object: Object | None
        bone_preset_name: str
        bone_editing_active: bool
        bone_presets_show_ui: bool
        bone_presets_scroll_offset: int
        bone_presets_items_per_page: int
        bone_preset_list: bpy.types.bpy_prop_collection[PresetListItem]
        bone_preset_active_index: int
        bone_diff_original_armature: Object | None
        bone_diff_modified_armature: Object | None
        bone_diff_preset_name: str
        pose_history_enabled: bool
        pose_history_show_ui: bool
        apply_precision_correction: bool
    else:
        bone_diff_show_ui: bpy.props.BoolProperty(
            name="Show Armature Diff Export",
            description="Show/hide Armature Diff Export panel",
            default=False,
        )
        bone_diff_enable_xz_scaling: bpy.props.BoolProperty(
            name="Enable X/Z Scaling Analysis (WIP)",
            description=(
                "Enable experimental X/Z scaling analysis via mesh vertices. "
                "When disabled, only Y-axis scaling is exported for armatures (recommended)"
            ),
            default=False,
        )
        bone_armature_object: bpy.props.PointerProperty(
            name="Armature",
            description="Armature for Pose Mode Bone Editor and Clean Export",
            type=Object,
            poll=armature_poll,
            update=armature_update_callback,
        )
        bone_preset_name: bpy.props.StringProperty(
            name="Preset Name", description="Name for the bone transform preset", default="BonePreset"
        )
        bone_editing_active: bpy.props.BoolProperty(
            name="Bone Editing Active",
            description="Whether pose mode editing is currently active",
            default=False,
        )
        bone_presets_show_ui: bpy.props.BoolProperty(
            name="Show Transform Presets", description="Show/hide Transform Presets section", default=True
        )
        # Preset scrolling properties for handling large preset lists
        bone_presets_scroll_offset: bpy.props.IntProperty(
            name="Presets Scroll Offset",
            description="Current scroll position in preset list",
            default=0,
            min=0,
        )
        bone_presets_items_per_page: bpy.props.IntProperty(
            name="Presets Per Page", description="Number of presets to show at once", default=8, min=3, max=20
        )
        bone_preset_list: bpy.props.CollectionProperty(
            name="Preset List",
            description="Scrollable list of available bone transform presets",
            type=PresetListItem,
        )
        bone_preset_active_index: bpy.props.IntProperty(
            name="Active Preset Index", description="Index of the currently selected preset", default=0, min=0
        )
        # Armature Diff Export compares two armatures.
        bone_diff_original_armature: bpy.props.PointerProperty(
            name="Original Armature",
            description="Base/original armature with default transforms",
            type=Object,
            poll=armature_poll,
        )
        bone_diff_modified_armature: bpy.props.PointerProperty(
            name="Modified Armature",
            description="Armature with saved/changed bone transforms",
            type=Object,
            poll=armature_poll,
        )
        bone_diff_preset_name: bpy.props.StringProperty(
            name="Diff Preset Name",
            description="Name for the armature difference preset",
            default="DiffPreset",
        )
        pose_history_enabled: bpy.props.BoolProperty(
            name="Enable Pose History",
            description=(
                "Auto-save pose state before 'Apply as Rest Pose' operations. "
                "Creates hidden metadata for revert functionality."
            ),
            default=False,
            update=pose_history_enabled_callback,
        )
        pose_history_show_ui: bpy.props.BoolProperty(
            name="Show Pose History", description="Show/hide Pose History section in pose mode", default=True
        )
        apply_precision_correction: bpy.props.BoolProperty(
            name="Apply Precision Correction",
            description=(
                "🚨 CRITICAL: Only for EXACT SAME base armature used for diff export! "
                "Automatically applies precision correction for amateur models "
                "with mixed inherit scale settings. "
                "DO NOT use on different armatures - bones will move to wrong absolute positions. "
                "Only works with original armature used to create the preset"
            ),
            default=True,
        )
