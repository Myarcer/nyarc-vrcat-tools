# Bone and mesh mirroring for mirror flip.
# BoneMirror finds or makes the mirror bone of each given bone. Mesh functions make mirrored copies.

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeVar

import bpy
import numpy as np
import numpy.typing as npt
from bpy.types import ArmatureModifier, Context, EditBone, Mesh, Object
from mathutils import Matrix, Vector

from ..common import armature_data
from .naming import Axis, add_side_to_name, flip_side_name

if TYPE_CHECKING:
    from bpy.types import bpy_prop_collection

# Centre bones lie within tolerance of mirror plane. Tolerance is part of bone length.
_CENTRE_TOLERANCE = 1e-3
# Bones with unrelated names count as mirror bone when head and tail lie within tolerance
# of mirrored head and tail. Tolerance is part of bone length.
_POSITION_TOLERANCE = 0.1
# Bones get new mirror bones only when mesh has larger weights on them.
# Weight paint often leaves smaller traces on bones that do not move mesh.
_SIGNIFICANT_WEIGHT = 0.1

# What resolve does for a bone without mirror bone: only look, make one bone, or make it with its child bones.
Create = Literal["lookup", "alone", "chain"]


def reflection(axis: Axis, origin: Vector) -> Matrix:
    scale = Matrix.Identity(4)
    scale["XYZ".index(axis)]["XYZ".index(axis)] = -1.0
    return Matrix.Translation(origin) @ scale @ Matrix.Translation(-origin)


class BoneMirror:
    """Finds or makes mirror bones in one armature. Armature must be in Edit mode."""

    def __init__(self, armature: Object, axis: Axis, *, whole_chains: bool) -> None:
        self.edit_bones = armature_data(armature).edit_bones
        self.axis: Axis = axis
        self.index = "XYZ".index(axis)
        # Mirror plane frame has world axes and its origin at armature origin,
        # so avatars away from world origin mirror across their own middle.
        self.frame = Matrix.Translation(-armature.matrix_world.translation) @ armature.matrix_world
        self.reflect = self.frame.inverted() @ reflection(axis, Vector()) @ self.frame
        # Mesh flips use whole chains. New mirror bones bring their child bones along.
        # Parent bones without mirror bone get one too.
        self.create: Create = "chain" if whole_chains else "alone"
        self.parent_create: Create = "alone" if whole_chains else "lookup"
        # Bone name -> name of its mirror bone. Centre bones map to themselves.
        self.mapping: dict[str, str] = {}
        self.created: list[str] = []
        self.updated: list[str] = []

    def mirror(self, names: Iterable[str], *, overwrite: bool = False) -> None:
        # Overwrite moves found mirror bones to their exact mirror place.
        # Parents go first, so each child finds mirror bone of its parent in mapping.
        known = (name for name in dict.fromkeys(names) if name in self.edit_bones)
        for name in sorted(known, key=lambda name: len(self.edit_bones[name].parent_recursive)):
            self.resolve(self.edit_bones[name], self.create, overwrite=overwrite)

    def look_up(self, names: Iterable[str]) -> None:
        for name in (name for name in names if name in self.edit_bones):
            self.resolve(self.edit_bones[name], "lookup")

    def side(self, bone: EditBone) -> tuple[float, float]:
        return (self.frame @ bone.head)[self.index], (self.frame @ bone.tail)[self.index]

    def sources_only(self, names: list[str], active_name: str | None) -> list[str]:
        # Drop one bone of each selected left and right pair, so each pair has one source. Source side is
        # side of active bone. When active bone has no side, source side is positive side.

        def side(name: str) -> float:
            return sum(self.side(self.edit_bones[name]))

        sign = -1.0 if active_name in names and side(active_name) < -1e-7 else 1.0
        selected = set(names)
        return [n for n in names if flip_side_name(n, self.axis) not in selected or side(n) * sign >= 0.0]

    def targets(self, names: list[str]) -> set[str]:
        """Return mirror bones of named bones, without centre bones."""
        return {self.mapping[name] for name in names if self.mapping.get(name, name) != name}

    def resolve(self, bone: EditBone, create: Create, *, overwrite: bool = False) -> str | None:
        """Return name of mirror bone of bone, or None when it has none."""
        if bone.name in self.mapping:
            return self.mapping[bone.name]
        match self.find(bone):
            case None:
                return None if create == "lookup" else self.make(bone, create)
            case "centre":
                self.link(bone.name, bone.name)
            case other:
                self.link(bone.name, other.name)
                if overwrite:
                    self.place(other, bone)
                    self.set_parent(other, bone, "lookup")
                    self.updated.append(other.name)
        return self.mapping[bone.name]

    def find(self, bone: EditBone) -> EditBone | Literal["centre"] | None:
        flipped = flip_side_name(bone.name, self.axis)
        if flipped and flipped in self.edit_bones:
            return self.edit_bones[flipped]
        if self.on_plane(bone):
            return "centre"
        other = None if flipped else self.edit_bones.get(self.mirror_name(bone))
        other = other or self.bone_at_mirror_place(bone)
        # Bones above bones of both sides are centre bones, also when off mirror plane.
        partners = (flip_side_name(child.name, self.axis) for child in bone.children_recursive)
        if other is None and not flipped and any(name and name in self.edit_bones for name in partners):
            return "centre"
        return other

    def make(self, bone: EditBone, create: Literal["alone", "chain"]) -> str:
        child_names: list[str] = [child.name for child in bone.children]
        new_bone = self.edit_bones.new(self.mirror_name(bone))
        self.link(bone.name, new_bone.name)
        self.created.append(new_bone.name)
        self.place(new_bone, bone)
        new_bone.use_deform = bone.use_deform
        new_bone.inherit_scale = bone.inherit_scale
        new_bone.use_inherit_rotation = bone.use_inherit_rotation
        new_bone.use_local_location = bone.use_local_location
        for collection in bone.collections:
            collection.assign(new_bone)
        self.set_parent(new_bone, bone, self.parent_create)
        if create == "chain":
            for child_name in child_names:
                self.resolve(self.edit_bones[child_name], "chain")
        return new_bone.name

    def link(self, name: str, mirror_name: str) -> None:
        self.mapping[name] = mirror_name
        self.mapping.setdefault(mirror_name, name)

    def on_plane(self, bone: EditBone) -> bool:
        limit = max((self.frame.to_3x3() @ (bone.tail - bone.head)).length * _CENTRE_TOLERANCE, 1e-7)
        return all(abs(coordinate) <= limit for coordinate in self.side(bone))

    def mirror_name(self, bone: EditBone) -> str:
        flipped = flip_side_name(bone.name, self.axis)
        if flipped:
            return flipped
        # Mirror bone lies across mirror plane from source bone.
        positive = sum(self.side(bone)) < 0.0
        # Chains without side names keep side marker of their parent, also when they cross mirror plane.
        parent = bone.parent
        if parent and not flip_side_name(parent.name, self.axis):
            target = self.mapping.get(parent.name)
            for parent_side in (True, False):
                if target == add_side_to_name(parent.name, positive_side=parent_side, axis=self.axis):
                    positive = parent_side
        return add_side_to_name(bone.name, positive_side=positive, axis=self.axis)

    def bone_at_mirror_place(self, bone: EditBone) -> EditBone | None:
        # Some rigs name both sides differently: "LaceL_A00_L" and "LaceA00_R".
        head, tail = self.reflect @ bone.head, self.reflect @ bone.tail
        best, best_distance = None, bone.length * _POSITION_TOLERANCE
        for other in self.edit_bones:
            distance = max((other.head - head).length, (other.tail - tail).length)
            if other.name == bone.name or distance > best_distance:
                continue
            # Bones with their own partner by name belong to that partner. Accessory bones
            # copied from finger bones must not take finger bones of opposite side.
            partner = flip_side_name(other.name, self.axis)
            if not (partner and partner != bone.name and partner in self.edit_bones):
                best, best_distance = other, distance
        return best

    def place(self, target: EditBone, source: EditBone) -> None:
        target.head = self.reflect @ source.head
        target.tail = self.reflect @ source.tail
        target.align_roll(self.reflect.to_3x3() @ source.z_axis)

    def set_parent(self, target: EditBone, source: EditBone, create: Create) -> None:
        # Parents made here come alone. Their other child bones belong to other meshes.
        # When parent has no mirror bone and none is made, next bone above with mirror bone
        # or centre bone becomes parent. Source side parent would pull mirror bone across.
        found = (self.resolve(parent, create) for parent in source.parent_recursive)
        parent_name = next((name for name in found if name), None)
        target.parent = parent = self.edit_bones[parent_name] if parent_name else None
        if parent:
            # Connected bones snap their head to parent tail. Keep connection only when mirrored
            # head is there, or new bone moves away from its mirror place.
            gap = (parent.tail - target.head).length
            target.use_connect = source.use_connect and gap <= max(source.length * 1e-4, 1e-7)


@contextmanager
def edit_armature(context: Context, armature: Object) -> Generator[None]:
    """Put armature in Edit mode for one block, then restore mode, active object and hide state."""
    view_layer = context.view_layer
    assert view_layer is not None
    if armature.name not in view_layer.objects:
        raise RuntimeError(
            f"Armature '{armature.name}' is not in view layer. Enable its collection, then flip again."
        )
    active = view_layer.objects.active
    mode = active.mode if active else "OBJECT"
    hidden, hidden_viewport, selected = armature.hide_get(), armature.hide_viewport, armature.select_get()
    if active is not armature and mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    # Blender cannot enter Edit mode on hidden objects, so hidden armatures show during block.
    armature.hide_viewport = False
    armature.hide_set(state=False)
    view_layer.objects.active = armature
    armature.select_set(state=True)
    if armature.mode != "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")
    try:
        yield
    finally:
        restore_mode = mode if active is armature else "OBJECT"
        if armature.mode != restore_mode:
            bpy.ops.object.mode_set(mode=restore_mode)
        armature.select_set(state=selected)
        armature.hide_set(state=hidden)
        armature.hide_viewport = hidden_viewport
        if active is not armature:
            view_layer.objects.active = active
            if active and mode not in {"OBJECT", active.mode}:
                bpy.ops.object.mode_set(mode=mode)


@dataclass(frozen=True)
class MeshJob:
    obj: Object
    mesh: Mesh
    armature: Object | None
    # new_name is None when object lies on mirror plane. Then copy gets Blender number suffix.
    new_name: str | None


def mesh_job(obj: Object, mesh: Mesh, axis: Axis) -> MeshJob:
    armature = _armature_of(obj)
    return MeshJob(obj, mesh, armature, _mirrored_object_name(obj, mesh, armature, axis))


def _armature_of(mesh_obj: Object) -> Object | None:
    for modifier in mesh_obj.modifiers:
        if isinstance(modifier, ArmatureModifier) and modifier.object:
            return modifier.object
    parent = mesh_obj.parent
    return parent if parent and parent.type == "ARMATURE" else None


def _mirrored_object_name(mesh_obj: Object, mesh: Mesh, armature: Object | None, axis: Axis) -> str | None:
    """Return name for mirrored copy of object, or None when object lies on mirror plane."""
    flipped = flip_side_name(mesh_obj.name, axis)
    if flipped or not mesh.vertices:
        return flipped
    index = "XYZ".index(axis)
    plane = armature.matrix_world.translation[index] if armature else 0.0
    # Vertex positions give side. Object bound box can be out of date after mesh edits.
    points = _read(mesh.vertices, "co", np.empty(len(mesh.vertices) * 3, dtype=np.float32))
    row = np.array(mesh_obj.matrix_world, dtype=np.float32)[index]
    distances = points.reshape(-1, 3) @ row[:3] + row[3] - plane
    low, high = float(distances.min()), float(distances.max())
    middle = (low + high) / 2.0
    if abs(middle) <= max((high - low) * 1e-3, 1e-7):
        return None
    # Copy lies across mirror plane from source.
    return add_side_to_name(mesh_obj.name, positive_side=middle < 0.0, axis=axis)


def weighted_bone_names(mesh_obj: Object, mesh: Mesh, armature: Object) -> tuple[list[str], list[str]]:
    """Return (bones with significant weight, all bones with vertex group)."""
    highest = [0.0] * len(mesh_obj.vertex_groups)
    for element in (element for vertex in mesh.vertices for element in vertex.groups):
        highest[element.group] = max(highest[element.group], element.weight)
    bones = armature_data(armature).bones
    with_group = [group for group in mesh_obj.vertex_groups if group.name in bones]
    significant = [group.name for group in with_group if highest[group.index] > _SIGNIFICANT_WEIGHT]
    return significant, [group.name for group in with_group]


_Item = TypeVar("_Item", bound=np.generic)


def _read(items: "bpy_prop_collection[Any]", attr: str, values: npt.NDArray[_Item]) -> npt.NDArray[_Item]:
    items.foreach_get(attr, values)  # pyright: ignore[reportUnknownMemberType] -- stub leaves array dtype open
    return values


def _corner_order(mesh: Mesh) -> npt.NDArray[np.intp]:
    """Return face corners sorted by face, then by vertex. Flip of normals keeps this order."""
    corner_vertex = _read(mesh.loops, "vertex_index", np.empty(len(mesh.loops), dtype=np.int64))
    totals = _read(mesh.polygons, "loop_total", np.empty(len(mesh.polygons), dtype=np.int64))
    corner_face = np.repeat(np.arange(len(totals), dtype=np.int64), totals)
    return np.argsort(corner_face * (len(mesh.vertices) + 1) + corner_vertex, kind="stable")


def mirror_mesh_object(job: MeshJob, axis: Axis, mapping: dict[str, str]) -> Object:
    """Return copy of object with its mesh mirrored across mirror plane of its armature."""
    # Copy keeps object transform of source, so no object gets negative scale.
    copy = job.obj.copy()
    copy.data = mesh = job.mesh.copy()
    for collection in job.obj.users_collection:
        collection.objects.link(copy)
    world = job.obj.matrix_world
    origin = job.armature.matrix_world.translation if job.armature else Vector()
    local = world.inverted() @ reflection(axis, origin) @ world
    # Blender stores custom normals relative to face corners. Read them as directions before
    # mirror step and write them back after it, or mirrored copy gets wrong shading.
    normals = None
    if mesh.has_custom_normals:
        normals = _read(mesh.corner_normals, "vector", np.empty(len(mesh.loops) * 3, dtype=np.float32))
        normals = normals.reshape(-1, 3) @ np.array(local.to_3x3().inverted(), dtype=np.float32)
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = (normals / np.where(lengths > 0.0, lengths, np.float32(1.0)))[_corner_order(mesh)]
    mesh.transform(local, shape_keys=True)
    # Mirror step turns each face inside out. Flip gives faces their outside again.
    mesh.flip_normals()
    if normals is not None:
        restored = np.empty_like(normals)
        restored[_corner_order(mesh)] = normals
        mesh.normals_split_custom_set(restored.tolist())  # pyright: ignore[reportUnknownMemberType] -- stub leaves array dtype open
    mesh.update()
    if job.new_name:
        copy.name = job.new_name
    _remap_vertex_groups(copy, mapping)
    _rename_shape_keys(mesh, mapping)
    return copy


def _remap_vertex_groups(mesh_obj: Object, mapping: dict[str, str]) -> None:
    # Renames go through temporary names, because meshes with weights on both sides swap "Leg.L" and "Leg.R".
    groups = mesh_obj.vertex_groups
    moves = [(group, mapping.get(group.name, group.name)) for group in groups]
    moves = [(group, target) for group, target in moves if target != group.name]
    moving = {group.name for group, _ in moves}
    # When another group that stays has target name, both groups keep their names.
    moves = [(group, target) for group, target in moves if target not in groups or target in moving]
    for number, (group, _) in enumerate(moves):
        group.name = f"__nyarc_flip_{number}"
    for group, target in moves:
        group.name = target


def _rename_shape_keys(mesh: Mesh, mapping: dict[str, str]) -> None:
    # Shape keys named after bones follow those bones to their mirror names. Longer bone names go first.
    pairs = sorted(((old, new) for old, new in mapping.items() if old != new), key=lambda pair: -len(pair[0]))
    for key in mesh.shape_keys.key_blocks[1:] if mesh.shape_keys else ():
        pair = next((pair for pair in pairs if pair[0] in key.name), None)
        if pair:
            key.name = key.name.replace(*pair)
