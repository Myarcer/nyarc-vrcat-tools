# Smoothing masks and partial islands after a Surface Deform transfer. Match colors of Robust Transfer.
# Each step reads all vertices before it writes, so whole numpy arrays give the numbers of a vertex loop.

from typing import Literal

import bpy
import numpy as np
from bpy.types import ByteColorAttribute, Object, ShapeKey, SpaceView3D

from .geometry import (
    Bools,
    Floats,
    Ints,
    components,
    directed_edges,
    edge_pairs,
    group_weights,
    key_coords,
    mesh_of,
    neighbor_sum,
    read_array,
    set_key_coords,
    write_array,
)

# A vertex moves when its key moves it more than this, in local units.
_MOVED = 0.001
QUALITY_COLORS = "RobustTransfer_MatchQuality"


def mask_name(key_name: str) -> str:
    return f"Smooth_{key_name}"


def _key_and_basis(obj: Object, key_name: str) -> tuple[ShapeKey, ShapeKey] | None:
    # The masks measure against the key named "Basis", not against the reference key.
    keys = mesh_of(obj).shape_keys
    if keys is None or key_name not in keys.key_blocks or "Basis" not in keys.key_blocks:
        return None
    return keys.key_blocks[key_name], keys.key_blocks["Basis"]


def _moved(key: ShapeKey, basis: ShapeKey) -> tuple[Floats, Floats, Bools]:
    """Basis coordinates, displacement of key against them, and which vertices move."""
    base = read_array(basis.data, "co", 3, np.float32)
    delta = read_array(key.data, "co", 3, np.float32) - base
    # mathutils sums float32 squares as double from z to x. Same math here, so the same vertices pass.
    squares = (delta * delta).astype(np.float64)
    moved = np.sqrt(squares[:, 2] + squares[:, 1] + squares[:, 0]) > _MOVED
    return base.astype(np.float64), delta.astype(np.float64), moved


def generate_mask(obj: Object, key_name: str, width: int, blur: int, islands: float | None) -> str | None:
    """Make vertex group Smooth_<key>: 1 on unmoved vertices next to moved ones, falling off over width rings.

    blur is the number of blur passes, 0 for none. islands is the size share below which an unmoved island
    stays out of the mask, None to keep all. Return the group name, or None when the key or Basis is missing.
    """
    pair = _key_and_basis(obj, key_name)
    if pair is None:
        return None
    name = mask_name(key_name)
    if name in obj.vertex_groups:
        obj.vertex_groups.remove(obj.vertex_groups[name])
    group = obj.vertex_groups.new(name=name)
    edges = directed_edges(edge_pairs(mesh_of(obj)))
    moved = _moved(*pair)[2]
    count = len(moved)
    free = ~moved
    boundary = free & (neighbor_sum(edges, moved.astype(np.float64)) > 0)
    if not boundary.any():
        return name
    if islands is not None:
        # Small unmoved islands are buttons and pockets, so the mask leaves them out.
        labels = components(count, edges[free[edges[:, 0]] & free[edges[:, 1]]])
        sizes = np.bincount(labels[free], minlength=count)
        free &= ~(sizes[labels] < free.sum() * islands)
    # A vertex group stores float32, so each blur pass reads rounded weights.
    weights = np.zeros(count, np.float32)
    assigned = boundary & free
    weights[assigned] = 1.0
    ring = assigned
    for step in range(1, width + 1):
        ring = (neighbor_sum(edges, ring.astype(np.float64)) > 0) & free & ~assigned
        weights[ring] = (1.0 - step / (width + 1)) ** 2
        assigned |= ring
    degree = np.bincount(edges[:, 0], minlength=count)
    for _ in range(blur):
        weights = ((weights + neighbor_sum(edges, weights.astype(np.float64))) / (1.0 + degree)).astype(
            np.float32
        )
        assigned[:] = True
    for index in np.flatnonzero(assigned).tolist():
        group.add([index], float(weights[index]), "REPLACE")
    return name


def apply_mask(obj: Object, key_name: str, iterations: int) -> bool:
    """Smooth the key where mask Smooth_<key> has weight. False when nothing has weight or data is missing."""
    pair = _key_and_basis(obj, key_name)
    name = mask_name(key_name)
    if pair is None or name not in obj.vertex_groups:
        return False
    weights = group_weights(obj, obj.vertex_groups[name].index)
    smooth = weights > 0.0
    if not smooth.any():
        return False
    base, disp, _ = _moved(*pair)
    edges = directed_edges(edge_pairs(mesh_of(obj)))
    degree = np.bincount(edges[:, 0], minlength=len(weights))
    smooth &= degree > 0
    # The square root makes low weights act stronger.
    blend = np.sqrt(weights[smooth])[:, None]
    for _ in range(iterations):
        mean = np.stack([neighbor_sum(edges, disp[:, axis]) for axis in range(3)], axis=1)[smooth]
        current = disp[smooth]
        target = current * 0.2 + mean / degree[smooth][:, None] * 0.8
        disp[smooth] = current + (target - current) * blend
    coords = key_coords(pair[0])
    coords[smooth] = base[smooth] + disp[smooth]
    set_key_coords(pair[0], coords)
    mesh_of(obj).update()
    return True


def process_islands(
    obj: Object, key_name: str, mode: Literal["EXCLUDE", "AVERAGE"], threshold: float
) -> tuple[int, Ints]:
    """Reset (EXCLUDE) or move as one (AVERAGE) each small island that the key moves only in part.

    Return the island count, -1 when data is missing, and the vertices that AVERAGE moved.
    """
    pair = _key_and_basis(obj, key_name)
    if pair is None:
        return -1, np.zeros(0, np.int64)
    base, disp, moved = _moved(*pair)
    count = len(moved)
    labels = components(count, edge_pairs(mesh_of(obj)))
    sizes = np.bincount(labels, minlength=count)
    moved_count = np.bincount(labels, weights=moved.astype(np.float64), minlength=count)
    partial = (sizes > 0) & (sizes <= count * threshold) & (moved_count > 0)
    partial &= moved_count / np.maximum(sizes, 1) < 0.8
    picked = partial[labels]
    if not picked.any():
        return 0, np.zeros(0, np.int64)
    coords = key_coords(pair[0])
    if mode == "EXCLUDE":
        coords[picked] = base[picked]
        averaged = np.zeros(0, np.int64)
    else:
        sums = [np.bincount(labels, weights=disp[:, axis] * moved, minlength=count) for axis in range(3)]
        mean = np.stack(sums, axis=1) / np.maximum(moved_count, 1)[:, None]
        coords[picked] = base[picked] + mean[labels[picked]]
        averaged = np.flatnonzero(picked).astype(np.int64)
    set_key_coords(pair[0], coords)
    mesh_of(obj).update()
    return int(partial.sum()), averaged


def paint_mask(obj: Object, key_name: str, vertices: Ints) -> None:
    # Mid weight shows averaged islands in orange, so the user sees and can paint them.
    name = mask_name(key_name)
    if len(vertices) and name in obj.vertex_groups:
        obj.vertex_groups[name].add(vertices.tolist(), 0.5, "REPLACE")


def _view3d_spaces() -> list[SpaceView3D]:
    screen = bpy.context.screen
    areas = [area for area in screen.areas if area.type == "VIEW_3D"] if screen else []
    return [space for area in areas for space in area.spaces if isinstance(space, SpaceView3D)]


def show_match_quality(obj: Object, matched: Ints, distances: Floats) -> None:
    """Color each corner by its vertex match: blue perfect, green good, yellow accepted, red inpainted."""
    mesh = mesh_of(obj)
    colors_attr = mesh.color_attributes
    if QUALITY_COLORS not in colors_attr:
        colors_attr.new(name=QUALITY_COLORS, type="BYTE_COLOR", domain="CORNER")
    layer = colors_attr[QUALITY_COLORS]
    assert isinstance(layer, ByteColorAttribute)
    colors = np.tile([1.0, 0.0, 0.0, 1.0], (len(mesh.vertices), 1))
    colors[matched] = [1.0, 1.0, 0.0, 1.0]
    colors[matched[distances < 0.005]] = [0.0, 1.0, 0.0, 1.0]
    colors[matched[distances < 0.001]] = [0.0, 0.5, 1.0, 1.0]
    loops = read_array(mesh.loops, "vertex_index", 1, np.int32)[:, 0]
    write_array(layer.data, "color", colors[loops].astype(np.float32))
    colors_attr.active_color = layer
    for space in _view3d_spaces():
        if space.shading.type == "WIREFRAME":
            space.shading.type = "SOLID"
        space.shading.color_type = "VERTEX"
        space.overlay.show_wireframes = False


def clear_match_quality(obj: Object) -> None:
    colors_attr = mesh_of(obj).color_attributes
    if QUALITY_COLORS not in colors_attr:
        return
    colors_attr.remove(colors_attr[QUALITY_COLORS])
    if len(colors_attr) == 0:
        for space in _view3d_spaces():
            if space.shading.color_type == "VERTEX":
                space.shading.color_type = "MATERIAL"
