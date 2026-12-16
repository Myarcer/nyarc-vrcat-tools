# Skirt scan: reads the skirt shape, finds the pleat folds and places the joints of each chain on the cloth.
# Character front is -Y and up is +Z in world space, as in a Blender import of a VRChat avatar.
# Azimuth 0 is the character front. Positive angles turn to the character's left (+X).

import math
from dataclasses import dataclass
from typing import Literal, cast

import numpy as np
from bpy.types import Mesh, Object
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from ..common import armature_data, foreach_get

# Azimuth step of the ray scan around the skirt, in degrees.
SCAN_STEP = 0.25
# Number of heights that each chain samples from waist to hem.
CHAIN_SAMPLES = 60
# A part goes around the body when it covers this many of the 36 sectors of 10 degrees.
_WRAP_SECTORS = 30
_HIP_NAMES = ("hips", "hip", "pelvis", "j_bip_c_hips")

Layout = Literal["pleats", "even"]
# One sample of the outer cloth: height and distance from the skirt axis.
Sample = tuple[float, float]


class SkirtError(Exception):
    """A fault that the user can fix. The message tells what to change."""


@dataclass(frozen=True)
class Settings:
    segments: int = 3
    # Fraction of the skirt height from the waist where the scan looks for pleats.
    scan_height: float = 0.5
    # A pleat fold must be this deep, as a fraction of the mean skirt radius at the scan height.
    sensitivity: float = 0.02
    # Folds closer than this angle in degrees count as one fold.
    min_flap_deg: float = 6.0
    # A flap wider than this angle in degrees gets more chains, spread evenly inside it.
    max_gap_deg: float = 35.0
    # Chain count for a skirt without pleats, or when auto detection is off.
    even_chains: int = 12
    auto_detect: bool = True
    only_selected: bool = False
    # Fraction of the skirt height over which the waistband blends from body bones to skirt bones.
    waist_blend: float = 0.3
    max_influences: int = 4


@dataclass(frozen=True)
class Frame:
    """Skirt shape in world space: scanned vertices, mesh parts, BVH of scanned faces, axis and heights."""

    keep: frozenset[int]
    parts: list[list[int]]
    verts: list[Vector]
    bvh: BVHTree
    center: Vector
    z_top: float
    z_bottom: float
    reach: float

    @property
    def height(self) -> float:
        return self.z_top - self.z_bottom


@dataclass(frozen=True)
class ChainLayout:
    """Azimuth of each chain. Layout "even" has no folds."""

    azimuths: list[float]
    layout: Layout
    folds: int


def skirt_armature(skirt: Object) -> Object:
    # Stubs leave out None.
    armature = cast("Object | None", skirt.find_armature())
    parent = skirt.parent
    if armature is None and parent is not None and parent.type == "ARMATURE":
        armature = parent
    if armature is None:
        raise SkirtError(f"'{skirt.name}' has no armature. Give it an Armature modifier first.")
    return armature


def guess_parent_bone(armature: Object) -> str:
    """Return the hip bone of a humanoid armature, or an empty string."""
    names = [bone.name for bone in armature_data(armature).bones]
    exact = [name for name in names if name.lower() in _HIP_NAMES]
    loose = [name for name in names if "hip" in name.lower() or "pelvis" in name.lower()]
    return next(iter(exact + loose), "")


def skirt_mesh(skirt: Object) -> Mesh:
    mesh = skirt.data
    assert isinstance(mesh, Mesh)
    return mesh


def _islands(mesh: Mesh) -> list[list[int]]:
    """Return the vertex indices of each connected part of the mesh, in order of the lowest index."""
    links: list[list[int]] = [[] for _ in mesh.vertices]
    for edge in mesh.edges:
        a, b = edge.vertices
        links[a].append(b)
        links[b].append(a)
    seen = [False] * len(links)
    parts: list[list[int]] = []
    for start, done in enumerate(seen):
        if done:
            continue
        seen[start] = True
        part = [start]
        pos = 0
        while pos < len(part):
            for other in links[part[pos]]:
                if not seen[other]:
                    seen[other] = True
                    part.append(other)
            pos += 1
        parts.append(part)
    return parts


def _skirt_parts(parts: list[list[int]], verts: list[Vector]) -> frozenset[int]:
    """Return the vertices of all parts that go around the body: skirt cloth, frills, linings.

    Buttons, bows and ribbons do not go around the body. They are left out of the scan, so they
    do not look like pleat folds, and a ribbon below the hem does not move the hem height.
    """
    xs, ys = [p.x for p in verts], [p.y for p in verts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    keep: set[int] = set()
    for part in parts:
        sectors = {int(math.degrees(math.atan2(verts[i].x - cx, cy - verts[i].y)) % 360 // 10) for i in part}
        if len(sectors) >= _WRAP_SECTORS:
            keep.update(part)
    return frozenset(keep or max(parts, key=len))


def _selected(mesh: Mesh) -> frozenset[int]:
    keep = frozenset(vert.index for vert in mesh.vertices if vert.select)
    if not keep:
        raise SkirtError("No faces selected. Select the skirt faces in Edit Mode, or turn off Only Selected.")
    return keep


def _world_verts(skirt: Object, mesh: Mesh, shape: str | None) -> list[Vector]:
    """Vertex positions in world space, of the shape key shape or of the base shape."""
    points = mesh.vertices
    if shape:
        block = mesh.shape_keys.key_blocks.get(shape) if mesh.shape_keys else None
        if block is None:
            raise SkirtError(f"'{skirt.name}' has no shape key '{shape}'.")
        points = block.data
    co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    foreach_get(points, "co", co)
    matrix: Matrix = skirt.matrix_world
    return [matrix @ Vector((float(x), float(y), float(z))) for x, y, z in co.reshape(-1, 3)]


def skirt_frame(skirt: Object, shape: str | None, *, only_selected: bool) -> Frame:
    """Read the skirt shape in world space.

    shape: name of the shape key that the avatar shows. Without it, the base shape is used.
    Bones on the wrong shape sit inside or outside the skirt.
    only_selected: scan only the vertices selected in Edit Mode, for a dress or a mesh with many parts.
    """
    mesh = skirt_mesh(skirt)
    if len(mesh.polygons) == 0:
        raise SkirtError(f"'{skirt.name}' has no faces.")
    verts = _world_verts(skirt, mesh, shape)
    parts = _islands(mesh)
    keep = _selected(mesh) if only_selected else _skirt_parts(parts, verts)
    polys = [list(poly.vertices) for poly in mesh.polygons if all(i in keep for i in poly.vertices)]
    if not polys:
        raise SkirtError("The selection has no whole faces. Select faces, not single vertices.")
    main = [verts[i] for i in keep]
    z_max = max(p.z for p in main)
    z_bottom = min(p.z for p in main)
    height = z_max - z_bottom
    if height <= 0:
        raise SkirtError(f"'{skirt.name}' is flat. The skirt must hang along the Z axis.")
    z_top = z_max - height * 0.006
    top_ring = [p for p in main if p.z > z_top - height * 0.03]
    center = sum(top_ring, Vector()) / len(top_ring)
    reach = 2.0 * max((p.xy - center.xy).length for p in main) + height
    bvh: BVHTree = BVHTree.FromPolygons(  # pyright: ignore[reportUnknownMemberType, reportAssignmentType] -- stub returns None, arguments untyped
        verts, polys
    )
    return Frame(keep, parts, verts, bvh, center, z_top, z_bottom, reach)


def outward(azimuth: float) -> Vector:
    a = math.radians(azimuth)
    return Vector((math.sin(a), -math.cos(a), 0.0))


def azimuth_of(point: Vector, center: Vector) -> float:
    d = point.xy - center.xy
    return math.degrees(math.atan2(d.x, -d.y)) % 360.0


def _ray_radius(frame: Frame, azimuth: float, z: float) -> float | None:
    """Distance from the skirt axis to the outermost cloth at this azimuth and height, or None."""
    out = outward(azimuth)
    origin = Vector((frame.center.x, frame.center.y, z)) + out * frame.reach
    hit = cast("Vector | None", frame.bvh.ray_cast(origin, -out, frame.reach)[0])  # pyright: ignore[reportUnknownMemberType] -- stub leaves the result untyped
    return None if hit is None else (hit.xy - frame.center.xy).length


def _profile(frame: Frame, scan_height: float) -> tuple[list[float], float]:
    """Return the outer cloth radius every SCAN_STEP degrees at one height, and the mean radius."""
    z = frame.z_top - frame.height * scan_height
    count = round(360.0 / SCAN_STEP)
    radii = [_ray_radius(frame, i * SCAN_STEP, z) for i in range(count)]
    valid = [r for r in radii if r is not None]
    if len(valid) < 0.5 * count:
        raise SkirtError("The scan misses the skirt at half height. Is the skirt open at the side?")
    mean = sum(valid) / len(valid)
    # A slit or a gap in the cloth is no fold, so it gets the mean radius.
    return [mean if r is None else r for r in radii], mean


def _fold_hits(radii: list[float], depth: float, min_flap_deg: float) -> list[bool]:
    """True where the radius is a local low that lies more than depth below the highest radius nearby."""
    count = len(radii)
    half = max(1, int(min_flap_deg / 2 / SCAN_STEP))
    full = max(1, int(min_flap_deg / SCAN_STEP))
    eps = depth * 0.05

    def window(i: int, width: int) -> list[float]:
        return [radii[(i + k) % count] for k in range(-width, width + 1)]

    return [
        radii[i] <= min(window(i, half)) + eps and max(window(i, full)) - radii[i] > depth
        for i in range(count)
    ]


def _run_middles(hits: list[bool]) -> list[float]:
    """Return the azimuth of the middle of each run of hits, sorted.

    A flat fold floor gives a run of hits. The fold is the middle of the run.
    """
    count = len(hits)
    start = hits.index(False)
    middles: list[float] = []
    run: list[int] = []
    for k in range(1, count + 1):
        i = (start + k) % count
        if hits[i]:
            run.append(i)
        elif run:
            middles.append(((run[0] + (len(run) - 1) / 2) * SCAN_STEP) % 360.0)
            run = []
    return sorted(middles)


def _merge_close(valleys: list[float], min_deg: float) -> list[float]:
    """Merge neighbour folds closer than min_deg into one fold at their middle, until no pair is so close."""
    out = list(valleys)
    merged = True
    while merged and len(out) > 1:
        merged = False
        for k in range(len(out)):
            a0, a1 = out[k], out[(k + 1) % len(out)]
            gap = (a1 - a0) % 360.0
            if gap < min_deg:
                out[k] = (a0 + gap / 2) % 360.0
                del out[(k + 1) % len(out)]
                out.sort()
                merged = True
                break
    return out


def find_fold_valleys(frame: Frame, settings: Settings) -> list[float]:
    """Return the azimuths of the inner pleat folds, or an empty list for a skirt without pleats.

    An inner fold is a sharp dip of the outer cloth radius. Dips are used, not the outer ridges,
    because the top of a box pleat is flat and has no single highest point.
    """
    radii, mean = _profile(frame, settings.scan_height)
    hits = _fold_hits(radii, settings.sensitivity * mean, settings.min_flap_deg)
    if all(hits) or not any(hits):
        return []
    return _merge_close(_run_middles(hits), settings.min_flap_deg)


def chain_azimuths(frame: Frame, settings: Settings) -> ChainLayout:
    """One chain in the middle of each flap between two inner folds.

    A flat front or back panel between two pleats is one flap too. A flap wider than max_gap_deg gets
    more chains, because one chain cannot swing a wide panel without a stiff look.
    Fewer than 4 folds means a skirt without pleats, so the chains are spread evenly.
    """
    valleys = find_fold_valleys(frame, settings) if settings.auto_detect else []
    if len(valleys) < 4:
        count = max(4, settings.even_chains)
        return ChainLayout([i * 360.0 / count for i in range(count)], "even", 0)
    out: list[float] = []
    for k, a in enumerate(valleys):
        width = (valleys[(k + 1) % len(valleys)] - a) % 360.0
        n = max(1, math.ceil(width / settings.max_gap_deg - 1e-6))
        out += [(a + width * (j + 0.5) / n) % 360.0 for j in range(n)]
    return ChainLayout(sorted(out), "pleats", len(valleys))


def chain_names(azimuths: list[float]) -> list[tuple[str, str | None]]:
    """Name chains Front, Back, then Flap1, Flap2 ... from the front on each side (.L / .R)."""
    indices = range(len(azimuths))
    front = min(indices, key=lambda k: min(azimuths[k], 360 - azimuths[k]))
    back = min(indices, key=lambda k: abs(azimuths[k] - 180))
    names: dict[int, tuple[str, str | None]] = {front: ("Skirt_Front", None), back: ("Skirt_Back", None)}
    left = sorted((k for k in indices if k not in names and azimuths[k] < 180), key=lambda k: azimuths[k])
    right = sorted((k for k in indices if k not in names and azimuths[k] >= 180), key=lambda k: -azimuths[k])
    for side, ks in (("L", left), ("R", right)):
        for j, k in enumerate(ks):
            names[k] = (f"Skirt_Flap{j + 1}", side)
    return [names[k] for k in indices]


def _flare_below_widest(samples: list[Sample], span: float) -> list[Sample]:
    """Replace the radius below the widest point with the flare slope of the span above it.

    The hem edge often turns in, so rays there hit the inner side of the fold.
    Without this, the last bone of a chain points in to the leg.
    samples: (z, radius) pairs from waist down to hem.
    """
    widest = max(range(len(samples)), key=lambda i: samples[i][1])
    z_w, r_w = samples[widest]
    above = [(z, r) for z, r in samples[: widest + 1] if z - z_w <= span]
    slope = 0.0
    if len(above) >= 2 and above[0][0] > z_w:
        slope = max(0.0, (above[0][1] - r_w) / (above[0][0] - z_w))
    out: list[Sample] = []
    r_run = 0.0
    for i, (z, r) in enumerate(samples):
        # Below the widest point the flare slope wins. Above it, a pleat dip must not bend a bone in.
        r_new = r_w + slope * (z_w - z) if i > widest else max(r, r_run)
        r_run = r_new
        out.append((z, r_new))
    return out


def chain_points(frame: Frame, azimuth: float, segments: int) -> list[Vector]:
    """Return the joints of one chain from waist to hem, on the outer cloth at the middle of the flap.

    The joints sit on the cloth. The PhysBone radius gives the clearance to the legs, not a bone offset.
    """
    samples: list[Sample] = []
    for i in range(CHAIN_SAMPLES + 1):
        z = frame.z_top - frame.height * i / CHAIN_SAMPLES
        r = _ray_radius(frame, azimuth, z)
        if r is not None:
            samples.append((z, r))
    if len(samples) < 3:
        raise SkirtError(f"Rays at {azimuth:.0f} degrees hit the skirt fewer than 3 times.")
    samples = _flare_below_widest(samples, frame.height * 0.06)
    z0, z_hem = samples[0][0], samples[-1][0]
    out = outward(azimuth)
    points: list[Vector] = []
    for k in range(segments + 1):
        z = z0 + (z_hem - z0) * k / segments
        zs, r = min(samples, key=lambda zr: abs(zr[0] - z))
        points.append(Vector((frame.center.x, frame.center.y, zs)) + out * r)
    return points
