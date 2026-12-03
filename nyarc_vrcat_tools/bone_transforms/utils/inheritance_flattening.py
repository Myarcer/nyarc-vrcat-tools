# Inheritance Flattening Module
# Solves inheritance context inconsistencies by flattening transforms during save/load
#
# PROBLEM SOLVED: When bones have different inherit_scale settings across history entries,
# the same pose transform values produce different visual results. This module ensures
# visual consistency by flattening inheritance during save and enforcing NONE during load.

import bpy
from mathutils import Vector, Quaternion, Matrix


# The loader skips transforms that are closer than this to identity, so the save does too.
_IDENTITY_TOLERANCE = 0.0001

# A solved basis that differs from its own loc/rot/scale rebuild by more than this holds shear.
_SHEAR_TOLERANCE = 1e-5


def _convert(bone, matrix, parent_pose, invert):
    """Convert matrix between the local space and the pose space of bone.

    Blender does the math, so all inherit_scale modes and connected bones behave as in the viewport.
    """
    if bone.parent is None:
        return bone.convert_local_to_pose(matrix, bone.matrix_local, invert=invert)
    return bone.convert_local_to_pose(
        matrix, bone.matrix_local,
        parent_matrix=parent_pose, parent_matrix_local=bone.parent.matrix_local,
        invert=invert)


def _has_shear(basis, location, rotation, scale):
    rebuilt = Matrix.LocRotScale(location, rotation, scale)
    tolerance = _SHEAR_TOLERANCE * max(1.0, max(abs(s) for s in scale))
    return any(abs(basis[i][j] - rebuilt[i][j]) > tolerance for i in range(3) for j in range(3))


def _is_identity(location, rotation, scale):
    t = _IDENTITY_TOLERANCE
    return (all(abs(c) < t for c in location) and abs(rotation.w - 1.0) < t and
            abs(rotation.x) < t and abs(rotation.y) < t and abs(rotation.z) < t and
            all(abs(s - 1.0) < t for s in scale))


def flatten_bone_transforms_for_save(armature, target_bone_names):
    """
    Calculate the pose transforms that rebuild the current pose with inherit_scale=NONE.

    The preset loader sets inherit_scale=NONE on every preset bone and on all of its
    descendants. So each bone gets the basis that gives its current armature-space pose
    under NONE. The solve uses the parent pose that the loader rebuilds, so an error
    cannot grow down a chain.

    A bone under a non-uniformly scaled parent can get shear from its own inherit_scale.
    A basis cannot hold shear, so that bone keeps its own inherit_scale and its entry
    has the 'inherit_scale' key. The loader sets that mode on the target bone.

    The armature is not modified and the mode does not change.

    Args:
        armature: Blender armature object
        target_bone_names: Set of bone names that have pose transforms

    Returns:
        dict: {bone_name: {location, rotation_quaternion, scale[, inherit_scale]}} for each
        bone whose flattened transform is not identity
    """
    try:
        bones = armature.data.bones
        pose_bones = armature.pose.bones
        ordered = sorted(bones, key=lambda b: len(b.parent_recursive))

        # The pose comes from the pose values and not from the evaluated pose,
        # so it is correct in Rest Position and before a depsgraph update.
        source_pose = {}
        for bone in ordered:
            parent_pose = source_pose[bone.parent.name] if bone.parent else None
            source_pose[bone.name] = _convert(bone, pose_bones[bone.name].matrix_basis, parent_pose, invert=False)

        # A descendant of a changed bone moves with it, and the loader sets NONE on it.
        affected = set()
        for name in target_bone_names:
            if name in bones:
                affected.add(name)
                affected.update(child.name for child in bones[name].children_recursive)

        flat_armature = armature.data.copy()
        try:
            for bone in flat_armature.bones:
                bone.inherit_scale = 'NONE'

            rebuilt_pose = {}
            flattened_data = {}
            for bone in ordered:
                name = bone.name
                if name not in affected:
                    continue
                parent_pose = None
                if bone.parent:
                    parent_pose = rebuilt_pose.get(bone.parent.name, source_pose[bone.parent.name])

                solve_bone = flat_armature.bones[name]
                basis = _convert(solve_bone, source_pose[name], parent_pose, invert=True)
                location, rotation, scale = basis.decompose()
                keep_inherit_scale = None
                if _has_shear(basis, location, rotation, scale):
                    solve_bone = bone
                    keep_inherit_scale = bone.inherit_scale
                    basis = _convert(solve_bone, source_pose[name], parent_pose, invert=True)
                    location, rotation, scale = basis.decompose()
                    print(f"FLATTEN SAVE: '{name}' keeps inherit_scale={keep_inherit_scale} (shear from a non-uniformly scaled parent)")

                identity = _is_identity(location, rotation, scale)
                if identity:
                    location, rotation, scale = Vector(), Quaternion(), Vector((1.0, 1.0, 1.0))
                rebuilt_pose[name] = _convert(
                    solve_bone, Matrix.LocRotScale(location, rotation, scale), parent_pose, invert=False)

                if identity and keep_inherit_scale is None:
                    continue
                entry = {
                    'location': [location.x, location.y, location.z],
                    'rotation_quaternion': [rotation.w, rotation.x, rotation.y, rotation.z],
                    'scale': [scale.x, scale.y, scale.z],
                }
                if keep_inherit_scale is not None:
                    entry['inherit_scale'] = keep_inherit_scale
                flattened_data[name] = entry
        finally:
            bpy.data.armatures.remove(flat_armature)

        print(f"FLATTEN SAVE: Calculated {len(flattened_data)} flattened bone transforms from {len(affected)} affected bones")
        return flattened_data

    except Exception as e:
        print(f"FLATTEN SAVE ERROR: {e}")
        import traceback
        traceback.print_exc()
        return {}


def get_all_descendants(parent_bone, inherit_scale_settings, descendants_set, depth=0):
    """
    Recursively get ALL descendants of a bone, regardless of inherit_scale settings.
    This is for pose history loading where we want to force inherit_scale=NONE on
    ALL descendants to prevent any unwanted visual scaling.
    
    Args:
        parent_bone: Parent bone to get descendants from
        inherit_scale_settings: Dict of bone_name -> inherit_scale (for logging)
        descendants_set: Set to add descendant bone names to
        depth: Current recursion depth for debug output
    """
    indent = "  " * depth
    
    for child in parent_bone.children:
        child_inherit_scale = inherit_scale_settings.get(child.name, 'FULL')
        descendants_set.add(child.name)
        print(f"{indent}+ Added descendant '{child.name}' (was inherit_scale={child_inherit_scale})")
        
        # Always continue to ALL children, regardless of inherit_scale
        get_all_descendants(child, inherit_scale_settings, descendants_set, depth + 1)


def prepare_bones_for_flattened_load(armature, target_bone_names):
    """
    Prepare bones for loading flattened transforms by setting inherit_scale=NONE
    on all target bones and ALL their descendants (for pose history loading).
    
    Args:
        armature: Blender armature object  
        target_bone_names: Set of bone names that will receive flattened transforms
        
    Returns:
        dict: Original inherit_scale settings for restoration
    """
    try:
        print(f"FLATTEN LOAD: Preparing {len(target_bone_names)} bones for flattened loading")
        
        # For pose history loading, we need ALL descendants, not just inheritance chains
        # This ensures skirt, spine, lower legs, etc. all get inherit_scale=NONE
        all_bones_to_flatten = set(target_bone_names)
        
        # Get current inherit_scale settings for analysis
        inherit_scale_settings = {}
        
        # Ensure the armature is the active object — do NOT save/restore original active
        if bpy.context.active_object != armature:
            bpy.context.view_layer.objects.active = armature
            bpy.context.view_layer.update()
        
        # Switch to edit mode via OBJECT (safe transition)
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='EDIT')
        
        for edit_bone in armature.data.edit_bones:
            inherit_scale_settings[edit_bone.name] = edit_bone.inherit_scale
        
        # Switch to pose mode via OBJECT (safe transition)
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='POSE')
        
        # Find ALL descendants of ALL target bones (not just scaled ones)
        # For preset/pose history loading, we want to prevent ANY unwanted inheritance
        for bone_name in target_bone_names:
            if bone_name in armature.pose.bones:
                pose_bone = armature.pose.bones[bone_name]
                print(f"FLATTEN LOAD: Finding ALL descendants of target bone '{bone_name}'")
                get_all_descendants(pose_bone, inherit_scale_settings, all_bones_to_flatten)
        
        print(f"FLATTEN LOAD: Total bones requiring inherit_scale=NONE: {len(all_bones_to_flatten)}")
        
        # Store original inherit_scale settings for restoration
        original_inherit_scales = {}
        
        # Switch back to edit mode via OBJECT (safe transition)
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='EDIT')
        
        # Set inherit_scale=NONE for ALL bones (target + descendants)
        for bone_name in all_bones_to_flatten:
            if bone_name in armature.data.edit_bones:
                edit_bone = armature.data.edit_bones[bone_name]
                original_inherit_scales[bone_name] = edit_bone.inherit_scale
                edit_bone.inherit_scale = 'NONE'
        
        print(f"FLATTEN LOAD: Set {len(original_inherit_scales)} bones to inherit_scale=NONE")
        
        # Switch to pose mode via OBJECT for transform loading (safe transition)
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='POSE')
        
        # Force scene update
        bpy.context.view_layer.update()
        bpy.context.view_layer.depsgraph.update()
        
        return original_inherit_scales
        
    except Exception as e:
        print(f"FLATTEN LOAD ERROR: {e}")
        import traceback
        traceback.print_exc()
        return {}


def restore_original_inherit_scales(armature, original_inherit_scales):
    """
    Restore original inherit_scale settings after flattened loading.
    
    Args:
        armature: Blender armature object
        original_inherit_scales: Dict of bone_name -> original inherit_scale
    """
    try:
        if not original_inherit_scales:
            return
        
        print(f"FLATTEN RESTORE: Restoring inherit_scale for {len(original_inherit_scales)} bones")
        
        # Ensure the armature is the active object — do NOT save/restore original active
        if bpy.context.active_object != armature:
            bpy.context.view_layer.objects.active = armature
            bpy.context.view_layer.update()
        
        # Switch to edit mode via OBJECT (safe transition)
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.mode_set(mode='EDIT')
        
        for bone_name, original_inherit_scale in original_inherit_scales.items():
            if bone_name in armature.data.edit_bones:
                edit_bone = armature.data.edit_bones[bone_name]
                edit_bone.inherit_scale = original_inherit_scale
        
        # Leave in OBJECT mode as clean neutral state
        bpy.ops.object.mode_set(mode='OBJECT')
        
        # Force scene update
        bpy.context.view_layer.update()
        
        print(f"FLATTEN RESTORE: Inheritance context restored")
        
    except Exception as e:
        print(f"FLATTEN RESTORE ERROR: {e}")
        import traceback
        traceback.print_exc()


# Convenience function for systems that want to handle restoration manually
def apply_flattened_transforms(armature, flattened_data):
    """
    Apply flattened transform data to bones (assumes inherit_scale=NONE already set).
    
    Args:
        armature: Blender armature object
        flattened_data: Dict of bone transforms from flatten_bone_transforms_for_save()
    """
    try:
        print(f"FLATTEN APPLY: Applying {len(flattened_data)} flattened transforms")
        
        # Ensure the armature is the active object — do NOT save/restore original active
        if bpy.context.active_object != armature:
            bpy.context.view_layer.objects.active = armature
            bpy.context.view_layer.update()
        
        # Ensure we're in pose mode via OBJECT (safe transition)
        if bpy.context.mode != 'POSE':
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            bpy.ops.object.mode_set(mode='POSE')
        
        applied_count = 0
        for bone_name, transform_data in flattened_data.items():
            if bone_name in armature.pose.bones:
                pose_bone = armature.pose.bones[bone_name]
                
                # Apply flattened transforms
                pose_bone.location = Vector(transform_data['location'])
                pose_bone.rotation_quaternion = Quaternion(transform_data['rotation_quaternion'])
                pose_bone.scale = Vector(transform_data['scale'])
                
                applied_count += 1
        
        # Force scene update
        bpy.context.view_layer.update()
        
        print(f"FLATTEN APPLY: Applied transforms to {applied_count} bones")
        
    except Exception as e:
        print(f"FLATTEN APPLY ERROR: {e}")
        import traceback
        traceback.print_exc()