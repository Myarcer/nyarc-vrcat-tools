# World space surface of a mesh. Robust Transfer and the Clipping Guard read meshes through it.

from dataclasses import dataclass

import numpy as np
from bpy.types import Object

from .geometry import Floats, Ints, group_weights, key_coords, mesh_of, read_array, vertex_coords


@dataclass(frozen=True)
class Surface:
    """World space vertices, loop triangles and vertex normals of the base mesh, without modifiers."""

    verts: Floats
    faces: Ints
    normals: Floats


def world_matrix(obj: Object) -> tuple[Floats, Floats]:
    """3x3 part and translation of the world matrix."""
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    return matrix[:3, :3], matrix[:3, 3]


def world_surface(obj: Object) -> Surface:
    # The base mesh has one vertex per shape key point. A Mirror or Subdivision modifier would add vertices.
    mesh = mesh_of(obj)
    mesh.calc_loop_triangles()
    rotation, offset = world_matrix(obj)
    verts = vertex_coords(mesh) @ rotation.T + offset
    faces = read_array(mesh.loop_triangles, "vertices", 3, np.int32).astype(np.int64)
    # Each corner adds its normal once per triangle it belongs to.
    corners = read_array(mesh.loop_triangles, "loops", 3, np.int32).ravel()
    corner_verts = read_array(mesh.loops, "vertex_index", 1, np.int32)[:, 0]
    corner_normals = read_array(mesh.corner_normals, "vector", 3, np.float32).astype(np.float64)
    normals = np.zeros_like(verts)
    np.add.at(normals, corner_verts[corners], corner_normals[corners] @ rotation.T)
    return Surface(verts, faces, unit(normals))


def unit(vectors: Floats) -> Floats:
    """Vectors with length 1. A zero vector stays zero."""
    lengths = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(lengths > 0, lengths, 1.0)


def key_displacements(obj: Object, key_name: str) -> Floats | None:
    """World space displacement of each vertex in a shape key, or None when the key is missing."""
    keys = mesh_of(obj).shape_keys
    if keys is None or key_name not in keys.key_blocks:
        return None
    key = keys.key_blocks[key_name]
    # Blender moves a vertex by (key - relative key) * vertex group weight, so the transfer takes that delta.
    local = key_coords(key) - key_coords(key.relative_key)
    if key.vertex_group in obj.vertex_groups:
        local *= group_weights(obj, obj.vertex_groups[key.vertex_group].index)[:, None]
    return local @ world_matrix(obj)[0].T


def barycentric(points: Floats, corners: Floats) -> Floats:
    """Weights of the 3 corners (K, 3, 3) for points (K, 3) on or near each triangle."""
    edge0, edge1 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    to_point = points - corners[:, 0]
    d00, d01, d11 = (edge0 * edge0).sum(1), (edge0 * edge1).sum(1), (edge1 * edge1).sum(1)
    d20, d21 = (to_point * edge0).sum(1), (to_point * edge1).sum(1)
    denom = d00 * d11 - d01 * d01
    # The limit scales with the edges. A fixed limit takes the 1 mm triangles of teeth for flat ones.
    flat = denom <= 1e-10 * d00 * d11
    inverse = 1.0 / np.where(flat, 1.0, denom)
    u = (d11 * d20 - d01 * d21) * inverse
    v = (d00 * d21 - d01 * d20) * inverse
    weights = np.clip(np.stack([1.0 - u - v, u, v], axis=1), 0.0, 1.0)
    total = weights.sum(1, keepdims=True)
    weights = np.where(total > 0, weights / np.where(total > 0, total, 1.0), weights)
    # A degenerate triangle takes all from its first corner.
    weights[flat] = [1.0, 0.0, 0.0]
    return weights
