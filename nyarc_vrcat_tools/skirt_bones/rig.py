# Skirt rig: writes the chain bones under SkirtRoot and weights the skirt to them.

import re
from dataclasses import dataclass
from typing import cast

from bpy.types import Armature, Context, EditBone, Object, VertexGroup
from mathutils import Vector
from mathutils.kdtree import KDTree

from ..common import armature_data
from ..mirror_flip.mirror import edit_armature
from .scan import (
    ChainLayout,
    Frame,
    Settings,
    SkirtError,
    azimuth_of,
    chain_azimuths,
    chain_names,
    chain_points,
    outward,
    skirt_armature,
    skirt_mesh,
)

ROOT_NAME = "SkirtRoot"
# Each bone that this tool makes carries this custom property, so a rerun removes only its own bones.
MARK = "nyarc_skirt_bones"
# Vertex groups cannot carry a custom property, so stale groups of an earlier run are found by name.
OWN_GROUP = re.compile(r"^Skirt_(Front|Back|Flap\d+)_(\d+|end)(\.[LR])?(\.\d{3})?$")
# A part below the skirt top that is smaller than this fraction of the skirt height moves rigidly.
_SMALL_PART = 0.15

Weights = dict[str, float]


@dataclass(frozen=True)
class Chain:
    """One planned chain: base name, side (L, R or None), azimuth, world joints with the end joint."""

    base: str
    side: str | None
    azimuth: float
    points: list[Vector]

    def bone_name(self, index: int | str) -> str:
        name = f"{self.base}_{index}"
        return f"{name}.{self.side}" if self.side else name


@dataclass(frozen=True)
class RiggedChain:
    """One chain in the armature: azimuth, weighted bone names, end bone, joint heights from waist to hem."""

    azimuth: float
    names: list[str]
    end: str
    heights: list[float]


def own_bones(armature: Object) -> list[str]:
    return [bone.name for bone in armature_data(armature).bones if MARK in bone]


def plan_chains(frame: Frame, settings: Settings) -> tuple[ChainLayout, list[Chain]]:
    """Place the chains. Each chain gets an end joint below the hem, along its last bone."""
    layout = chain_azimuths(frame, settings)
    chains: list[Chain] = []
    for (base, side), azimuth in zip(chain_names(layout.azimuths), layout.azimuths, strict=True):
        points = chain_points(frame, azimuth, settings.segments)
        down = (points[-1] - points[-2]).normalized()
        points.append(points[-1] + down * frame.height * 0.06)
        chains.append(Chain(base, side, azimuth, points))
    return layout, chains


def check_armature(context: Context, armature: Object, parent_bone: str) -> None:
    """Stop before any change when the bones cannot be written."""
    data = armature_data(armature)
    if parent_bone not in data.bones:
        raise SkirtError(f"Armature '{armature.name}' has no bone '{parent_bone}'.")
    if ROOT_NAME in data.bones and MARK not in data.bones[ROOT_NAME]:
        raise SkirtError(f"The armature has a bone '{ROOT_NAME}' that this tool did not make. Rename it.")
    view_layer = context.view_layer
    if view_layer is None or armature.name not in view_layer.objects:
        raise SkirtError(f"Armature '{armature.name}' is not in the view layer. Enable its collection first.")


def _point_z(bone: EditBone, target: Vector) -> None:
    """Set roll so the bone Z axis points to target, which is in armature space.

    The sign of roll depends on the bone direction, so both signs are tried and the closer one stays.
    """
    bone.roll = 0.0
    y = bone.y_axis.normalized()
    t = (target - y * target.dot(y)).normalized()
    angle = bone.z_axis.normalized().angle(t, 0.0)
    scores: list[tuple[float, float]] = []
    for roll in (angle, -angle):
        bone.roll = roll
        scores.append((bone.z_axis.normalized().dot(t), roll))
    # The first roll wins a tie.
    bone.roll = max(scores, key=lambda score: score[0])[1]


def _new_root(data: Armature, parent_bone: str) -> EditBone:
    edit_bones = data.edit_bones
    parent = edit_bones[parent_bone]
    root = edit_bones.new(ROOT_NAME)
    root.head = parent.head.copy()
    root.tail = parent.head + (parent.tail - parent.head) * 0.3
    root.roll = parent.roll
    root.parent = parent
    # SkirtRoot gets no weights, but stays deform, so an FBX export with "Only Deform Bones" keeps it.
    # In Unity it is the one PhysBone root for all chains.
    root.use_deform = True
    root[MARK] = 1
    return root


def _write_chain(armature: Object, root: EditBone, chain: Chain) -> None:
    edit_bones = armature_data(armature).edit_bones
    inverse = armature.matrix_world.inverted()
    out = (inverse.to_3x3() @ outward(chain.azimuth)).normalized()
    prev = root
    last = len(chain.points) - 2
    for i in range(last + 1):
        bone = edit_bones.new(chain.bone_name("end" if i == last else i))
        bone.head = inverse @ chain.points[i]
        bone.tail = inverse @ chain.points[i + 1]
        bone.parent = prev
        bone.use_connect = prev is not root
        # End bones get no weights, but stay deform, so an FBX export with "Only Deform Bones" keeps them.
        bone.use_deform = True
        bone[MARK] = 1
        _point_z(bone, out)
        prev = bone


def build_bones(context: Context, armature: Object, parent_bone: str, chains: list[Chain]) -> None:
    """Add SkirtRoot under parent_bone and the chains. A rerun replaces the bones of an earlier run."""
    old_names = set(own_bones(armature))
    data = armature_data(armature)
    with edit_armature(context, armature):
        edit_bones = data.edit_bones
        for name in old_names:
            if name in edit_bones:
                edit_bones.remove(edit_bones[name])
        root = _new_root(data, parent_bone)
        for chain in chains:
            _write_chain(armature, root, chain)


def rigged_chains(armature: Object, center: Vector) -> list[RiggedChain]:
    """Return each chain under SkirtRoot without its end bone, sorted by azimuth."""
    matrix = armature.matrix_world
    bones = armature_data(armature).bones
    if ROOT_NAME not in bones or MARK not in bones[ROOT_NAME]:
        raise SkirtError("Skirt bones are missing. Add the bones first.")
    root = bones[ROOT_NAME]
    chains: list[RiggedChain] = []
    for first in root.children:
        names: list[str] = []
        link = first
        while True:
            names.append(link.name)
            if not link.children:
                break
            link = link.children[0]
        joints = [bones[name] for name in names]
        heights = [(matrix @ bone.head_local).z for bone in joints[:-1]]
        heights.append((matrix @ joints[-2].tail_local).z)
        azimuth = azimuth_of(matrix @ first.tail_local, center)
        chains.append(RiggedChain(azimuth, names[:-1], names[-1], heights))
    chains.sort(key=lambda chain: chain.azimuth)
    return chains


def _along_chain(chain: RiggedChain, z: float) -> Weights:
    """Weights of one chain's bones at height z. Each bone owns its middle. Neighbours blend in between."""
    names, zs = chain.names, chain.heights
    mids = [(zs[k] + zs[k + 1]) / 2 for k in range(len(names))]
    if z >= mids[0]:
        return {names[0]: 1.0}
    for k in range(len(mids) - 1):
        if mids[k] >= z >= mids[k + 1]:
            x = (mids[k] - z) / (mids[k] - mids[k + 1])
            f = x * x * (3 - 2 * x)
            return {names[k]: 1 - f, names[k + 1]: f}
    return {names[-1]: 1.0}


def _cloth_weights(frame: Frame, chains: list[RiggedChain], count: int) -> list[Weights]:
    """Weight each scanned vertex by its angle between two neighbour chains and its height along them.

    Bone heat gives pleat valleys to the wrong chain, because a valley is closer to the next chain.
    Angle and height do not depend on pleat depth, so each pleat moves with the chains on both of its sides.
    """
    weights: list[Weights] = [{} for _ in range(count)]
    for i in frame.keep:
        point = frame.verts[i]
        azimuth = azimuth_of(point, frame.center)
        for c, chain in enumerate(chains):
            after = chains[(c + 1) % len(chains)]
            span = (after.azimuth - chain.azimuth) % 360.0 or 360.0
            offset = (azimuth - chain.azimuth) % 360.0
            if offset > span:
                continue
            t = offset / span
            for side, share in ((chain, 1 - t), (after, t)):
                for name, value in _along_chain(side, point.z).items():
                    weights[i][name] = weights[i].get(name, 0.0) + value * share
            break
    return weights


def _nearest(tree: KDTree, point: Vector) -> int:
    return cast("int", tree.find(point)[1])  # pyright: ignore[reportUnknownMemberType] -- stub leaves the result untyped


def _nearest_tree(frame: Frame) -> KDTree:
    tree = KDTree(len(frame.keep))
    for i in sorted(frame.keep):
        tree.insert(frame.verts[i], i)
    tree.balance()
    return tree


def _follow_cloth(frame: Frame, weights: list[Weights]) -> list[int]:
    """Give vertices outside the scan the weights of the nearest scanned vertex. Return all weighted vertices.

    Buttons, bows and frills below the skirt top stay attached to the cloth. Parts above the skirt top,
    such as the bodice of a dress, keep their own weights.
    """
    tree = _nearest_tree(frame)
    verts = frame.verts
    targets = sorted(frame.keep)
    for part in frame.parts:
        if any(i in frame.keep or verts[i].z > frame.z_top for i in part):
            continue
        low = Vector([min(verts[i][k] for i in part) for k in range(3)])
        high = Vector([max(verts[i][k] for i in part) for k in range(3)])
        if (high - low).length < frame.height * _SMALL_PART:
            # A small part such as a button or a bow moves as one piece with the nearest cloth point.
            # So it does not bend.
            nearest = _nearest(tree, (low + high) / 2)
            for i in part:
                weights[i] = dict(weights[nearest])
            targets += part
    rigid = set(targets)
    for i, point in enumerate(verts):
        if i not in rigid and point.z <= frame.z_top:
            weights[i] = dict(weights[_nearest(tree, point)])
            targets.append(i)
    return targets


@dataclass(frozen=True)
class Groups:
    """Vertex groups of the skirt: all by name, body bone groups, groups that each weighted vertex leaves."""

    by_name: dict[str, VertexGroup]
    body: frozenset[str]
    touched: list[VertexGroup]


def _groups(skirt: Object, armature: Object, chains: list[RiggedChain], parent_bone: str) -> Groups:
    bone_names = {bone.name for bone in armature_data(armature).bones}
    ours = set(own_bones(armature))
    # Groups of an earlier run whose bone is gone would hold stale weights.
    for group in list(skirt.vertex_groups):
        if group.name not in bone_names and OWN_GROUP.match(group.name):
            skirt.vertex_groups.remove(group)
    by_name = {group.name: group for group in skirt.vertex_groups}
    # Body weights are groups of other bones. Groups of non-bones (masks) stay as they are.
    body = {name for name in by_name if name in bone_names and name not in ours} | {parent_bone}
    chain_bones = [name for chain in chains for name in chain.names]
    for name in [*chain_bones, parent_bone]:
        if name not in by_name:
            by_name[name] = skirt.vertex_groups.new(name=name)
    # A group with the name of a tool bone can hold old weights, for example "SkirtRoot" from the
    # outfit's own skirt rig after the user deleted those bones. Such weights are cleared too.
    touched = [by_name[name] for name in body | set(chain_bones) | (ours & by_name.keys())]
    return Groups(by_name, frozenset(body), touched)


def _blend(body: Weights, cloth: Weights, waist: float, settings: Settings) -> list[tuple[str, float]]:
    """Blend body weights into cloth weights by waist, which goes from 0 at the skirt top to 1 below the band.

    Keep the strongest max_influences bones and normalize them.
    """
    body_sum, cloth_sum = sum(body.values()), sum(cloth.values())
    if cloth_sum > 0:
        final = {name: w / body_sum * (1 - waist) for name, w in body.items()}
        for name, w in cloth.items():
            final[name] = final.get(name, 0.0) + w / cloth_sum * waist
    else:
        final = {name: w / body_sum for name, w in body.items()}
    top = sorted(final.items(), key=lambda item: -item[1])[: settings.max_influences]
    top = [(name, w) for name, w in top if w > 0.01]
    total = sum(w for _name, w in top)
    return [(name, w / total) for name, w in top]


def weight_skirt(skirt: Object, parent_bone: str, settings: Settings, frame: Frame) -> int:
    """Weight the skirt to the chains under SkirtRoot. Return the number of weighted vertices."""
    armature = skirt_armature(skirt)
    chains = rigged_chains(armature, frame.center)
    if len(chains) < 2:
        raise SkirtError("Fewer than 2 skirt chains. Add the bones again.")
    mesh = skirt_mesh(skirt)
    cloth = _cloth_weights(frame, chains, len(mesh.vertices))
    targets = _follow_cloth(frame, cloth)
    groups = _groups(skirt, armature, chains, parent_bone)
    names = {group.index: group.name for group in skirt.vertex_groups}
    for i in targets:
        depth = (frame.z_top - frame.verts[i].z) / frame.height
        x = max(0.0, min(1.0, depth / max(settings.waist_blend, 1e-6)))
        body = {
            names[g.group]: g.weight
            for g in mesh.vertices[i].groups
            if names[g.group] in groups.body and g.weight > 0
        }
        final = _blend(body or {parent_bone: 1.0}, cloth[i], x * x * (3 - 2 * x), settings)
        for group in groups.touched:
            group.remove([i])
        for name, w in final:
            groups.by_name[name].add([i], w, "REPLACE")
    mesh.update()
    return len(targets)
