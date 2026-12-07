# Robust Transfer: shape key transfer by harmonic inpainting, after "Robust Skin Weights Transfer via
# Weight Inpainting" (Abdrashitov et al., SIGGRAPH Asia 2023), with 3D displacements in place of weights.
# Target vertices close to the source surface take its displacement. A Laplacian solve fills in the rest.
# scipy and robust_laplacian load from the deps folder at run time. Stubs cannot see them, so values are Any.

import importlib
from dataclasses import dataclass
from typing import Any, Literal

import bpy
import numpy as np
from bpy.types import Object, Operator
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from ..geometry import (
    Floats,
    Ints,
    components,
    directed_edges,
    group_weights,
    key_coords,
    mesh_of,
    read_array,
    set_key_coords,
    vertex_coords,
)
from ..masks import show_match_quality
from . import IMPORT_FAILURES

Laplacian = Literal["MESH", "POINT_CLOUD"]


@dataclass(frozen=True)
class RobustSettings:
    distance: float
    normal: float
    laplacian: Laplacian
    smooth_iterations: int
    handle_islands: bool
    show_debug: bool


@dataclass(frozen=True)
class _Surface:
    """World space vertices, loop triangles and vertex normals of the base mesh, without modifiers."""

    verts: Floats
    faces: Ints
    normals: Floats


def _world(obj: Object) -> tuple[Floats, Floats]:
    """3x3 part and translation of the world matrix."""
    matrix = np.array(obj.matrix_world, dtype=np.float64)
    return matrix[:3, :3], matrix[:3, 3]


def _surface(obj: Object) -> _Surface:
    # The base mesh has one vertex per shape key point. A Mirror or Subdivision modifier would add vertices.
    mesh = mesh_of(obj)
    mesh.calc_loop_triangles()
    rotation, offset = _world(obj)
    verts = vertex_coords(mesh) @ rotation.T + offset
    faces = read_array(mesh.loop_triangles, "vertices", 3, np.int32).astype(np.int64)
    # Each corner adds its normal once per triangle it belongs to.
    corners = read_array(mesh.loop_triangles, "loops", 3, np.int32).ravel()
    corner_verts = read_array(mesh.loops, "vertex_index", 1, np.int32)[:, 0]
    corner_normals = read_array(mesh.corner_normals, "vector", 3, np.float32).astype(np.float64)
    normals = np.zeros_like(verts)
    np.add.at(normals, corner_verts[corners], corner_normals[corners] @ rotation.T)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    return _Surface(verts, faces, normals / np.where(lengths == 0, 1.0, lengths))


def _source_displacements(obj: Object, key_name: str) -> Floats | None:
    """World space displacement of each source vertex, or None when the key is missing."""
    keys = mesh_of(obj).shape_keys
    if keys is None or key_name not in keys.key_blocks:
        return None
    key = keys.key_blocks[key_name]
    # Blender moves a vertex by (key - relative key) * vertex group weight, so the transfer takes that delta.
    local = key_coords(key) - key_coords(key.relative_key)
    if key.vertex_group in obj.vertex_groups:
        local *= group_weights(obj, obj.vertex_groups[key.vertex_group].index)[:, None]
    return local @ _world(obj)[0].T


def _barycentric(points: Floats, corners: Floats) -> Floats:
    """Weights of the 3 corners (K, 3, 3) for points (K, 3) on or near each triangle."""
    edge0, edge1 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    to_point = points - corners[:, 0]
    d00, d01, d11 = (edge0 * edge0).sum(1), (edge0 * edge1).sum(1), (edge1 * edge1).sum(1)
    d20, d21 = (to_point * edge0).sum(1), (to_point * edge1).sum(1)
    denom = d00 * d11 - d01 * d01
    flat = np.abs(denom) < 1e-12
    inverse = 1.0 / np.where(flat, 1.0, denom)
    u = (d11 * d20 - d01 * d21) * inverse
    v = (d00 * d21 - d01 * d20) * inverse
    weights = np.clip(np.stack([1.0 - u - v, u, v], axis=1), 0.0, 1.0)
    total = weights.sum(1, keepdims=True)
    weights = np.where(total > 0, weights / np.where(total > 0, total, 1.0), weights)
    # A degenerate triangle takes all from its first corner.
    weights[flat] = [1.0, 0.0, 0.0]
    return weights


def _match(
    source: _Surface, displacements: Floats, target: _Surface, settings: RobustSettings
) -> tuple[Ints, Floats, Floats]:
    """Target vertices close to the source surface, their displacements and their distances."""
    # Stubs type FromPolygons as returning None, so the tree is Any here.
    bvh: Any = BVHTree.FromPolygons(  # pyright: ignore[reportUnknownMemberType] -- stub leaves arguments untyped
        source.verts.tolist(), source.faces.tolist(), all_triangles=True
    )
    count = len(target.verts)
    faces, points, distances = np.full(count, -1), np.zeros((count, 3)), np.full(count, np.inf)
    for index, co in enumerate(target.verts.tolist()):
        location, _normal, face, distance = bvh.find_nearest(Vector(co))
        if location is not None and face is not None and distance is not None:
            faces[index], points[index], distances[index] = face, location, distance
    found = faces >= 0
    corners = source.faces[faces[found]]
    weights = _barycentric(points[found], source.verts[corners])[:, :, None]
    moved, normals = np.zeros((count, 3)), np.zeros((count, 3))
    moved[found] = (weights * displacements[corners]).sum(1)
    normals[found] = (weights * source.normals[corners]).sum(1)
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals /= np.where(lengths > 0, lengths, 1.0)
    # The normal test accepts flipped normals too.
    facing = np.abs((target.normals * normals).sum(1)) > settings.normal
    valid = np.isfinite(distances) & (distances < settings.distance) & facing
    return np.flatnonzero(valid).astype(np.int64), moved[valid], distances[valid]


def _triangle_pairs(faces: Ints) -> Ints:
    return faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)


def _has_poor_island(op: Operator, target: _Surface, matched: Ints) -> bool:
    """Report each mesh island with less than 10 % matched vertices. True when one exists."""
    op.report({"INFO"}, "\n=== STAGE 1.5: MESH ISLAND HANDLING ===")
    labels = components(len(target.verts), _triangle_pairs(target.faces))
    islands, sizes = np.unique(labels, return_counts=True)
    hits = np.bincount(labels[matched], minlength=len(labels))[islands]
    op.report({"INFO"}, f"Found {len(islands)} mesh component(s)")
    poor = hits / sizes < 0.1
    for size, hit in zip(sizes[poor], hits[poor], strict=True):
        op.report({"INFO"}, f"  Island with {size} verts has {hit / size * 100:.1f}% matches")
    if poor.any():
        op.report({"INFO"}, "Enabling Point Cloud Laplacian for island handling")
    else:
        op.report({"INFO"}, "All islands have adequate match coverage")
    return bool(poor.any())


def _laplacian(op: Operator, target: _Surface, kind: Laplacian) -> tuple[Any, Any]:
    """Laplacian and mass matrix of the target."""
    library = importlib.import_module("robust_laplacian")
    # A mesh without faces has no mesh Laplacian, so it takes the point cloud one.
    if kind == "MESH" and len(target.faces):
        try:
            return library.mesh_laplacian(target.verts, target.faces)
        except (ValueError, RuntimeError) as error:
            op.report({"WARNING"}, f"Mesh Laplacian failed: {error}, falling back to point cloud")
    return library.point_cloud_laplacian(target.verts)


def _inpaint(op: Operator, target: _Surface, matched: Ints, known: Floats, kind: Laplacian) -> Floats | None:
    """Displacement of each target vertex, None after an error report.

    Known ones stay, the rest minimize x^T Q x with Q = L^T M^-1 L.
    """
    sparse = importlib.import_module("scipy.sparse")
    linalg = importlib.import_module("scipy.sparse.linalg")
    laplacian, mass = _laplacian(op, target, kind)
    energy = laplacian.T @ sparse.diags(1.0 / mass.diagonal()) @ laplacian
    result = np.zeros((len(target.verts), 3))
    result[matched] = known
    unknown = np.setdiff1d(np.arange(len(target.verts)), matched)
    if not len(unknown):
        return result
    rows = energy[unknown, :]
    for axis, name in enumerate("XYZ"):
        try:
            solved = np.asarray(linalg.spsolve(rows[:, unknown], -rows[:, matched] @ known[:, axis]))
        except RuntimeError as error:
            op.report({"ERROR"}, f"Robust solve failed on {name} axis: {error}")
            return None
        # A singular matrix gives NaN with only a warning, so the solution must be finite.
        if not np.isfinite(solved).all():
            op.report({"ERROR"}, f"Robust solve failed on {name} axis: no finite solution")
            return None
        result[unknown, axis] = solved
    return result


def _post_smooth(target: _Surface, displacements: Floats, matched: Ints, iterations: int) -> Floats:
    """Average each unmatched vertex over its neighbors, weighted by 1 / (1 + edge length)."""
    edges = directed_edges(_triangle_pairs(target.faces))
    starts = np.searchsorted(edges[:, 0], np.arange(len(target.verts) + 1))
    weights = 1.0 / (1.0 + np.linalg.norm(target.verts[edges[:, 0]] - target.verts[edges[:, 1]], axis=1))
    unmatched = np.setdiff1d(np.arange(len(target.verts)), matched)
    # Each vertex reads neighbors that this pass already changed, as in a Gauss-Seidel step.
    for _ in range(iterations):
        for vertex in unmatched:
            first, last = starts[vertex], starts[vertex + 1]
            if first < last:
                share = weights[first:last] / weights[first:last].sum()
                displacements[vertex] = share @ displacements[edges[first:last, 1]]
    return displacements


def _write_key(obj: Object, key_name: str, displacements: Floats) -> None:
    """Write world space displacements into key key_name, made when missing."""
    mesh = mesh_of(obj)
    if mesh.shape_keys is None:
        obj.shape_key_add(name="Basis", from_mix=False)
    assert mesh.shape_keys is not None
    blocks = mesh.shape_keys.key_blocks
    key = blocks[key_name] if key_name in blocks else obj.shape_key_add(name=key_name, from_mix=False)
    local = displacements @ np.linalg.inv(_world(obj)[0]).T
    set_key_coords(key, vertex_coords(mesh) + local)


def _correspond(
    op: Operator, source: Object, target: Object, key_name: str, settings: RobustSettings
) -> tuple[_Surface, Ints, Floats] | None:
    """Stage 1: target surface, matched target vertices and their displacements. None on failure."""
    op.report({"INFO"}, "=== STAGE 1: GEOMETRIC CORRESPONDENCE ===")
    op.report({"INFO"}, f"Extracting shape key '{key_name}' from {source.name}...")
    displacements = _source_displacements(source, key_name)
    if displacements is None:
        op.report({"ERROR"}, f"Failed to extract shape key '{key_name}'")
        return None
    op.report({"INFO"}, "Loading mesh geometry...")
    surface = _surface(target)
    op.report({"INFO"}, "Computing geometric correspondence...")
    matched, known, distances = _match(_surface(source), displacements, surface, settings)
    share = 100.0 * len(matched) / len(surface.verts)
    op.report({"INFO"}, f"Matched {len(matched)}/{len(surface.verts)} vertices ({share:.1f}%)")
    if not len(matched):
        op.report({"ERROR"}, "No valid matches found! Try relaxing distance/normal thresholds")
        return None
    if share < 20.0:
        op.report({"WARNING"}, f"Only {share:.1f}% matched - results may be poor")
    if settings.show_debug:
        op.report({"INFO"}, "Creating match quality debug visualization...")
        show_match_quality(target, matched, distances)
    return surface, matched, known


def transfer_robust(
    op: Operator, source: Object, target: Object, key_name: str, settings: RobustSettings
) -> bool:
    """Transfer key key_name from source to target. False after an error report."""
    found = _correspond(op, source, target, key_name, settings)
    if found is None:
        return False
    surface, matched, known = found
    laplacian = settings.laplacian
    if settings.handle_islands and _has_poor_island(op, surface, matched):
        laplacian = "POINT_CLOUD"
    op.report({"INFO"}, "\n=== STAGE 2: HARMONIC INPAINTING ===")
    if laplacian != settings.laplacian:
        op.report({"INFO"}, "Using Point Cloud Laplacian for disconnected islands...")
    else:
        op.report({"INFO"}, "Running harmonic inpainting...")
    displacements = _inpaint(op, surface, matched, known, laplacian)
    if displacements is None:
        return False
    if settings.smooth_iterations > 0:
        op.report({"INFO"}, f"Applying {settings.smooth_iterations} post-smoothing iterations...")
        displacements = _post_smooth(surface, displacements, matched, settings.smooth_iterations)
    op.report({"INFO"}, f"Applying shape key to {target.name}...")
    _write_key(target, key_name, displacements)
    op.report({"INFO"}, "Robust transfer complete!")
    return True


def _evaluated_verts(obj: Object) -> Floats:
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    rotation, offset = _world(obj)
    verts = vertex_coords(evaluated.to_mesh()) @ rotation.T + offset
    evaluated.to_mesh_clear()
    return verts


def auto_tune_distance(source: Object, target: Object) -> float | None:
    """2 x median distance from target vertices to their nearest source vertex. None without scipy."""
    try:
        spatial = importlib.import_module("scipy.spatial")
    except IMPORT_FAILURES:
        return None
    # Auto-tune measures the meshes with modifiers, while the transfer reads the base meshes.
    distances, _ = spatial.cKDTree(_evaluated_verts(source)).query(_evaluated_verts(target))
    return float(np.median(distances)) * 2.0
