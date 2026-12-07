# Scene properties of the bone tools, with their update callbacks.
# NyarcToolsProperties in props.py inherits BoneProps, so every name stays at scene.nyarc_tools_props.

import bpy
from bpy.props import PointerProperty, StringProperty, BoolProperty, IntProperty, CollectionProperty
from bpy.types import PropertyGroup, Object

from ..common import armature_poll


class PresetListItem(PropertyGroup):
    """Single preset entry in the scrollable presets list"""
    name: StringProperty(
        name="Preset Name",
        description="Name of the bone transform preset",
        default=""
    )


class BoneProps:
    """Bone tools part of NyarcToolsProperties"""

    bone_diff_show_ui: BoolProperty(
        name="Show Armature Diff Export",
        description="Show/hide Armature Diff Export panel",
        default=False
    )
    
    bone_diff_enable_xz_scaling: BoolProperty(
        name="Enable X/Z Scaling Analysis (WIP)",
        description="Enable experimental X/Z scaling analysis via mesh vertices. When disabled, only Y-axis scaling is exported for armatures (recommended)",
        default=False
    )

    def armature_update_callback(self, context):
        """Called when armature selection changes - update inherit scale warning"""
        if self.bone_armature_object:
            try:
                # Import and call the update function safely
                from .operators.inherit_scale import update_inherit_scale_warning
                update_inherit_scale_warning(self.bone_armature_object)
            except ImportError:
                # Module not ready yet, skip silently
                pass
            except Exception as e:
                print(f"Error in armature update callback: {e}")
    

    # Bone Transform Saver Properties (prefixed to avoid conflicts)  
    bone_armature_object: PointerProperty(
        name="Armature",
        description="Armature for Pose Mode Bone Editor and Clean Export",
        type=Object,
        poll=armature_poll,
        update=armature_update_callback
    )
    
    bone_preset_name: StringProperty(
        name="Preset Name",
        description="Name for the bone transform preset",
        default="BonePreset"
    )
    
    bone_editing_active: BoolProperty(
        name="Bone Editing Active",
        description="Whether pose mode editing is currently active",
        default=False
    )
    
    bone_presets_show_ui: BoolProperty(
        name="Show Transform Presets",
        description="Show/hide Transform Presets section",
        default=True
    )
    
    # Preset scrolling properties for handling large preset lists
    bone_presets_scroll_offset: IntProperty(
        name="Presets Scroll Offset",
        description="Current scroll position in preset list",
        default=0,
        min=0
    )
    
    bone_presets_items_per_page: IntProperty(
        name="Presets Per Page",
        description="Number of presets to show at once",
        default=8,
        min=3,
        max=20
    )

    bone_preset_list: CollectionProperty(
        name="Preset List",
        description="Scrollable list of available bone transform presets",
        type=PresetListItem
    )

    bone_preset_active_index: IntProperty(
        name="Active Preset Index",
        description="Index of the currently selected preset",
        default=0,
        min=0
    )
    
    # Armature Diff Export Properties (for comparing two armatures)
    bone_diff_original_armature: PointerProperty(
        name="Original Armature",
        description="Base/original armature with default transforms",
        type=Object,
        poll=armature_poll
    )
    
    bone_diff_modified_armature: PointerProperty(
        name="Modified Armature", 
        description="Armature with saved/changed bone transforms",
        type=Object,
        poll=armature_poll
    )
    
    bone_diff_preset_name: StringProperty(
        name="Diff Preset Name",
        description="Name for the armature difference preset",
        default="DiffPreset"
    )

    def pose_history_enabled_callback(self, context):
        """Callback when pose history enabled state changes"""
        if self.pose_history_enabled:
            # User just enabled pose history - show education popup
            try:
                bpy.ops.armature.pose_history_education_popup('INVOKE_DEFAULT')
            except Exception as e:
                print(f"Could not show pose history education popup: {e}")
        else:
            # User disabled pose history - check if they have existing history and warn
            if self.bone_armature_object:
                try:
                    # Check if pose history exists using new armature modifier system
                    from .pose_history.metadata_storage import has_shape_key_pose_history
                    
                    if has_shape_key_pose_history(self.bone_armature_object):
                        # They have existing history - show warning
                        bpy.ops.armature.pose_history_disable_warning('INVOKE_DEFAULT')
                except Exception as e:
                    print(f"Could not check pose history status: {e}")
    
    # Pose History Properties
    pose_history_enabled: BoolProperty(
        name="Enable Pose History",
        description="Auto-save pose state before 'Apply as Rest Pose' operations. Creates hidden metadata for revert functionality.",
        default=False,  # Default OFF - user must opt-in
        update=pose_history_enabled_callback
    )
    
    pose_history_show_ui: BoolProperty(
        name="Show Pose History",
        description="Show/hide Pose History section in pose mode",
        default=True
    )

    # Precision Correction Properties
    apply_precision_correction: BoolProperty(
        name="Apply Precision Correction",
        description="🚨 CRITICAL: Only for EXACT SAME base armature used for diff export! Automatically applies precision correction for amateur models with mixed inherit scale settings. DO NOT use on different armatures - bones will move to wrong absolute positions. Only works with original armature used to create the preset",
        default=True
    )
