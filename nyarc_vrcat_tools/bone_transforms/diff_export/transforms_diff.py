# Refactor step: X/Z mesh analysis and the Apply as Rest mesh bakers stay here until their own changes.

import bpy
import json
import os
from bpy.types import Object
from mathutils import Vector, Quaternion, Matrix
import bmesh

def should_skip_xz_scaling_analysis(bone_name: str) -> bool:
    """
    Determine if X/Z scaling analysis should be skipped for this bone.
    Temporary solution for coordinate space scaling issues.
    
    Based on research: certain bones (neck, head, spine) have coordinate space
    issues where X/Z scaling detection fails while Y scaling works correctly.
    
    Args:
        bone_name (str): Name of the bone to check
        
    Returns:
        bool: True if X/Z analysis should be skipped (use Y-only scaling)
    """
    # Bones known to have X/Z scaling coordinate space issues
    problematic_bones = [
        'neck', 'head', 'spine', 'chest',
        'upper chest', 'lower chest'
    ]
    
    bone_lower = bone_name.lower()
    return any(problem in bone_lower for problem in problematic_bones)

def analyze_bone_xyz_scaling_from_mesh(original_meshes: list[Object], modified_meshes: list[Object], bone_name: str, bone_head_pos: Vector, bone_tail_pos: Vector) -> tuple[float, float, bool]:
    """
    Reverse-engineer XYZ scaling by analyzing vertex displacement patterns.
    IMPROVED: Only analyzes vertices with exclusive bone influence and spatial filtering.
    TEMPORARY FIX: Skip X/Z analysis for problematic bones (neck, head, spine)
    
    Args:
        original_meshes (list): List of original mesh objects
        modified_meshes (list): List of modified mesh objects  
        bone_name (str): Name of the bone to analyze
        bone_head_pos (Vector): Bone head position in world space
        bone_tail_pos (Vector): Bone tail position in world space
        
    Returns:
        tuple: (x_scale, z_scale, success) - Returns scaling factors and success flag
    """
    try:
        print(f"MESH ANALYSIS IMPROVED: Analyzing XYZ scaling for bone '{bone_name}'")
        
        # TEMPORARY FIX: Skip X/Z analysis for problematic bones
        if should_skip_xz_scaling_analysis(bone_name):
            print(f"SCALING FIX: Skipping X/Z analysis for '{bone_name}' - coordinate space issues detected")
            print(f"            Using Y-only scaling (X=1.0, Z=1.0) as temporary solution")
            print(f"            See X_Z_AXIS_SCALING_ANALYSIS.md for details")
            return 1.0, 1.0, False  # Force X=1.0, Z=1.0, success=False
        
        # Calculate bone geometry for reference points
        bone_center = (bone_head_pos + bone_tail_pos) / 2.0
        bone_vector = bone_tail_pos - bone_head_pos
        bone_length = bone_vector.length
        
        print(f"MESH ANALYSIS: Bone head: {bone_head_pos}")
        print(f"MESH ANALYSIS: Bone tail: {bone_tail_pos}")
        print(f"MESH ANALYSIS: Bone center: {bone_center}")
        print(f"MESH ANALYSIS: Bone length: {bone_length:.3f}")
        
        x_scale_samples = []
        z_scale_samples = []
        vertices_analyzed = 0
        exclusive_vertices_found = 0
        mixed_weight_vertices_skipped = 0
        
        # Find matching meshes (flexible name matching for Blender's duplicate naming)
        mesh_pairs = []
        for orig_mesh in original_meshes:
            for mod_mesh in modified_meshes:
                orig_base = orig_mesh.name
                mod_base = mod_mesh.name
                
                # Remove common Blender suffixes (.001, .002, .003, etc.)
                import re
                orig_base = re.sub(r'\.\d{3}$', '', orig_base)
                mod_base = re.sub(r'\.\d{3}$', '', mod_base)
                
                # Check for exact match, base name match, or similar names
                if (orig_mesh.name == mod_mesh.name or  # Exact match
                    orig_base == mod_base or  # Base name match (e.g., "Body all" matches "Body all")
                    (orig_base in mod_mesh.name and len(orig_base) > 5) or  # Original base in modified name
                    (mod_base in orig_mesh.name and len(mod_base) > 5)):  # Modified base in original name
                    mesh_pairs.append((orig_mesh, mod_mesh))
                    print(f"MESH ANALYSIS: Matched '{orig_mesh.name}' with '{mod_mesh.name}'")
                    break
        
        if not mesh_pairs:
            print(f"MESH ANALYSIS: No matching meshes found between original and modified")
            return 1.0, 1.0, False
        
        print(f"MESH ANALYSIS: Found {len(mesh_pairs)} mesh pairs to analyze")
        
        # Analyze each mesh pair
        for orig_mesh, mod_mesh in mesh_pairs:
            # Find vertex group for this bone
            target_vertex_group = None
            for vg in mod_mesh.vertex_groups:
                if vg.name == bone_name or bone_name.lower() in vg.name.lower():
                    target_vertex_group = vg
                    break
            
            if not target_vertex_group:
                print(f"MESH ANALYSIS: No vertex group found for bone '{bone_name}' in mesh '{mod_mesh.name}'")
                continue
                
            print(f"MESH ANALYSIS: Found vertex group '{target_vertex_group.name}' in mesh '{mod_mesh.name}'")
            
            # IMPROVED: Find vertices with EXCLUSIVE bone influence (weight=1.0 for target, 0.0 for others)
            exclusive_vertices = []
            
            for vertex_idx, vertex in enumerate(mod_mesh.data.vertices):
                # Check all vertex groups this vertex belongs to
                vertex_weights = {}
                for group in vertex.groups:
                    if group.group < len(mod_mesh.vertex_groups):
                        group_name = mod_mesh.vertex_groups[group.group].name
                        vertex_weights[group_name] = group.weight
                
                # Check if this vertex has exclusive influence from our target bone
                target_weight = vertex_weights.get(target_vertex_group.name, 0.0)
                
                # Debug output for first few vertices
                if vertex_idx < 5:
                    print(f"MESH DEBUG: Vertex {vertex_idx} weights: {vertex_weights}")
                
                # EXCLUSIVE FILTERING: Only vertices with full weight for target bone and no other influences
                if target_weight >= 0.99:  # Allow tiny floating point errors
                    # Check if vertex has no significant weight in other bones
                    other_weights = [w for name, w in vertex_weights.items() if name != target_vertex_group.name and w > 0.01]
                    
                    if not other_weights:  # No other bone influences
                        # SPATIAL FILTERING: Only vertices in middle 50% of bone (25%-75% along bone axis)
                        vertex_pos = mod_mesh.matrix_world @ vertex.co
                        
                        # Project vertex onto bone axis to find position along bone
                        bone_to_vertex = vertex_pos - bone_head_pos
                        if bone_length > 0:
                            projection_ratio = bone_to_vertex.dot(bone_vector) / (bone_length * bone_length)
                            
                            # Only use vertices in middle section of bone (avoids joint areas)
                            if 0.25 <= projection_ratio <= 0.75:
                                exclusive_vertices.append(vertex_idx)
                                exclusive_vertices_found += 1
                                print(f"MESH ANALYSIS: EXCLUSIVE vertex {vertex_idx} - weight: {target_weight:.3f}, position: {projection_ratio:.2f} along bone")
                            else:
                                print(f"MESH DEBUG: Vertex {vertex_idx} outside middle section: {projection_ratio:.2f}")
                        else:
                            # Zero-length bone, just use the vertex
                            exclusive_vertices.append(vertex_idx)
                            exclusive_vertices_found += 1
                    else:
                        mixed_weight_vertices_skipped += 1
                        if vertex_idx < 10:  # Debug first few mixed vertices
                            print(f"MESH DEBUG: Vertex {vertex_idx} MIXED WEIGHTS - target: {target_weight:.3f}, others: {other_weights}")
            
            print(f"MESH ANALYSIS: Found {len(exclusive_vertices)} exclusive vertices for '{bone_name}'")
            print(f"MESH ANALYSIS: Exclusive vertices found: {exclusive_vertices_found}")
            print(f"MESH ANALYSIS: Mixed weight vertices skipped: {mixed_weight_vertices_skipped}")
            
            if not exclusive_vertices:
                print(f"MESH ANALYSIS: No exclusive vertices found for bone '{bone_name}' - all vertices have mixed bone influences")
                continue
            
            # Prioritize vertices but use more if available (up to 50 for better accuracy)
            sample_vertices = exclusive_vertices[:50] if len(exclusive_vertices) > 50 else exclusive_vertices
            print(f"MESH ANALYSIS: Analyzing {len(sample_vertices)} exclusive vertex samples")
            
            for vert_idx in sample_vertices:
                if vert_idx >= len(orig_mesh.data.vertices):
                    continue  # Skip if vertex doesn't exist in original
                    
                # Get vertex positions in world space
                orig_pos = orig_mesh.matrix_world @ orig_mesh.data.vertices[vert_idx].co
                mod_pos = mod_mesh.matrix_world @ mod_mesh.data.vertices[vert_idx].co
                
                # Calculate distances from bone center (using absolute distance for scaling analysis)
                orig_x_dist = abs(orig_pos.x - bone_center.x)
                orig_z_dist = abs(orig_pos.z - bone_center.z)
                
                mod_x_dist = abs(mod_pos.x - bone_center.x)
                mod_z_dist = abs(mod_pos.z - bone_center.z)
                
                # Only analyze vertices that are far enough from bone center (avoid division by zero)
                if orig_x_dist > 0.005:  # 0.5cm minimum distance (more sensitive)
                    x_scale_ratio = mod_x_dist / orig_x_dist
                    x_scale_samples.append(x_scale_ratio)
                    print(f"MESH ANALYSIS: EXCLUSIVE Vertex {vert_idx} X-scale: {x_scale_ratio:.3f} (dist: {orig_x_dist:.3f} -> {mod_x_dist:.3f})")
                
                if orig_z_dist > 0.005:  # 0.5cm minimum distance (more sensitive)
                    z_scale_ratio = mod_z_dist / orig_z_dist
                    z_scale_samples.append(z_scale_ratio)
                    print(f"MESH ANALYSIS: EXCLUSIVE Vertex {vert_idx} Z-scale: {z_scale_ratio:.3f} (dist: {orig_z_dist:.3f} -> {mod_z_dist:.3f})")
                
                vertices_analyzed += 1
        
        # Calculate final scaling from samples with improved validation
        if not x_scale_samples and not z_scale_samples:
            print(f"MESH ANALYSIS: No valid scaling samples found for bone '{bone_name}'")
            print(f"MESH ANALYSIS: This is expected for bones with no exclusive vertices or no scaling")
            return 1.0, 1.0, False
        
        # IMPROVED outlier filtering with tighter tolerance for exclusive vertices
        def filter_outliers_strict(samples, tolerance=0.5):  # 50% tolerance instead of 200%
            if not samples:
                return []
            if len(samples) <= 2:
                return samples  # Don't filter if too few samples
                
            avg = sum(samples) / len(samples)
            median = sorted(samples)[len(samples)//2]
            
            # Use median-based filtering for better outlier detection
            filtered = [s for s in samples if abs(s - median) / median < tolerance]
            
            print(f"MESH DEBUG: Outlier filtering - original: {len(samples)}, filtered: {len(filtered)}")
            print(f"MESH DEBUG: Average: {avg:.3f}, Median: {median:.3f}")
            
            return filtered if filtered else samples  # Return originals if all filtered out
        
        x_scale_filtered = filter_outliers_strict(x_scale_samples, tolerance=0.3)  # 30% tolerance
        z_scale_filtered = filter_outliers_strict(z_scale_samples, tolerance=0.3)  # 30% tolerance
        
        # Calculate final scaling values with validation
        x_scale = sum(x_scale_filtered) / len(x_scale_filtered) if x_scale_filtered else 1.0
        z_scale = sum(z_scale_filtered) / len(z_scale_filtered) if z_scale_filtered else 1.0
        
        # VALIDATION: Check if results are reasonable
        x_valid = 0.1 <= x_scale <= 10.0  # Scaling should be between 10% and 1000%
        z_valid = 0.1 <= z_scale <= 10.0
        
        print(f"MESH ANALYSIS IMPROVED: Final results for '{bone_name}':")
        print(f"  X-scale: {x_scale:.3f} (from {len(x_scale_filtered)}/{len(x_scale_samples)} samples) - {'VALID' if x_valid else 'INVALID'}")
        print(f"  Z-scale: {z_scale:.3f} (from {len(z_scale_filtered)}/{len(z_scale_samples)} samples) - {'VALID' if z_valid else 'INVALID'}")
        print(f"  Exclusive vertices analyzed: {vertices_analyzed}")
        print(f"  Mixed weight vertices skipped: {mixed_weight_vertices_skipped}")
        
        # VALIDATION: Only return success if we have valid exclusive vertex data
        has_valid_samples = (len(x_scale_filtered) >= 2 or len(z_scale_filtered) >= 2)
        has_reasonable_values = x_valid and z_valid
        
        success = has_valid_samples and has_reasonable_values and exclusive_vertices_found > 0
        
        if not success:
            print(f"MESH ANALYSIS: FAILED validation for '{bone_name}' - falling back to matrix-based scaling")
            print(f"  Reason: exclusive_vertices={exclusive_vertices_found}, valid_samples={has_valid_samples}, reasonable_values={has_reasonable_values}")
            return 1.0, 1.0, False
            
        print(f"MESH ANALYSIS: SUCCESS - Using exclusive vertex analysis for '{bone_name}'")
        return x_scale, z_scale, success
        
    except Exception as e:
        print(f"MESH ANALYSIS ERROR for bone '{bone_name}': {e}")
        return 1.0, 1.0, False

import numpy as np


def apply_armature_to_mesh_with_no_shape_keys(armature_obj, mesh_obj):
    """Apply armature deformation to mesh without shape keys"""
    print(f"Applying armature to mesh {mesh_obj.name} with no shape keys")
    
    # Store current active object
    original_active = bpy.context.view_layer.objects.active
    original_selected = bpy.context.selected_objects[:]
    
    try:
        # Make mesh active and selected
        bpy.ops.object.select_all(action='DESELECT')
        mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh_obj
        
        # Add temporary armature modifier
        armature_mod = mesh_obj.modifiers.new('TempPoseToRest', 'ARMATURE')
        armature_mod.object = armature_obj
        mod_name = armature_mod.name
        print(f"Added modifier: {mod_name}")
        
        # Move to top of modifier stack
        if bpy.app.version >= (2, 90, 0):
            bpy.ops.object.modifier_move_to_index(modifier=mod_name, index=0)
        else:
            # For older Blender versions, move up manually
            armature_mod_index = len(mesh_obj.modifiers) - 1
            for _ in range(armature_mod_index):
                bpy.ops.object.modifier_move_up(modifier=mod_name)
        
        # Apply the modifier
        print(f"Applying modifier: {mod_name}")
        bpy.ops.object.modifier_apply(modifier=mod_name)
        print(f"Applied modifier successfully")
        
    finally:
        # Restore original selection
        bpy.ops.object.select_all(action='DESELECT')
        for obj in original_selected:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = original_active

def apply_armature_to_mesh_with_shape_keys(armature_obj, mesh_obj):
    """Apply armature deformation to mesh with shape keys (CATS method)"""
    print(f"Applying armature to mesh {mesh_obj.name} with shape keys")
    
    # Store current active object and selection
    original_active = bpy.context.view_layer.objects.active
    original_selected = bpy.context.selected_objects[:]
    
    try:
        # Make mesh active
        bpy.ops.object.select_all(action='DESELECT')
        mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh_obj
        
        # Save current state
        old_active_shape_key_index = mesh_obj.active_shape_key_index
        old_show_only_shape_key = mesh_obj.show_only_shape_key
        
        # Enable shape key pinning
        mesh_obj.show_only_shape_key = True
        
        # Store and temporarily disable shape key properties
        me = mesh_obj.data
        shape_key_vertex_groups = []
        shape_key_mutes = []
        key_blocks = me.shape_keys.key_blocks
        
        print(f"Processing {len(key_blocks)} shape keys")
        
        for shape_key in key_blocks:
            shape_key_vertex_groups.append(shape_key.vertex_group)
            shape_key.vertex_group = ''
            shape_key_mutes.append(shape_key.mute)
            shape_key.mute = False
        
        # Disable all existing modifiers temporarily
        mods_to_reenable_viewport = []
        for mod in mesh_obj.modifiers:
            if mod.show_viewport:
                mod.show_viewport = False
                mods_to_reenable_viewport.append(mod)
        
        # Add temporary armature modifier
        armature_mod = mesh_obj.modifiers.new('TempPoseToRest', 'ARMATURE')
        armature_mod.object = armature_obj
        print(f"Added temporary modifier: {armature_mod.name}")
        
        # Prepare for evaluation
        co_length = len(me.vertices) * 3
        eval_verts_cos_array = np.empty(co_length, dtype=np.single)
        depsgraph = None
        evaluated_mesh_obj = None
        
        def get_eval_cos_array():
            nonlocal depsgraph, evaluated_mesh_obj
            if depsgraph is None or evaluated_mesh_obj is None:
                depsgraph = bpy.context.evaluated_depsgraph_get()
                evaluated_mesh_obj = mesh_obj.evaluated_get(depsgraph)
            else:
                depsgraph.update()
            evaluated_mesh_obj.data.vertices.foreach_get('co', eval_verts_cos_array)
            return eval_verts_cos_array
        
        # Apply armature deformation to each shape key
        for i, shape_key in enumerate(key_blocks):
            print(f"Processing shape key {i}: {shape_key.name}")
            # Set active shape key (with pinning, this shows only this shape key)
            mesh_obj.active_shape_key_index = i
            
            # Get evaluated vertex positions (shape key + armature deformation)
            evaluated_cos = get_eval_cos_array()
            
            # Update shape key with evaluated positions
            shape_key.data.foreach_set('co', evaluated_cos)
            
            # For basis shape key, also update mesh vertices
            if i == 0:
                mesh_obj.data.vertices.foreach_set('co', evaluated_cos)
        
        # Restore original state
        for mod in mods_to_reenable_viewport:
            mod.show_viewport = True
        mesh_obj.modifiers.remove(armature_mod)
        print("Removed temporary modifier")
        
        for shape_key, vertex_group, mute in zip(key_blocks, shape_key_vertex_groups, shape_key_mutes):
            shape_key.vertex_group = vertex_group
            shape_key.mute = mute
            
        mesh_obj.active_shape_key_index = old_active_shape_key_index
        mesh_obj.show_only_shape_key = old_show_only_shape_key
        print("Restored original shape key state")
        
    finally:
        # Restore original selection
        bpy.ops.object.select_all(action='DESELECT')
        for obj in original_selected:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = original_active