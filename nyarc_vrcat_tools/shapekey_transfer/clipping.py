# Clipping Guard. A coarse target cuts through a fine source where the source bends between the target's
# vertices. The guard moves such parts of the new shape key out again. Parts that are inside the source at
# rest are tucked in on purpose, so they stay as the transfer made them.

from dataclasses import dataclass
from typing import Any

import numpy as np
from bpy.types import Object, Operator
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .geometry import Bools, Floats, Ints, key_coords, mesh_of, set_key_coords
from .surface import Surface, barycentric, key_displacements, unit, world_matrix, world_surface

_PASSES = 12


@dataclass(frozen=True)
class _Points:
    """Points on a mesh: 3 vertex indices and 3 weights each."""

    verts: Ints
    weights: Floats

    def on(self, values: Floats) -> Floats:
        return (values[self.verts] * self.weights[:, :, None]).sum(1)

    def pick(self, rows: Bools) -> "_Points":
        return _Points(self.verts[rows], self.weights[rows])


@dataclass(frozen=True)
class _Pushes:
    """Points of the target that must move, and how far each one moves."""

    points: _Points
    moves: Floats

    def total(self) -> float:
        return float(np.linalg.norm(self.moves, axis=1).sum())


@dataclass(frozen=True)
class _Solid:
    """A surface with its search tree."""

    surface: Surface
    tree: Any


@dataclass(frozen=True)
class _Watch:
    """Points outside the source at rest, and the height over the source that each one must keep."""

    # Points on the target, tested against the source.
    target: _Points
    target_keep: Floats
    # Points on the source under the target. They find a ridge that passes between the target's points.
    source: _Points
    source_keep: Floats
    # A point reacts only to surface that is within its reach at rest. Without the limit, lips and teeth push
    # a wet layer off the tongue when the tongue moves past them.
    target_reach: Floats
    source_reach: Floats
    source_rest: Floats
    target_rest: Floats


def _sample(surface: Surface) -> _Points:
    """Each vertex, edge middle and triangle center."""
    faces = surface.faces
    edges = np.unique(np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0)
    corners = np.unique(faces)
    verts = np.concatenate([np.stack([corners] * 3, axis=1), edges[:, [0, 1, 1]], faces])
    counts = (len(corners), len(edges), len(faces))
    weights = np.repeat([[1.0, 0.0, 0.0], [0.5, 0.5, 0.0], [1 / 3] * 3], counts, axis=0)
    return _Points(verts, weights)


def _solid(surface: Surface) -> _Solid:
    # Stubs type FromPolygons as returning None, so the tree is Any here.
    tree: Any = BVHTree.FromPolygons(  # pyright: ignore[reportUnknownMemberType] -- stub leaves arguments untyped
        surface.verts.tolist(), surface.faces.tolist(), all_triangles=True
    )
    return _Solid(surface, tree)


def _moved(rest: Surface, verts: Floats) -> Surface:
    """The surface with its vertices at verts. Its normals keep the side that they have at rest."""

    def summed(points: Floats) -> Floats:
        a, b, c = (points[rest.faces[:, i]] for i in range(3))
        crosses = np.cross(b - a, c - a)
        normals = np.zeros_like(points)
        for i in range(3):
            np.add.at(normals, rest.faces[:, i], crosses)
        return unit(normals)

    # A mirrored object has its loop triangles inside out, while its corner normals still point out.
    inverted = float((summed(rest.verts) * rest.normals).sum()) < 0
    return Surface(verts, rest.faces, summed(verts) * (-1.0 if inverted else 1.0))


def _heights(points: Floats, solid: _Solid) -> tuple[Floats, Floats, _Points]:
    """Height of each point over the nearest surface, below 0 inside, with the normal and the place there."""
    surface = solid.surface
    found = [solid.tree.find_nearest(Vector(co)) for co in points.tolist()]
    nearest = np.array([hit[0] for hit in found], dtype=np.float64).reshape(-1, 3)
    corners = surface.faces[np.array([hit[2] for hit in found], dtype=np.int64)]
    places = _Points(corners, barycentric(nearest, surface.verts[corners]))
    normals = unit(places.on(surface.normals))
    offset = points - nearest
    height = (offset * normals).sum(1)
    # A point past an open border is beside the surface, neither over nor under it.
    beside = np.abs(height) < 0.5 * np.linalg.norm(offset, axis=1)
    return np.where(beside, np.inf, height), normals, places


def _cast(
    points: Floats, normals: Floats, solid: _Solid, reach: Floats, source: _Solid
) -> tuple[Floats, _Points]:
    """Height of the target over each source point, NaN for no hit, and the place hit on the target.

    A hit over the point wins, because the target then covers it there.
    """
    heights = np.full(len(points), np.nan)
    faces, places = np.zeros(len(points), dtype=np.int64), np.zeros((len(points), 3))
    for i, (co, normal) in enumerate(zip(points.tolist(), normals.tolist(), strict=True)):
        limit = float(reach[i])
        for side in (1.0, -1.0):
            place, _normal, face, distance = solid.tree.ray_cast(Vector(co), Vector(normal) * side, limit)
            # A line into an arm can leave it again and meet the far side of a sleeve. That side does not
            # cover this point. The line starts below the surface, so it does not meet the face of the point.
            start = Vector(co) - Vector(normal) * 1e-4 * limit
            inward = -Vector(normal)
            if side < 0 and place is not None and source.tree.ray_cast(start, inward, distance)[0]:
                continue
            if place is not None:
                heights[i], faces[i], places[i] = side * distance, face, place
                break
    corners = solid.surface.faces[faces]
    return heights, _Points(corners, barycentric(places, solid.surface.verts[corners]))


def _watch(source: Surface, target: Surface, gap: float) -> _Watch | None:
    """What the guard tests, or None when no part of the target lies over the source."""
    samples = _sample(target)
    solid = _solid(source)
    heights, _, _ = _heights(samples.on(target.verts), solid)
    over = np.isfinite(heights) & (heights > 0)
    if not over.any():
        return None
    a, b, c = (target.verts[target.faces[:, i]] for i in range(3))
    edge = float(np.median(np.linalg.norm(np.concatenate([b - a, c - b, a - c]), axis=1)))
    reach = 2.0 * float(np.percentile(heights[over], 95)) + edge
    below = _sample(source)
    points = below.on(source.verts)
    low, high = target.verts.min(0) - reach, target.verts.max(0) + reach
    below = below.pick(((points >= low) & (points <= high)).all(1))
    covered, _ = _cast(
        below.on(source.verts),
        unit(below.on(source.normals)),
        _solid(target),
        np.full(len(below.verts), reach),
        solid,
    )
    under = np.nan_to_num(covered) > 0
    return _Watch(
        target=samples.pick(over),
        target_keep=np.minimum(heights[over], gap),
        source=below.pick(under),
        source_keep=np.minimum(covered[under], gap),
        target_reach=2.0 * heights[over] + edge,
        source_reach=2.0 * covered[under] + edge,
        source_rest=source.verts,
        target_rest=target.verts,
    )


def _find(watch: _Watch, source: _Solid, target: Surface, slack: float) -> _Pushes:
    """Points of the moved target that are too low over the moved source."""

    def near(on_target: _Points, on_source: _Points, reach: Floats) -> Bools:
        apart = on_target.on(watch.target_rest) - on_source.on(watch.source_rest)
        return np.linalg.norm(apart, axis=1) < reach

    heights, normals, places = _heights(watch.target.on(target.verts), source)
    low = (heights < watch.target_keep - slack) & near(watch.target, places, watch.target_reach)
    first = watch.target.pick(low)
    first_moves = normals[low] * (watch.target_keep - heights)[low, None]
    surface = source.surface
    normals = unit(watch.source.on(surface.normals))
    heights, places = _cast(
        watch.source.on(surface.verts), normals, _solid(target), watch.source_reach, source
    )
    low = (np.nan_to_num(heights, nan=np.inf) < watch.source_keep - slack) & near(
        places, watch.source, watch.source_reach
    )
    second = places.pick(low)
    second_moves = normals[low] * (watch.source_keep - heights)[low, None]
    points = _Points(
        np.concatenate([first.verts, second.verts]), np.concatenate([first.weights, second.weights])
    )
    return _Pushes(points, np.concatenate([first_moves, second_moves]))


def _vertex_moves(pushes: _Pushes, welded: Ints) -> Floats:
    """Movement of each vertex that brings each pushed point out. The longest one wins."""
    weights = pushes.points.weights
    # With this scale, the point itself moves by the full push when its 3 vertices move.
    scaled = weights / (weights * weights).sum(1, keepdims=True)
    moves = (pushes.moves[:, None, :] * scaled[:, :, None]).reshape(-1, 3)
    # Vertices at one place share one move, else a split seam opens.
    verts = welded[pushes.points.verts.ravel()]
    order = np.argsort(np.linalg.norm(moves, axis=1), kind="stable")
    result = np.zeros((len(welded), 3))
    result[verts[order]] = moves[order]
    return result[welded]


def _solve(watch: _Watch, source: _Solid, target: Surface, gap: float) -> tuple[Floats, int]:
    """Movement of each target vertex, and how many points are still too close after it."""
    _, first, inverse = np.unique(
        np.round(watch.target_rest, 7), axis=0, return_index=True, return_inverse=True
    )
    welded = first[inverse.ravel()]
    slack = max(0.1 * gap, 1e-6)
    pushed = np.zeros_like(target.verts)
    best, best_total, left, limit = pushed, np.inf, 0, 0.0
    for _ in range(_PASSES):
        pushes = _find(watch, source, Surface(target.verts + pushed, target.faces, target.normals), slack)
        # Between two surfaces the pushes can go back and forth and grow, so the best pass wins, not the last.
        if pushes.total() < best_total:
            best, best_total, left = pushed, pushes.total(), len(pushes.moves)
        if not len(pushes.moves):
            break
        # A part that flies far away clips no more, so without a limit that pass would win.
        limit = limit or 1.5 * float(np.linalg.norm(pushes.moves, axis=1).max())
        pushed = pushed + _vertex_moves(pushes, welded)
        lengths = np.linalg.norm(pushed, axis=1, keepdims=True)
        pushed = pushed * np.minimum(1.0, limit / np.maximum(lengths, limit))
    return best, left


def guard_key(
    op: Operator, source_and_key: tuple[Object, str], target_and_key: tuple[Object, str], gap: float | None
) -> None:
    """Move clipping parts of the target's key out of the source in its key. Do nothing without a gap."""
    if gap is None:
        return
    (source, source_key), (target, target_key) = source_and_key, target_and_key
    source_rest, target_rest = world_surface(source), world_surface(target)
    source_moves, moves = key_displacements(source, source_key), key_displacements(target, target_key)
    if source_moves is None or moves is None or not (len(source_rest.faces) and len(target_rest.faces)):
        return
    # The heights at rest and in the key need the same kind of normals, else a still part moves.
    watch = _watch(_moved(source_rest, source_rest.verts), target_rest, gap)
    if watch is None:
        op.report({"WARNING"}, f"Clipping Guard: no part of '{target.name}' lies over '{source.name}'")
        return
    posed_source = _solid(_moved(source_rest, source_rest.verts + source_moves))
    posed_target = Surface(target_rest.verts + moves, target_rest.faces, target_rest.normals)
    pushed, left = _solve(watch, posed_source, posed_target, gap)
    longest = float(np.linalg.norm(pushed, axis=1).max()) * 1000
    if longest:
        keys = mesh_of(target).shape_keys
        assert keys is not None
        key = keys.key_blocks[target_key]
        set_key_coords(key, key_coords(key) + pushed @ np.linalg.inv(world_matrix(target)[0]).T)
    if longest or left:
        moved = f"moved out by up to {longest:.2f} mm" if longest else "not moved"
        noun = "1 point is" if left == 1 else f"{left} points are"
        still = f", {noun} still closer than the gap or clipping" if left else ""
        op.report(
            {"WARNING" if left else "INFO"},
            f"Clipping Guard: '{target_key}' on '{target.name}' {moved}{still}",
        )
