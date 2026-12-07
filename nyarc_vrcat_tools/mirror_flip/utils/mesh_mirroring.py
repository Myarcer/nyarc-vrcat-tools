# Mesh side of mirror flip: mirrored copies of mesh objects and their vertex groups.

import numpy as np

from .bone_mirroring import axis_index
from ..naming import flip_side_name, add_side_to_name

# Bones get new mirror bones only when mesh has larger weights on them.
# Weight paint often leaves smaller traces on bones that do not move mesh.
_SIGNIFICANT_WEIGHT = 0.1


def armature_of(mesh_obj):
    """Return armature that deforms mesh, or None."""
    for modifier in mesh_obj.modifiers:
        if modifier.type == 'ARMATURE' and modifier.object:
            return modifier.object
    if mesh_obj.parent and mesh_obj.parent.type == 'ARMATURE':
        return mesh_obj.parent
    return None


def weighted_bone_names(mesh_obj, armature_obj):
    """Return (bones with significant weight, all bones with vertex group)."""
    groups = mesh_obj.vertex_groups
    highest = [0.0] * len(groups)
    for vertex in mesh_obj.data.vertices:
        for element in vertex.groups:
            if element.weight > highest[element.group]:
                highest[element.group] = element.weight
    bones = armature_obj.data.bones
    with_group = [group.name for group in groups if group.name in bones]
    significant = [group.name for group in groups
                   if group.name in bones and highest[group.index] > _SIGNIFICANT_WEIGHT]
    return significant, with_group


def _corner_keys(mesh):
    """Return one number per face corner that names its face and vertex."""
    corner_vertex = np.empty(len(mesh.loops), dtype=np.int64)
    mesh.loops.foreach_get("vertex_index", corner_vertex)
    totals = np.empty(len(mesh.polygons), dtype=np.int64)
    mesh.polygons.foreach_get("loop_total", totals)
    corner_face = np.repeat(np.arange(len(totals), dtype=np.int64), totals)
    return corner_face * (len(mesh.vertices) + 1) + corner_vertex


def mirror_mesh_object(mesh_obj, reflection_world):
    """Return copy of object with its mesh mirrored by given world matrix.

    Copy keeps object transform of source, so no object gets negative scale.
    """
    copy = mesh_obj.copy()
    copy.data = mesh_obj.data.copy()
    for collection in mesh_obj.users_collection:
        collection.objects.link(copy)

    mesh = copy.data
    world = mesh_obj.matrix_world
    local = world.inverted() @ reflection_world @ world

    # Blender stores custom normals relative to face corners. Read them as directions before
    # mirror step and write them back after it, or mirrored copy gets wrong shading.
    custom_normals = None
    if mesh.has_custom_normals:
        normals = np.empty(len(mesh.loops) * 3, dtype=np.float32)
        mesh.corner_normals.foreach_get("vector", normals)
        normal_matrix = np.array(local.to_3x3().inverted().transposed(), dtype=np.float32)
        normals = normals.reshape(-1, 3) @ normal_matrix.T
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / np.where(lengths > 0.0, lengths, 1.0)
        custom_normals = normals[np.argsort(_corner_keys(mesh), kind='stable')]

    mesh.transform(local, shape_keys=True)
    # Mirror step turns each face inside out. Flip gives faces their outside again.
    mesh.flip_normals()

    if custom_normals is not None:
        # Flip changes corner order in each face. Face and vertex of each corner stay.
        order = np.argsort(_corner_keys(mesh), kind='stable')
        restored = np.empty_like(custom_normals)
        restored[order] = custom_normals
        mesh.normals_split_custom_set(restored.tolist())
    mesh.update()
    return copy


def mirrored_object_name(mesh_obj, armature_obj, axis):
    """Return name for mirrored copy of object, or None when object has no side.

    Objects on mirror plane have no side. Their copy gets Blender number suffix.
    """
    flipped = flip_side_name(mesh_obj.name, axis)
    if flipped:
        return flipped
    mesh = mesh_obj.data
    if not mesh.vertices:
        return None
    index = axis_index(axis)
    plane = armature_obj.matrix_world.translation[index] if armature_obj else 0.0
    # Vertex positions give side. Object bound box can be out of date after mesh edits.
    points = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", points)
    row = np.array(mesh_obj.matrix_world, dtype=np.float32)[index]
    distances = points.reshape(-1, 3) @ row[:3] + row[3] - plane
    middle = (float(distances.min()) + float(distances.max())) / 2.0
    size = float(distances.max()) - float(distances.min())
    if abs(middle) <= max(size * 1e-3, 1e-7):
        return None
    # Copy lies across mirror plane from source.
    return add_side_to_name(mesh_obj.name, positive_side=middle < 0.0, axis=axis)


def remap_vertex_groups(mesh_obj, mapping):
    """Rename vertex groups of mirrored mesh to mirror bones. Returns renamed count.

    Two steps through temporary names, because meshes with weights on both sides swap
    "Leg.L" and "Leg.R".
    """
    groups = mesh_obj.vertex_groups
    moves = [(group, mapping[group.name]) for group in groups
             if mapping.get(group.name) and mapping[group.name] != group.name]
    moving = {group.name for group, _ in moves}
    renamed = 0
    pending = []
    for number, (group, target) in enumerate(moves):
        if target in groups and target not in moving:
            # Another group that stays has target name. Keep both groups unchanged.
            continue
        group.name = f"__nyarc_flip_{number}"
        pending.append((group, target))
    for group, target in pending:
        group.name = target
        renamed += 1
    return renamed


def rename_shape_keys(mesh_obj, mapping):
    """Shape keys named after bones follow those bones to their mirror names."""
    keys = mesh_obj.data.shape_keys
    if not keys:
        return
    pairs = sorted(((old, new) for old, new in mapping.items() if old != new),
                   key=lambda pair: len(pair[0]), reverse=True)
    for key in keys.key_blocks[1:]:
        for old, new in pairs:
            if old in key.name:
                key.name = key.name.replace(old, new)
                break
