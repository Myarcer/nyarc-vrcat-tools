# Pose History Operators
# Blender operators for pose history functionality

import bpy
from bpy.types import Operator
from bpy.props import StringProperty, EnumProperty
import json
import os
from mathutils import Vector, Quaternion
from ..utils.unit_scale import SOURCE_WORLD_SCALE_KEY, armature_world_scale
from ..presets.manager import sync_preset_list

# Import pose history functions from main __init__.py
try:
    from . import revert_to_pose_history_entry, save_pose_history_snapshot, get_pose_history, rename_pose_history_entry
    POSE_FUNCTIONS_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Could not import pose history functions: {e}")
    POSE_FUNCTIONS_AVAILABLE = False


class ARMATURE_OT_revert_pose_history(Operator):
    """Revert to a pose history entry (clears current pose and applies saved state)"""
    bl_idname = "armature.revert_pose_history"
    bl_label = "Revert to Pose History"
    bl_description = "Clear current pose and revert to saved pose history state"
    bl_options = {'REGISTER', 'UNDO'}
    
    entry_id: StringProperty(name="Entry ID")
    
    def execute(self, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if not props or not props.bone_armature_object:
            self.report({'ERROR'}, "Please select an armature first")
            return {'CANCELLED'}
        
        armature = props.bone_armature_object
        
        success, message = revert_to_pose_history_entry(context, armature, self.entry_id)
        
        if success:
            self.report({'INFO'}, message)
            return {'FINISHED'}
        else:
            self.report({'ERROR'}, message)
            return {'CANCELLED'}


# Manual save operator removed - pose history only works with Apply Rest Pose
# This ensures proper revert-to-original functionality


class ARMATURE_OT_pose_history_education_popup(Operator):
    """Show educational popup about pose history system"""
    bl_idname = "armature.pose_history_education_popup"
    bl_label = "About Pose History"
    bl_description = "Learn about the pose history system"
    bl_options = {'REGISTER', 'INTERNAL'}
    
    def execute(self, context):
        return {'FINISHED'}
    
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=500)
    
    def draw(self, context):
        layout = self.layout
        col = layout.column()
        col.scale_y = 1.2
        
        # Title
        title_row = col.row()
        title_row.alignment = 'CENTER'
        title_row.label(text="Pose History System Enabled", icon='INFO')
        
        col.separator()
        
        # Information sections
        info_box = col.box()
        info_col = info_box.column()
        info_col.scale_y = 0.9
        
        info_col.label(text="What happens when enabled:", icon='DISCLOSURE_TRI_RIGHT')
        info_col.label(text="• Auto-saves pose state before each 'Apply as Rest Pose' operation")
        info_col.label(text="• Creates hidden metadata object: [ArmatureName]_VRCAT_PoseHistory")  
        info_col.label(text="• Enables 'Load Original Pose' and pose revert functionality")
        info_col.label(text="• Works seamlessly with your existing workflow")
        
        col.separator()
        
        tech_box = col.box()
        tech_col = tech_box.column()
        tech_col.scale_y = 0.9
        
        tech_col.label(text="Technical details:", icon='DISCLOSURE_TRI_RIGHT')
        tech_col.label(text="• Non-destructive: Doesn't modify your armature or mesh data")
        tech_col.label(text="• Storage: Metadata stored in shape keys on hidden helper object")
        tech_col.label(text="• File size: Minimal increase (~1-5KB per pose state)")
        tech_col.label(text="• Unity: Can be deleted before export, or kept (small file size)")
        
        col.separator()
        
        # Confirmation
        confirm_row = col.row()
        confirm_row.alignment = 'CENTER'
        confirm_row.label(text="You can disable this anytime in the Pose History section", icon='CHECKMARK')


class ARMATURE_OT_pose_history_disable_warning(Operator):
    """Show info when disabling pose history with existing data"""
    bl_idname = "armature.pose_history_disable_warning"
    bl_label = "Pose History Disabled"
    bl_description = "Info about disabling pose history"
    bl_options = {'REGISTER', 'INTERNAL'}
    
    def execute(self, context):
        return {'FINISHED'}
    
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)
    
    def draw(self, context):
        layout = self.layout
        col = layout.column()
        col.scale_y = 1.1
        
        col.label(text="Pose History Disabled", icon='INFO')
        col.separator()
        
        box = col.box()
        box_col = box.column()
        box_col.scale_y = 0.9
        box_col.label(text="Auto-saving is now off. No new snapshots will be created.")
        box_col.label(text="Existing history data is kept until you remove it.")
        box_col.separator()
        box_col.label(text="To fully remove Pose History data:", icon='TRASH')
        box_col.label(text="Delete the generated metadata object from your scene.")
        box_col.label(text="(It's a hidden mesh named after your armature)")


class ARMATURE_OT_refresh_pose_history_ui(Operator):
    """Refresh pose history UI display"""
    bl_idname = "armature.refresh_pose_history_ui"
    bl_label = "Refresh Pose History"
    bl_description = "Force refresh the pose history UI display"
    bl_options = {'REGISTER'}
    
    def execute(self, context):
        # Force UI redraw
        for area in context.screen.areas:
            if area.type == 'PROPERTIES':
                area.tag_redraw()
        
        # Force scene update
        context.view_layer.update()
        
        self.report({'INFO'}, "Pose history UI refreshed")
        return {'FINISHED'}


class ARMATURE_OT_disable_and_delete_pose_history(Operator):
    """Disable pose history and delete all stored data"""
    bl_idname = "armature.disable_and_delete_pose_history"
    bl_label = "Disable & Delete All Pose History"
    bl_description = "Turn off pose history and permanently delete all stored entries and metadata"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if not props or not props.bone_armature_object:
            self.report({'ERROR'}, "Please select an armature first")
            return {'CANCELLED'}
        
        armature = props.bone_armature_object
        
        try:
            # Step 1: Disable pose history
            props.pose_history_enabled = False
            
            # Step 2: Delete metadata object and all history data
            # The storage mesh is named VRCAT_PoseHistory_<random id> and finds its
            # armature through an Armature modifier, so the armature name alone cannot find it.
            legacy_name = f"{armature.name}_VRCAT_PoseHistory"
            metadata_objs = [
                obj for obj in bpy.data.objects
                if obj.type == 'MESH' and "VRCAT_PoseHistory" in obj.name and (
                    obj.name == legacy_name or
                    any(mod.type == 'ARMATURE' and mod.object == armature for mod in obj.modifiers))
            ]

            for metadata_obj in metadata_objs:
                # Remove from collections first
                for collection in metadata_obj.users_collection:
                    collection.objects.unlink(metadata_obj)

                # Remove mesh data
                if metadata_obj.data:
                    mesh_data = metadata_obj.data
                    bpy.data.objects.remove(metadata_obj)
                    bpy.data.meshes.remove(mesh_data)
                else:
                    bpy.data.objects.remove(metadata_obj)

            if metadata_objs:
                self.report({'INFO'}, f"Pose history disabled and all data deleted for '{armature.name}'")
                print(f"POSE HISTORY: Disabled and deleted all data for armature '{armature.name}'")
            else:
                # Just disable if no metadata found
                self.report({'INFO'}, f"Pose history disabled for '{armature.name}' (no stored data found)")
                print(f"POSE HISTORY: Disabled for armature '{armature.name}' (no existing data)")
            
            return {'FINISHED'}
            
        except Exception as e:
            self.report({'ERROR'}, f"Failed to disable and delete pose history: {str(e)}")
            print(f"POSE HISTORY ERROR: {e}")
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}
    
    def invoke(self, context, event):
        # Show confirmation dialog
        return context.window_manager.invoke_confirm(self, event)
    
    def draw(self, context):
        layout = self.layout
        col = layout.column()
        col.alert = True
        col.label(text="⚠ This will permanently delete all pose history!", icon='ERROR')
        col.separator()
        col.label(text="• Disables pose history system")
        col.label(text="• Removes all stored pose entries")
        col.label(text="• Deletes metadata object")
        col.separator()
        col.label(text="This action cannot be undone!", icon='CANCEL')


# Each mode sets which rest the preset starts from and which rest it gives.
EXPORT_MODES = (
    ('HISTORICAL_TO_CURRENT', "Historical to Current Rest Pose",
     "Preset moves a rig in this historical state to the current rest pose"),
    ('CURRENT_TO_HISTORICAL', "Current Rest Pose to Historical",
     "Preset moves a rig in the current rest pose back to this historical state, the same as Load"),
    ('SINGLE_POSE', "Only This Pose",
     "Preset holds only the pose that this Apply as Rest Pose step applied"),
)
EXPORT_MODE_LABELS = {key: label for key, label, _ in EXPORT_MODES}
EXPORT_NAME_PREFIX = {'HISTORICAL_TO_CURRENT': "From", 'CURRENT_TO_HISTORICAL': "To", 'SINGLE_POSE': "Pose"}


def _compose_inverse_transforms(entries, bone_name):
    """Compose the stored inverse transforms of one bone. The entries must be newest first."""
    location = Vector((0.0, 0.0, 0.0))
    rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
    scale = Vector((1.0, 1.0, 1.0))
    for entry in entries:
        bone_data = entry["bones"].get(bone_name)
        if not bone_data or not all(key in bone_data for key in ('location', 'rotation_quaternion', 'scale')):
            continue
        # Same math as Load: add locations, multiply rotations newest first, multiply scales.
        location += Vector(bone_data['location'])
        rotation = Quaternion(bone_data['rotation_quaternion']) @ rotation
        entry_scale = Vector(bone_data['scale'])
        scale = Vector((scale.x * entry_scale.x, scale.y * entry_scale.y, scale.z * entry_scale.z))
    return location, rotation, scale


def _invert_transforms(location, rotation, scale):
    return (-location, rotation.inverted(),
            Vector(tuple(1.0 / s if abs(s) > 0.0001 else 1.0 for s in scale)))


class ARMATURE_OT_export_pose_history_to_preset(Operator):
    """Save a pose history entry as a regular preset for use on other models"""
    bl_idname = "armature.export_pose_history_to_preset"
    bl_label = "Save Preset from Pose History"
    bl_description = "Save this pose history entry as a preset"
    bl_options = {'REGISTER', 'UNDO'}

    entry_id: StringProperty(name="Entry ID")
    direction: EnumProperty(
        name="Save Preset",
        description="Save this pose history entry as a preset",
        items=EXPORT_MODES,
        default='HISTORICAL_TO_CURRENT'
    )
    preset_name: StringProperty(
        name="Preset Name",
        description="Name for the exported preset",
        default="History Export"
    )

    def execute(self, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if not props or not props.bone_armature_object:
            self.report({'ERROR'}, "Please select an armature first")
            return {'CANCELLED'}

        armature = props.bone_armature_object

        try:
            history_data = get_pose_history(armature)
            sorted_entries = sorted(history_data["entries"], key=lambda x: x["timestamp"])
            target_index = next((i for i, entry in enumerate(sorted_entries) if entry["id"] == self.entry_id), -1)
            if target_index == -1:
                self.report({'ERROR'}, f"History entry {self.entry_id} not found")
                return {'CANCELLED'}
            target_entry = sorted_entries[target_index]

            if self.direction == 'SINGLE_POSE':
                # The entry holds the inverse of the one pose that its Apply as Rest Pose step applied.
                entries_to_apply = [target_entry]
            else:
                # Load composes every entry from the target to the newest one, newest first.
                entries_to_apply = list(reversed(sorted_entries[target_index:]))

            all_bone_names = set()
            for entry in entries_to_apply:
                all_bone_names.update(entry["bones"].keys())

            print(f"PRESET EXPORT: {self.direction} from {len(entries_to_apply)} entries")

            inherit_scale_state = target_entry.get("inherit_scale_state", {})
            preset_data = {}
            bones_converted = 0
            bones_skipped_identity = 0

            for bone_name in all_bone_names:
                location, rotation, scale = _compose_inverse_transforms(entries_to_apply, bone_name)
                # The composed inverse moves the current rest back to the historical state.
                # The other two modes need the opposite direction.
                if self.direction != 'CURRENT_TO_HISTORICAL':
                    location, rotation, scale = _invert_transforms(location, rotation, scale)

                has_location_change = any(abs(v) > 0.0001 for v in location)
                has_rotation_change = not (abs(rotation.w - 1.0) < 0.0001 and abs(rotation.x) < 0.0001 and abs(rotation.y) < 0.0001 and abs(rotation.z) < 0.0001)
                has_scale_change = any(abs(v - 1.0) > 0.0001 for v in scale)

                # A bone that keeps its own inherit_scale needs its entry even with an identity transform.
                keeps_inherit_scale = bone_name in inherit_scale_state
                if has_location_change or has_rotation_change or has_scale_change or keeps_inherit_scale:
                    preset_data[bone_name] = {
                        'location': list(location),
                        'rotation_quaternion': [rotation.w, rotation.x, rotation.y, rotation.z],
                        'scale': list(scale),
                        # NONE like Load and Apply as Rest Pose, except for a bone that keeps its own mode because of shear.
                        'inherit_scale': inherit_scale_state.get(bone_name, 'NONE')
                    }
                    bones_converted += 1
                else:
                    bones_skipped_identity += 1

            print(f"PRESET EXPORT: Saved {bones_converted} bones with changes, skipped {bones_skipped_identity} identity bones")

            presets_dir = os.path.join(bpy.utils.user_resource('SCRIPTS'), 'addons', 'nyarc_tools_presets')
            os.makedirs(presets_dir, exist_ok=True)
            preset_file = os.path.join(presets_dir, f"{self.preset_name}.json")

            full_preset_data = {
                "name": self.preset_name,
                "created_from": "pose_history",
                "source_entry": target_entry["name"],
                "export_mode": self.direction,
                "bone_count": bones_converted,
                "bones": preset_data,
                # Pose-history export computes flattened-equivalent transforms
                # (cumulative compose + invert, per-bone inherit_scale). Tag it so
                # the merge tool recognizes it as a valid flattened source.
                "flattened": True,
                # The loader reads this to convert locations to the units of the target armature.
                SOURCE_WORLD_SCALE_KEY: armature_world_scale(armature)[0],
            }

            with open(preset_file, 'w') as f:
                json.dump(full_preset_data, f, indent=2)
            sync_preset_list(context.scene.nyarc_tools_props)

            self.report({'INFO'}, f"Exported history '{target_entry['name']}' as preset '{self.preset_name}' ({bones_converted} bones)")
            print(f"PRESET EXPORT: Converted {bones_converted} bones from history to preset")
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to export preset: {str(e)}")
            print(f"PRESET EXPORT ERROR: {e}")
            import traceback
            traceback.print_exc()
            return {'CANCELLED'}

    def invoke(self, context, event):
        # The menu sets only the entry and the mode, so the default name comes from both.
        if not self.properties.is_property_set("preset_name"):
            props = getattr(context.scene, 'nyarc_tools_props', None)
            armature = props.bone_armature_object if props else None
            entries = get_pose_history(armature)["entries"] if armature else []
            entry_name = next((e["name"] for e in entries if e["id"] == self.entry_id), "History")
            self.preset_name = f"{EXPORT_NAME_PREFIX[self.direction]}_{entry_name.replace(' ', '_')[:15]}"
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.label(text=EXPORT_MODE_LABELS[self.direction], icon='EXPORT')
        layout.prop(self, "preset_name")


class ARMATURE_OT_rename_pose_history(Operator):
    """Rename a pose history entry"""
    bl_idname = "armature.rename_pose_history"
    bl_label = "Rename Pose"
    bl_description = "Rename this pose history entry"
    bl_options = {'REGISTER', 'UNDO'}

    entry_id: StringProperty(name="Entry ID")
    current_name: StringProperty(name="Current Name", default="")
    new_name: StringProperty(
        name="New Name",
        description="New name for this pose",
        default=""
    )

    def execute(self, context):
        props = getattr(context.scene, 'nyarc_tools_props', None)
        if not props or not props.bone_armature_object:
            self.report({'ERROR'}, "Please select an armature first")
            return {'CANCELLED'}

        armature = props.bone_armature_object

        # Validate new name
        if not self.new_name or self.new_name.strip() == "":
            self.report({'ERROR'}, "Please enter a valid name")
            return {'CANCELLED'}

        # Call rename function
        success, message = rename_pose_history_entry(armature, self.entry_id, self.new_name.strip())

        if success:
            self.report({'INFO'}, message)

            # Force UI refresh
            for area in context.screen.areas:
                if area.type == 'PROPERTIES':
                    area.tag_redraw()

            return {'FINISHED'}
        else:
            self.report({'ERROR'}, message)
            return {'CANCELLED'}

    def invoke(self, context, event):
        # Set default name to current name if not already set
        if not self.new_name:
            self.new_name = self.current_name

        # Show dialog to enter new name
        return context.window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context):
        layout = self.layout
        col = layout.column()

        # Show current name for reference
        if self.current_name:
            info_row = col.row()
            info_row.label(text=f"Current: {self.current_name}", icon='INFO')
            col.separator()

        # Input field for new name
        col.prop(self, "new_name")


# Registration classes - only if functions are available
if POSE_FUNCTIONS_AVAILABLE:
    classes = (
        ARMATURE_OT_revert_pose_history,
        ARMATURE_OT_rename_pose_history,
        ARMATURE_OT_pose_history_education_popup,
        ARMATURE_OT_pose_history_disable_warning,
        ARMATURE_OT_refresh_pose_history_ui,
        ARMATURE_OT_export_pose_history_to_preset,
        ARMATURE_OT_disable_and_delete_pose_history,
    )
else:
    classes = (
        ARMATURE_OT_pose_history_education_popup,  # Always available
        ARMATURE_OT_pose_history_disable_warning,  # Always available
        ARMATURE_OT_refresh_pose_history_ui,  # Always available
        ARMATURE_OT_disable_and_delete_pose_history,  # Always available
    )

def register():
    for cls in classes:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except:
            pass